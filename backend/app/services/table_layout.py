"""Use PaddleOCR SLANet_plus row geometry to cross-check RapidOCR boxes."""

import json
import logging
import os
import subprocess
import sys
from io import BytesIO
from pathlib import Path
from statistics import median
from threading import BoundedSemaphore

ROOT = Path(__file__).resolve().parents[2] / "storage"
SLOT = BoundedSemaphore(1)


def layout(image, blocks):
    if (
        os.getenv("ENABLE_TABLE_OCR", "1") == "0"
        or len(blocks) < 6
        or not (ROOT / "models/pp/inference.pdiparams").is_file()
        or not SLOT.acquire(timeout=2)
    ):
        return []
    try:
        with BytesIO() as payload:
            image.save(payload, format="PNG")
            env = {
                k: v
                for k, v in os.environ.items()
                if k.upper()
                in (
                    "PATH",
                    "SYSTEMROOT",
                    "TEMP",
                    "TMP",
                    "WINDIR",
                    "LANG",
                    "LD_LIBRARY_PATH",
                    "SYSTEMDRIVE",
                )
            }
            env.update(USERPROFILE=str(ROOT), HOME=str(ROOT), FLAGS_use_mkldnn="0")
            run = subprocess.run(
                [
                    sys.executable,
                    "-I",
                    str(Path(__file__).with_name("table_worker.py")),
                ],
                input=payload.getvalue(),
                env=env,
                capture_output=True,
                timeout=14,
                check=True,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        rows = json.loads(run.stdout.splitlines()[-1])
        groups = []
        height = max(image.size)
        for row in rows:
            if len(row) < 2:
                continue
            top = median(min(box[1::2]) for box in row) * height
            bottom = median(max(box[1::2]) for box in row) * height
            if bottom > top:
                groups.append((top, bottom, []))
        for points, text, confidence in blocks:
            if confidence < 0.65:
                continue
            center = sum(p[1] for p in points) / len(points)
            eligible = [g for g in groups if g[0] <= center <= g[1]]
            if eligible:
                dest = min(eligible, key=lambda g: abs(center - (g[0] + g[1]) / 2))
                dest[2].append((min(p[0] for p in points), text))
        return [
            " ".join(t for _, t in sorted(cells))
            for _, _, cells in groups
            if len(cells) > 1
        ]
    except Exception as exc:  # noqa: BLE001 - isolate optional native engines
        logging.getLogger(__name__).warning(
            "Table analysis unavailable (%s)", type(exc).__name__
        )
        return []
    finally:
        SLOT.release()
