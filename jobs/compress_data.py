"""
Makes data/processed/prices_clean.csv.gz (about 5x smaller) so it can be committed to GitHub and the weekly
retrain workflow has the data. Run once:   python jobs/compress_data.py
"""
import gzip
import shutil
import sys
from pathlib import Path

root = Path(__file__).resolve().parents[1]
src, dst = root / "data" / "processed" / "prices_clean.csv", root / "data" / "processed" / "prices_clean.csv.gz"
if not src.exists():
    sys.exit(f"Not found: {src}")
with open(src, "rb") as f_in, gzip.open(dst, "wb", compresslevel=9) as f_out:
    shutil.copyfileobj(f_in, f_out)
print(f"wrote {dst} ({dst.stat().st_size / 1e6:.1f} MB, original {src.stat().st_size / 1e6:.1f} MB)")
