import json
import threading
import time
from pathlib import Path
from typing import Dict, Any, List

from .config import OUTPUTS_DIR

_history_lock = threading.Lock()
_history_file = OUTPUTS_DIR / "history.json"

if not _history_file.exists():
    _history_file.write_text("[]", encoding="utf-8")

_jobs_lock = threading.Lock()
_jobs: Dict[str, Dict[str, Any]] = {}


def now_ts() -> float:
    return time.time()


def create_job(job_id: str) -> Dict[str, Any]:
    job = {
        "job_id": job_id,
        "status": "queued",
        "message": None,
        "progress": 0.0,
        "prompts": [],
        "images": [],
        "created_at": now_ts(),
        "updated_at": now_ts(),
    }
    with _jobs_lock:
        _jobs[job_id] = job
    return job


def update_job(job_id: str, **kwargs) -> None:
    with _jobs_lock:
        job = _jobs.get(job_id)
        if job:
            job.update(kwargs)
            job["updated_at"] = now_ts()


def get_job(job_id: str) -> Dict[str, Any]:
    with _jobs_lock:
        return dict(_jobs.get(job_id, {}))


def append_history(entry: Dict[str, Any]) -> None:
    with _history_lock:
        try:
            data: List[Dict[str, Any]] = json.loads(_history_file.read_text(encoding="utf-8"))
        except Exception:
            data = []
        data.insert(0, entry)
        _history_file.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def read_history() -> List[Dict[str, Any]]:
    with _history_lock:
        try:
            return json.loads(_history_file.read_text(encoding="utf-8"))
        except Exception:
            return []
