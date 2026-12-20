"""Build a local ZIP from versioned project files, excluding legacy UI captures and local state."""
from pathlib import Path
from hashlib import sha256
from zipfile import ZipFile, ZIP_DEFLATED
import os
import re
import subprocess

root = Path(__file__).resolve().parents[1]
os.chdir(root)
target = Path("dist/ThreeHighs-V1.2.zip")
target.parent.mkdir(exist_ok=True)
prefix = "ThreeHighs-V1.2/"
names = subprocess.check_output(["git","ls-files","-co","-z","--exclude-standard"]).decode().split("\0")
files = []
for name in sorted(set(names)):
    if not name or name.startswith("docs/screenshots/"):
        continue
    p = Path(name)
    if not p.exists():
        continue
    if any(seg in p.parts for seg in (".git",".venv","storage","node_modules","dist","tmp","__pycache__")):
        raise RuntimeError(name)
    if (p.is_symlink() or root not in p.resolve().parents or
            p.suffix.lower() in (".db",".sqlite",".sqlite3",".pem",".key",".log",".pyc") or
            (p.name.startswith(".env") and p.name != ".env.example") or "private.config" in name):
        raise RuntimeError(name)
    files.append(name)

with ZipFile(target,"w",compression=ZIP_DEFLATED,compresslevel=7) as z:
    for file in files:
        z.write(file,prefix+file)
with ZipFile(target) as z:
    assert z.testzip() is None
    index = z.read(prefix+"docs/软著/取材核对表V1.2.md").decode().replace("\r\n","\n")
    sources = re.findall(r"^\|([^|]+)\|\d+\|[^|]+\|([a-f0-9]{64})\|$", index,re.M)
    assert len(sources) == int(re.search(r'选取 (\d+) 个文件', index)[1])
    for name,digest in sources:
        assert sha256(z.read(prefix+name)).hexdigest() == digest,name
    for pdf in ("软件设计说明书","源程序鉴别材料"):
        assert sha256(z.read(prefix+"output/pdf/V1.2/"+pdf+".pdf")).hexdigest() in index
    for file in ("project.config.json","README.md","project_optimization/v12/FINAL_REPORT.md",
                 "backend/run.py","frontend/miniprogram/app.js","docker-compose.yml",
                 "backend/app/data/usda.csv.gz","backend/app/data/tfnd.csv","backend/app/data/NOTICE.md",
                 "backend/app/data/portions.json","backend/app/data/usda_measures.json",
                 "docs/饮食智能补全.md","tools/benchmark_nutrition.py"):
        assert prefix+file in z.namelist()
print("PASS",len(files),"files,",len(sources),"indexed source files, both PDFs verified")
checksum = sha256(target.read_bytes()).hexdigest()
target.with_suffix(".zip.sha256").write_text(checksum+"  "+target.name+"\n","ascii")
print(target, target.stat().st_size, checksum)
