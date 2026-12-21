"""Entirely synthetic local fixtures. No hospital data or patient names."""

from io import BytesIO
from pathlib import Path

import fitz
from PIL import Image

ROWS = [
    ("空腹血糖", "7.32", "mmol/L", "3.9-6.1"),
    ("总胆固醇", "4.31", "mmol/L", "3.0-5.2"),
    ("甘油三酯", "1.28", "mmol/L", "0.5-1.7"),
]


def sheet(rows=ROWS):
    with fitz.open() as doc:
        p = doc.new_page(width=620, height=380)
        p.draw_rect((0, 0, 620, 75), fill=(0.91, 0.97, 0.96), color=None)
        p.insert_text(
            (32, 47),
            "体检报告单",
            fontsize=24,
            fontname="china-s",
            color=(0.02, 0.28, 0.29),
        )
        p.insert_text((418, 47), "合成样本  仅供测试", fontsize=16, fontname="china-s")
        for i, row in enumerate([("检查项目", "结果", "单位", "参考区间"), *rows]):
            y = 118 + i * 62
            for x, value in zip((32, 205, 318, 455), row):
                p.insert_text(
                    (x, y),
                    value,
                    fontsize=18,
                    fontname="helv" if value.isascii() else "china-s",
                )
            p.draw_line(
                (32, y + 18), (588, y + 18), color=(0.78, 0.86, 0.85), width=0.7
            )
        return doc.tobytes(deflate=True)


def raster(data=None, rotation=0, fmt="PNG"):
    with fitz.open(stream=data or sheet(), filetype="pdf") as doc:
        pix = doc[0].get_pixmap(matrix=fitz.Matrix(2.5, 2.5))
        image = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
        out = BytesIO()
        image.rotate(rotation, expand=True, fillcolor="white").save(
            out, fmt, quality=93
        )
        return out.getvalue()


def scanned(mixed=False, blank=False, header=False, same_page=False):
    with fitz.open() as doc:
        if mixed:
            with fitz.open(
                stream=sheet([("糖化血红蛋白", "5.48", "%", "4.0-6.0")]), filetype="pdf"
            ) as first:
                doc.insert_pdf(first)
        p = doc.new_page(width=620, height=410)
        if same_page:
            p.insert_text((24, 21), "HbA1c 5.48 % 4.0-6.0", fontsize=13)
        if header:
            p.insert_text((20, 20), "Lab 2026/08/01")
        p.insert_image((0, 30, 620, 410), stream=raster())
        if blank:
            doc.new_page()
        return doc.tobytes(deflate=True)


if __name__ == "__main__":
    out = Path(__file__).resolve().parents[2] / "output" / "demo" / "v13"
    out.mkdir(parents=True, exist_ok=True)
    for filename, data in (
        ("report.png", raster()),
        ("rotated.jpg", raster(rotation=90, fmt="JPEG")),
        ("digital.pdf", sheet()),
        ("scanned.pdf", scanned()),
        ("mixed.pdf", scanned(True, True, True)),
    ):
        (out / filename).write_bytes(data)
