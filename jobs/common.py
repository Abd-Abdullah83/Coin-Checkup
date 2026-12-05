"""Shared helpers for the scheduled jobs."""
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for p in (ROOT, ROOT / "src"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

MODELS = ROOT / "models_v3"


def now_iso():
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def log_job(job, ok, detail, models_dir=None):
    """Append one line to models_v3/job_log.json (last 50 kept). The Model Lab page shows the latest ones."""
    path = Path(models_dir or MODELS) / "job_log.json"
    try:
        rows = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        rows = []
    rows.append({"job": job, "finished_at": now_iso(), "ok": bool(ok), "detail": detail})
    path.write_text(json.dumps(rows[-50:], indent=2), encoding="utf-8")
