"""Validation and local-only reading of uploaded reports."""

import re
from functools import lru_cache
from io import BytesIO
from pathlib import Path
from threading import Lock

from flask import current_app

FORMATS = {
    ".jpg": "JPEG",
    ".jpeg": "JPEG",
    ".png": "PNG",
    ".webp": "WEBP",
    ".pdf": "PDF",
}
MAX_BYTES = 10 * 1024 * 1024
MAX_PIXELS = 20_000_000
MAX_PAGES = 30
MAX_TEXT = 150_000
_ocr_lock = Lock()


class ReportError(ValueError):
    """A file or extraction problem safe to describe to the user."""


@lru_cache(maxsize=1)
def prepare_runtime():
    try:
        import numpy  # noqa: F401
        import rapidocr_onnxruntime  # noqa: F401
    except (ImportError, OSError):
        # OCR is optional in the text-only installation.
        return False
    return True


def upload_root():
    return Path(current_app.config["UPLOAD_FOLDER"]).resolve()


def managed_path(file_url):
    """Only accept server-generated filenames directly under the upload root."""
    if not file_url:
        return None
    path = Path(file_url)
    if not re.fullmatch(r"[0-9a-f]{32}", path.stem) or path.suffix not in FORMATS:
        return None
    if path.is_symlink() or path.parent.resolve() != upload_root():
        return None
    return path


def read_bytes(stream):
    data = stream.read(MAX_BYTES + 1)
    if not data:
        raise ReportError("文件为空")
    if len(data) > MAX_BYTES:
        raise ReportError("文件不能超过 10 MB")
    return data


def _pdf(data):
    if not data.startswith(b"%PDF-") or not data.rstrip().endswith(b"%%EOF"):
        raise ReportError("PDF 文件不完整或格式错误")
    try:
        from pypdf import PdfReader
    except ImportError:
        raise ReportError("缺少本地 PDF 解析组件 pypdf")
    try:
        reader = PdfReader(BytesIO(data))
        if reader.is_encrypted:
            raise ReportError("不支持加密 PDF，请先解密")
        if not 1 <= len(reader.pages) <= MAX_PAGES:
            raise ReportError(f"PDF 需包含 1 至 {MAX_PAGES} 页")
        return reader
    except ReportError:
        raise
    except Exception:
        raise ReportError("无法解析 PDF，请检查文件是否损坏") from None


def _image(data, suffix):
    try:
        from PIL import Image, ImageOps
    except ImportError:
        raise ReportError("缺少本地图片校验组件 Pillow")
    try:
        with Image.open(BytesIO(data), formats=[FORMATS[suffix]]) as image:
            if image.width * image.height > MAX_PIXELS or getattr(
                image, "is_animated", False
            ):
                raise ReportError("请上传不超过 2000 万像素的静态图片")
            image.verify()
        with Image.open(BytesIO(data), formats=[FORMATS[suffix]]) as image:
            image.load()
            return ImageOps.exif_transpose(image).convert("RGB")
    except ReportError:
        raise
    except Exception:
        raise ReportError("图片损坏或与扩展名不符") from None


def validate_upload(data, suffix):
    if suffix == ".pdf":
        _pdf(data)
    else:
        _image(data, suffix).close()


@lru_cache(maxsize=1)
def _engine():
    from rapidocr_onnxruntime import RapidOCR

    return RapidOCR(intra_op_num_threads=2, inter_op_num_threads=1)


def _ocr_lines(blocks):
    # Join separate label/value/unit boxes only if they share a baseline.
    boxes = []
    for points, text, score in blocks or []:
        if not text.strip() or not 0.65 <= float(score) <= 1:
            continue
        ys = [point[1] for point in points]
        boxes.append(
            (
                (min(ys) + max(ys)) / 2,
                min(p[0] for p in points),
                max(ys) - min(ys),
                text.strip(),
                float(score),
            )
        )
    rows = []
    for box in sorted(boxes):
        if not rows or box[0] - rows[-1][0][0] > min(box[2], rows[-1][0][2]) * 0.5:
            rows.append([])
        rows[-1].append(box)
    if not rows:
        raise ReportError("图片未识别出清晰文字，请手动录入")
    lines = [" ".join(b[3] for b in sorted(row, key=lambda b: b[1])) for row in rows]
    # Isolated punctuation on the unit box must not swallow a printed interval.
    lines = [
        re.sub(r"(?i)(?<=mmol/L)\.(?=\s+\d+(?:\.\d+)?\s*[-~])", "", line)
        for line in lines
    ]
    return "\n".join(lines), round(sum(b[4] for b in boxes) / len(boxes), 2)


_pdf_lock = Lock()
MAX_SCANS = 8


def _items(text):
    from app.services.report_indicators import extract_indicators

    try:
        return extract_indicators(text)
    except ReportError as exc:
        if "超过" in str(exc):
            raise
        return []


def _skew(blocks):
    """Robust baseline slope; project the entire row, even when boxes are far apart."""
    from statistics import median

    slopes = []
    for points, _, score in blocks or []:
        dx = points[1][0] - points[0][0]
        if dx > 25 and float(score) >= 0.65:
            slopes.append((points[1][1] - points[0][1]) / dx)
    slope = median(slopes) if slopes else 0
    return slope if abs(slope) < 0.32 else 0


def _recognize(image, layout_notes=None):
    try:
        import numpy as np

        with _ocr_lock:
            blocks, _ = _engine()(np.asarray(image)[:, :, ::-1].copy())
    except ImportError:
        raise ReportError(
            "未安装图片 OCR 组件 rapidocr-onnxruntime 或其依赖，请手动录入"
        )
    except Exception:
        raise ReportError("本地图片 OCR 运行失败，请手动录入") from None
    if not blocks:
        return "", 0
    original = blocks
    slope = _skew(blocks)
    if slope:
        blocks = [
            ([(x, y - x * slope) for x, y in box], text, score)
            for box, text, score in blocks
        ]
    try:
        text,score = _ocr_lines(blocks)
        if layout_notes is not None:
            from app.services.table_layout import layout
            lines=layout(image,original)
            if lines:
                # Never overwrite a legible value or append duplicate readings.
                known={v["indicator_code"] for v in _items(text)}
                count=0
                for line in lines:
                    fields=_items(line)
                    if len(fields)==1 and fields[0]["indicator_code"] not in known:
                        text+="\n"+line
                        known.add(fields[0]["indicator_code"])
                        count+=1
                layout_notes.append(f"PaddleOCR 表格复核 {len(lines)} 行，补充 {count} 项，请对照原件")
        return text,score
    except ReportError:
        return "", 0


def _ocr(image, deadline):
    from PIL import ImageOps
    from time import monotonic

    # Never mix values from competing rotations. The 180° pass also handles
    # upside-down pages where recognition fixed characters but reversed columns.
    best = ("", 0, "")
    for angle in (0, 90, 270, 180, None):
        if monotonic() >= deadline:
            raise ReportError("识别耗时过长，请拆分文件后重试")
        if angle is None:
            candidate = ImageOps.autocontrast(image.convert("L"), cutoff=1).convert(
                "RGB"
            )
            label = "增强对比度"
        else:
            candidate = image.rotate(angle, expand=True) if angle else image
            label = f"旋转 {angle}°" if angle else "原方向"
        try:
            layout_notes=[]
            text, score = _recognize(candidate,layout_notes)
            if layout_notes:
                label += " · "+layout_notes[0]
        finally:
            if candidate is not image:
                candidate.close()
        if not text:
            if not angle and image.convert("L").getextrema()[0] >= 250:
                break
            continue
        if _items(text):
            return text, score, label
        if score > best[1]:
            best = (text, score, label)
    return best


def _render(data, index):
    # PDFium is not thread-safe; release native buffers before starting ONNX.
    try:
        import pypdfium2 as pdfium
    except ImportError:
        raise ReportError("缺少扫描件渲染组件 pypdfium2，请上传图片或手动录入")
    from contextlib import closing
    from math import isfinite

    with (
        _pdf_lock,
        closing(pdfium.PdfDocument(data)) as doc,
        closing(doc[index]) as page,
    ):
        width, height = page.get_size()
        if not all(isfinite(v) and v > 0 for v in (width, height)) or max(
            width, height
        ) > 20 * min(width, height):
            raise ReportError("PDF 页面尺寸异常，请拆分或上传截图")
        scale = min(5, 2100 / max(width, height))
        with closing(page.render(scale=scale)) as bmp:
            return bmp.to_pil().convert("RGB").copy()


def _page_text(page):
    # A PDF generated by a lab may place every table cell in its own text run.
    plain = page.extract_text() or ""
    if len(plain) > MAX_TEXT:
        raise ReportError("PDF 文字过多，请拆分后上传或手动录入")
    if len(plain.splitlines()) < 2:
        return plain
    try:
        layout = page.extract_text(
            extraction_mode="layout", layout_mode_space_vertically=False
        )
    except Exception:
        return plain
    if layout and len(layout) <= MAX_TEXT and len(_items(layout)) >= len(_items(plain)):
        return layout
    return plain


def _large_bitmap(page):
    # Ignore logos. Inspect dictionaries only, without decoding image streams.
    resources = page.get("/Resources")
    if not resources:
        return False
    objects = resources.get_object().get("/XObject")
    if objects:
        for obj in objects.get_object().values():
            obj = obj.get_object()
            if (
                obj.get("/Subtype") == "/Image"
                and int(obj.get("/Width", 0)) * int(obj.get("/Height", 0)) >= 180000
            ):
                return True
            if obj.get("/Subtype") == "/Form":
                return True
    return False


def coverage_note(text):
    items=_items(text)
    possible=sum(1 for line in text.splitlines()[:500]
                 if len(line)<512 and re.search(r"[a-zA-Z\u4e00-\u9fff].*(?:阳性|阴性|\d)",line) and not _items(line))
    labels="、".join(x["indicator_name"] for x in items[:10])
    return (f" · {len(items)} 项 {labels}" if items else "") + (
        f" · {possible} 行可能未提取，请对照补录" if possible else "")


def _read_pdf(data, deadline, on_page=None):
    reader = _pdf(data)
    pages, scores, notes = [], [], []
    scans = length = 0
    for index, page in enumerate(reader.pages):
        if index and on_page:
            on_page(index, len(reader.pages))
        label = f"第 {index + 1} 页"
        try:
            text = _page_text(page)
        except ReportError:
            raise
        except Exception:
            text = ""
        hits = _items(text)
        bitmap = _large_bitmap(page)
        # A text header / page number is not evidence of a searchable lab table.
        if hits and not bitmap:
            notes.append(f"{label} · PDF 文字层")
        elif page.get("/Contents") and (
            not text.strip()
            or bitmap
            or "\ufffd" in text
            or (not hits and bool(page.images))
        ):
            scans += 1
            if scans > MAX_SCANS:
                raise ReportError(f"每次最多识别 {MAX_SCANS} 页扫描件，请拆分后上传")
            try:
                with _render(data, index) as image:
                    scanned, score, transform = _ocr(image, deadline)
            except ReportError:
                raise
            except Exception:
                raise ReportError(
                    f"{label}无法渲染，请上传清晰截图或手动录入"
                ) from None
            if hits:
                # Preserve precise digital results. Add only distinct rows that
                # contain no indicator already present in the text layer.
                existing = {r["indicator_code"] for r in hits}
                additional = []
                for line in scanned.splitlines():
                    codes = {r["indicator_code"] for r in _items(line)}
                    if codes and not existing.intersection(codes):
                        additional.append(line)
                if additional:
                    text += "\n" + "\n".join(additional)
                    scores.append(score)
                    notes.append(f"{label} · 文字层和扫描 OCR，请核对图文重叠部分")
                else:
                    notes.append(f"{label} · 文字层，图片未补充新指标，请核对原图")
            elif scanned and _items(scanned):
                text = scanned
                scores.append(score)
                notes.append(f"{label} · 扫描 OCR（{transform}）")
            else:
                text = ""
                notes.append(f"{label} · 未读出指标，请核对原页并按需补录")
        else:
            text = ""
            notes.append(f"{label} · 未读出指标，请核对原页并按需补录")
        length += len(text)
        if length > MAX_TEXT:
            raise ReportError("PDF 文字过多，请拆分后上传或手动录入")
        if text.strip():
            notes[-1] += coverage_note(text)
            pages.append(text.strip())
    if not pages:
        raise ReportError("PDF 没有可提取的文字或有效指标，请上传清晰报告或手动录入")
    confidence = round(sum(scores) / len(scores), 2) if scores else None
    return "\n\n".join(pages), confidence, notes


def read_report(file_url, file_type, on_page=None):
    from time import monotonic

    deadline = monotonic() + 95
    path = managed_path(file_url)
    if (
        not path
        or not path.is_file()
        or (path.suffix == ".pdf") != (file_type == "pdf")
    ):
        raise ReportError("报告文件不存在或不可用，请重新上传或手动录入")
    with path.open("rb") as stream:
        data = read_bytes(stream)
    if file_type == "image":
        with _image(data, path.suffix) as image:
            image.thumbnail((2400, 2400))
            text, score, transform = _ocr(image, deadline)
            if not text:
                raise ReportError("图片未识别出清晰文字，请手动录入")
            return text, score, [f"图片 OCR（{transform}）"+coverage_note(text)]
    return _read_pdf(data, deadline, on_page)
