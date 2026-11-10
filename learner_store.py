"""複数学習者の記録、検索、学習者別ファイルパスを管理する。"""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from uuid import uuid4

from learner_graph import (BASE_DIR, GRAPH_FILE as LEGACY_GRAPH_FILE,
                           SESSION_FILE as LEGACY_SESSION_FILE, read_json, slug, write_json)

RECORDS_DIR = BASE_DIR / "learner_records"
INDEX_FILE = RECORDS_DIR / "index.json"


def load_index() -> dict:
    data = read_json(INDEX_FILE, {"learners": {}})
    if not isinstance(data, dict) or not isinstance(data.get("learners"), dict):
        return {"learners": {}}
    return data


def save_index(index: dict) -> None:
    RECORDS_DIR.mkdir(parents=True, exist_ok=True)
    write_json(INDEX_FILE, index)


def record_paths(learner_id: str) -> tuple[Path, Path]:
    directory = RECORDS_DIR / learner_id
    return directory / "learner-graph.jsonld", directory / "coach-session.json"


def list_learners() -> list[dict]:
    migrate_legacy_record()
    learners = list(load_index()["learners"].values())
    return sorted(learners, key=lambda item: item.get("updated_at", ""), reverse=True)


def migrate_legacy_record() -> None:
    """旧単一ファイルを初回だけ学習者別領域へコピーする。元データは保持する。"""
    if load_index()["learners"]:
        return
    graph = read_json(LEGACY_GRAPH_FILE)
    if not graph or not graph.get("@graph"):
        return
    legacy_session = read_json(LEGACY_SESSION_FILE, {})
    profile = dict(legacy_session.get("profile", {}))
    learner_ref = graph.get("metadata", {}).get("learner")
    learner_node = next((node for node in graph["@graph"] if node.get("@id") == learner_ref), {})
    goal_node = next((node for node in graph["@graph"] if node.get("@type") == "lg:Goal"), {})
    profile.setdefault("name", learner_node.get("name", "移行済み学習者"))
    profile.setdefault("domain", goal_node.get("inDomain", "未確認"))
    profile.setdefault("goal", goal_node.get("targetDescription", "未確認"))
    learner_id, _, session_file = create_learner(profile, graph)
    dialogue = legacy_session.get("dialogue", [])
    migrated = {
        **legacy_session,
        "profile": profile,
        "dialogue": dialogue,
        "dialogue_history": legacy_session.get("dialogue_history", dialogue),
        "active_session": graph.get("metadata", {}).get("session"),
        "migrated_from": LEGACY_GRAPH_FILE.name,
        "learner_id": learner_id,
    }
    write_json(session_file, migrated)


def create_learner(profile: dict, graph: dict) -> tuple[str, Path, Path]:
    """同名者も区別できる固有IDで新しい学習者記録を作成する。"""
    learner_id = f"{slug(str(profile.get('name', 'learner')))}-{uuid4().hex[:8]}"
    graph_file, session_file = record_paths(learner_id)
    graph_file.parent.mkdir(parents=True, exist_ok=True)
    graph.setdefault("metadata", {})["record_id"] = learner_id
    write_json(graph_file, graph)
    stamp = datetime.now().astimezone().isoformat(timespec="seconds")
    index = load_index()
    index["learners"][learner_id] = {
        "learner_id": learner_id,
        "name": str(profile.get("name", "学習者")),
        "domain": str(profile.get("domain", "未確認")),
        "goal": str(profile.get("goal", "未確認")),
        "created_at": stamp,
        "updated_at": stamp,
    }
    save_index(index)
    return learner_id, graph_file, session_file


def update_learner_index(learner_id: str, profile: dict) -> None:
    index = load_index()
    entry = index["learners"].setdefault(learner_id, {"learner_id": learner_id})
    entry.update({
        "name": str(profile.get("name", entry.get("name", "学習者"))),
        "domain": str(profile.get("domain", entry.get("domain", "未確認"))),
        "goal": str(profile.get("goal", entry.get("goal", "未確認"))),
        "updated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
    })
    save_index(index)


def load_learner(learner_id: str) -> tuple[dict, dict, Path, Path]:
    graph_file, session_file = record_paths(learner_id)
    graph = read_json(graph_file)
    session = read_json(session_file, {})
    if not graph:
        raise FileNotFoundError(f"学習者グラフが見つかりません: {learner_id}")
    return graph, session, graph_file, session_file
