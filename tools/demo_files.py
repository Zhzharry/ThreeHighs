"""Generate privacy-free fixtures using the same helpers as the contract suite."""
from pathlib import Path
import sys

root = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(root/"backend"), str(root/"backend/tests")]
from sample_files import sample_pdf
from test_reports import png

out = root/"output/demo"
out.mkdir(exist_ok=True,parents=True)
(out/"text-report.pdf").write_bytes(sample_pdf().getvalue())
(out/"unmarked.png").write_bytes(png("GLU 7.32 mmol/L"))
(out/"blank.png").write_bytes(png())
