"""単一リンク実験ポータルの参加者割当と進行状態を管理する。"""

from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime
from pathlib import Path

import cloud_store


BASE_DIR = Path(__file__).resolve().parent
RECORDS_DIR = BASE_DIR / "experiment_records"
STAGES = (
    "pretest", "condition1", "posttest1", "survey1",
    "condition2", "posttest2", "survey2", "complete",
)
SEQUENCES = (
    {"conditions": ["adaptive", "gemini"], "posttests": ["alpha", "beta"]},
    {"conditions": ["gemini", "adaptive"], "posttests": ["alpha", "beta"]},
    {"conditions": ["adaptive", "gemini"], "posttests": ["beta", "alpha"]},
    {"conditions": ["gemini", "adaptive"], "posttests": ["beta", "alpha"]},
)


def normalize_participant_id(value: str) -> str:
    return re.sub(r"[^0-9A-Za-z_-]+", "-", value.strip()).strip("-")[:64]


def progress_path(participant_id: str) -> Path:
    return RECORDS_DIR / normalize_participant_id(participant_id) / "progress.json"


def assignment_for(participant_id: str) -> int:
    digest = hashlib.sha256(normalize_participant_id(participant_id).encode("utf-8")).digest()
    return int.from_bytes(digest[:4], "big") % len(SEQUENCES)


def load_progress(participant_id: str) -> dict | None:
    participant_id = normalize_participant_id(participant_id)
    remote = cloud_store.get("experiment_progress", participant_id, "progress")
    if remote:
        progress = remote
        if progress.get("stage") == "survey":
            progress["stage"] = "survey2"
        sequence = progress.get("sequence", {})
        posttests = sequence.get("posttests", [])
        sequence["posttests"] = [
            {"A": "alpha", "B": "beta"}.get(value, value) for value in posttests
        ]
        return progress
    path = progress_path(participant_id)
    try:
        progress = json.loads(path.read_text(encoding="utf-8"))
        if progress.get("stage") == "survey":
            progress["stage"] = "survey2"
        sequence = progress.get("sequence", {})
        posttests = sequence.get("posttests", [])
        sequence["posttests"] = [
            {"A": "alpha", "B": "beta"}.get(value, value) for value in posttests
        ]
        return progress
    except (FileNotFoundError, json.JSONDecodeError):
        return None


def save_progress(progress: dict) -> None:
    path = progress_path(progress["participant_id"])
    path.parent.mkdir(parents=True, exist_ok=True)
    progress["updated_at"] = datetime.now().astimezone().isoformat(timespec="seconds")
    path.write_text(json.dumps(progress, ensure_ascii=False, indent=2), encoding="utf-8")
    cloud_store.upsert(
        "experiment_progress", progress["participant_id"], "progress", progress
    )


def start_or_resume(participant_id: str) -> dict:
    participant_id = normalize_participant_id(participant_id)
    existing = load_progress(participant_id)
    if existing:
        return existing
    group = assignment_for(participant_id)
    progress = {
        "participant_id": participant_id,
        "group": group + 1,
        "sequence": SEQUENCES[group],
        "stage": "pretest",
        "started_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "updated_at": "",
    }
    save_progress(progress)
    return progress


def advance(participant_id: str, expected_stage: str) -> dict:
    progress = load_progress(participant_id)
    if not progress:
        raise ValueError("実験進行記録が見つかりません。")
    if progress.get("stage") != expected_stage:
        return progress
    index = STAGES.index(expected_stage)
    progress["stage"] = STAGES[min(index + 1, len(STAGES) - 1)]
    save_progress(progress)
    return progress


def condition_for(progress: dict, position: int) -> str:
    return str(progress["sequence"]["conditions"][position - 1])


def posttest_for(progress: dict, position: int) -> str:
    return str(progress["sequence"]["posttests"][position - 1])


def method_label(condition: str) -> str:
    """参加者向けの盲検化した手法名を返す。"""
    return {"adaptive": "A", "gemini": "B"}.get(condition, "")


def posttest_label(form: str) -> str:
    return {"alpha": "α", "beta": "β"}.get(form, form)


def save_stage_selection(participant_id: str, stage: str, value: str) -> dict:
    """実際に開始した手法・テストフォームを進行記録へ残す。"""
    progress = load_progress(participant_id)
    if not progress:
        raise ValueError("実験進行記録が見つかりません。")
    progress.setdefault("stage_selections", {})[stage] = value
    save_progress(progress)
    return progress


def stage_selection(progress: dict, stage: str, default: str) -> str:
    return str(progress.get("stage_selections", {}).get(stage, default))

