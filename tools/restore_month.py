"""Restore the fixed synthetic SQLite snapshot without touching existing data."""
import hashlib
import re
import sqlite3
import tempfile
import zipfile
from contextlib import closing
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ARCHIVE = ROOT / "demo" / "month-preview.zip"
SHA256 = "a5dfd006dba0f49a854789af9ed758035a4171c4218b7bbcaad2bfb9dedbada7"
DEST = ROOT / "backend" / "storage" / "month-preview"


def restore(dest):
    if dest.exists() or dest.is_symlink():
        raise FileExistsError(f"已有演示目录，未覆盖任何数据。{dest}")
    if hashlib.sha256(ARCHIVE.read_bytes()).hexdigest() != SHA256:
        raise ValueError("演示副本校验失败，请重新下载。")
    dest.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
        stage = Path(tmp) / "month"
        stage.mkdir()
        with zipfile.ZipFile(ARCHIVE) as archive:
            for name in ("preview.sqlite", "ready.json"):
                (stage / name).write_bytes(archive.read(name))
            (stage / "uploads").mkdir()
            with closing(sqlite3.connect(stage / "preview.sqlite")) as db, db:
                if db.execute("PRAGMA integrity_check").fetchall() != [("ok",)] or db.execute(
                    "PRAGMA foreign_key_check"
                ).fetchone():
                    raise ValueError("数据库校验失败")
                reports = db.execute("SELECT id,file_url,ocr_doc_id FROM medical_reports").fetchall()
                for ident, name, digest in reports:
                    if not re.fullmatch(r"uploads/[0-9a-f]{32}\.pdf", name):
                        raise ValueError("报告路径无效")
                    pdf = archive.read(name)
                    if hashlib.sha256(pdf).hexdigest() != digest:
                        raise ValueError("模拟报告校验失败")
                    (stage / name).write_bytes(pdf)
                    db.execute("UPDATE medical_reports SET file_url=? WHERE id=?",
                               (str(dest.resolve() / name), ident))
        stage.rename(dest)


if __name__ == "__main__":
    try:
        restore(DEST)
    except FileExistsError as exc:
        raise SystemExit(str(exc)) from None
    print("已恢复模拟月报。可运行 tools/local_algorithms.py --month 启动预览。")
