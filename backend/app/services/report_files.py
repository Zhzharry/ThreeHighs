"""Validation and local-only reading of uploaded reports."""

import re
from functools import lru_cache
from io import BytesIO
from pathlib import Path
from threading import Lock

from flask import current_app

FORMATS = {".jpg": "JPEG", ".jpeg": "JPEG", ".png": "PNG", ".webp": "WEBP", ".pdf": "PDF"}
MAX_BYTES = 10 * 1024 * 1024
MAX_PIXELS = 20_000_000
MAX_PAGES = 30
MAX_TEXT = 150_000
_ocr_lock = Lock()


class ReportError(ValueError):
    """A file or extraction problem safe to describe to the user."""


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
            if image.width * image.height > MAX_PIXELS or getattr(image, "is_animated", False):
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

    return RapidOCR()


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
    return "\n".join(lines), round(sum(b[4] for b in boxes) / len(boxes), 2)


def _ocr(image):
    try:
        with _ocr_lock:
            engine = _engine()
            import numpy as np

            blocks, _ = engine(np.asarray(image)[:, :, ::-1].copy())
    except ImportError:
        raise ReportError("未安装图片 OCR 组件 rapidocr-onnxruntime 或其依赖，请手动录入")
    except Exception:
        raise ReportError("本地图片 OCR 运行失败，请手动录入") from None
    return _ocr_lines(blocks)


def read_report(file_url, file_type):
    path = managed_path(file_url)
    if not path or not path.is_file() or (path.suffix == ".pdf") != (file_type == "pdf"):
        raise ReportError("报告文件不存在或不可用，请重新上传或手动录入")
    with path.open("rb") as stream:
        data = read_bytes(stream)
    if file_type == "image":
        with _image(data, path.suffix) as image:
            image.thumbnail((3000, 3000))
            return _ocr(image)
    pages = []
    length = 0
    for page in _pdf(data).pages:
        text = page.extract_text() or ""
        length += len(text)
        if length > MAX_TEXT:
            raise ReportError("PDF 文字过多，请拆分后上传或手动录入")
        pages.append(text)
    if not any(page.strip() for page in pages):
        raise ReportError("PDF 没有可提取的文字，扫描件请上传图片或手动录入")
    return "\n".join(pages), None
