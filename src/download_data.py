"""Download UCI Online Retail II (CC BY 4.0) into data/raw/.

Source : Chen, D. (2012). Online Retail II [Dataset].
         UCI Machine Learning Repository. https://doi.org/10.24432/C5CG6D
Direct : https://archive.ics.uci.edu/static/public/502/online+retail+ii.zip
The raw workbook (~43.5 MB) is NOT committed to git; this script
recreates it locally and verifies the SHA-256 of the zip archive.
"""
from __future__ import annotations

import hashlib
import sys
import urllib.request
import zipfile
from pathlib import Path

URL = "https://archive.ics.uci.edu/static/public/502/online+retail+ii.zip"
EXPECTED_SHA256 = "572e36277c2390fbfde10664750731e0a86f55e33470d91919085f0408e67bfb"
ROOT = Path(__file__).resolve().parents[1]
RAW_DIR = ROOT / "data" / "raw"
ZIP_PATH = RAW_DIR / "online_retail_ii.zip"
XLSX_PATH = RAW_DIR / "online_retail_II.xlsx"


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def download(force: bool = False) -> Path:
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    if XLSX_PATH.exists() and not force:
        print(f"[download] cache hit: {XLSX_PATH}")
        return XLSX_PATH
    if not ZIP_PATH.exists() or force:
        print(f"[download] fetching {URL}")
        urllib.request.urlretrieve(URL, ZIP_PATH)
    digest = sha256(ZIP_PATH)
    print(f"[download] zip sha256 = {digest}")
    if digest != EXPECTED_SHA256:
        print("[download] WARNING: checksum differs from the verified copy; "
              "UCI may have repackaged the archive. Inspect before trusting.")
    with zipfile.ZipFile(ZIP_PATH) as zf:
        zf.extractall(RAW_DIR)
    print(f"[download] extracted -> {XLSX_PATH}")
    return XLSX_PATH


if __name__ == "__main__":
    download(force="--force" in sys.argv)
