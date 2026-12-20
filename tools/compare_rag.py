"""Run the current benchmark on a trusted fixed git snapshot and on the working tree."""
from pathlib import Path
from tempfile import TemporaryDirectory
import subprocess
import sys
import os

ROOT = Path(__file__).resolve().parents[1]
BASE = "1bb5897af9e33fd979a49dce608af804e6d16e4c"
script = ROOT/"backend/tests/test_rag.py"
with TemporaryDirectory() as work:
    for version in [BASE, "working-tree"]:
        env = dict(os.environ, PYTHONUTF8="1", PYTHONPATH=str(ROOT/"backend"),
                   DATABASE_URL="sqlite:///:memory:", RATELIMIT_STORAGE_URI="memory://",
                   PYTEST_DISABLE_PLUGIN_AUTOLOAD="1", APP_ENV="testing")
        if version == BASE:
            src = Path(work)/"src"
            src.mkdir()
            for path in subprocess.check_output(["git","ls-tree","-r","--name-only",BASE,"backend/app"], cwd=ROOT).decode().splitlines():
                if path.endswith(".py"):
                    target = src/path
                    assert src in target.resolve().parents
                    target.parent.mkdir(exist_ok=True,parents=True)
                    target.write_bytes(subprocess.check_output(["git","show",BASE+":"+path],cwd=ROOT))
            env["PYTHONPATH"]=str(src/"backend")
        print(version,flush=True)
        subprocess.run([sys.executable,"-B",str(script)],cwd=work,env=env,check=True)
