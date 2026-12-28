"""Downloads what the pipeline needs, except the scan: Roofer and EUBUCCO's outlines."""
import hashlib
import shutil
import tarfile
import urllib.request
from pathlib import Path

from .outlines import EUBUCCO
from .places import ROOFER, SOURCES

ROOFER_VERSION = "v1.1.0-beta.2"
ROOFER_URL = f"https://github.com/3DBAG/roofer/releases/download/{ROOFER_VERSION}/roofer-linux-x86_64-{ROOFER_VERSION}.tar.gz"
ROOFER_SHA = "d9535d349c20ec87e2b7525e9bbe48b84a5913d67c65e77005a855eecb1b17a1"


def sha256(path: Path) -> str:
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def download(url: str, sha: str, target: Path):
    if target.exists() and sha256(target) == sha:
        return
    print(f"fetching {target.name}", flush=True)
    target.parent.mkdir(parents=True, exist_ok=True)
    part = target.with_name(target.name + ".part")
    with urllib.request.urlopen(url, timeout=60) as r, part.open("wb") as f:
        shutil.copyfileobj(r, f, 1 << 20)
    if (found := sha256(part)) != sha:
        raise SystemExit(f"{url} is not the expected file: sha256 {found}")
    part.replace(target)


def get(outlines=True):
    if not (ROOFER / "bin/roofer").exists():
        pack = ROOFER.parent / ROOFER_URL.split("/")[-1]
        download(ROOFER_URL, ROOFER_SHA, pack)
        ROOFER.mkdir(parents=True, exist_ok=True)
        with tarfile.open(pack) as t:
            t.extractall(ROOFER, filter="data")
        # It is not marked as a program in the archive.
        (ROOFER / "bin/roofer").chmod(0o755)
    if outlines:
        for name, (url, sha) in EUBUCCO.items():
            download(url, sha, SOURCES / name)
