"""Supabase REST APIを使った実験JSONの永続保存。"""

from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode
from urllib.request import Request, urlopen


TABLE_NAME = "experiment_records"


def _secret(name: str) -> str:
    value = os.getenv(name, "").strip()
    if value:
        return value
    try:
        import streamlit as st

        return str(st.secrets.get(name, "")).strip()
    except Exception:
        return ""


def is_configured() -> bool:
    return bool(_secret("SUPABASE_URL") and _secret("SUPABASE_SERVICE_ROLE_KEY"))


def _request(method: str, query: dict[str, str] | None = None,
             body: object | None = None, prefer: str = "") -> object:
    base_url = _secret("SUPABASE_URL").rstrip("/")
    key = _secret("SUPABASE_SERVICE_ROLE_KEY")
    if not base_url or not key:
        raise RuntimeError("SupabaseのSecretsが設定されていません。")
    url = f"{base_url}/rest/v1/{TABLE_NAME}"
    if query:
        url += "?" + urlencode(query, safe="(),.*")
    headers = {
        "apikey": key,
        "Authorization": f"Bearer {key}",
        "Content-Type": "application/json",
    }
    if prefer:
        headers["Prefer"] = prefer
    encoded = None if body is None else json.dumps(body, ensure_ascii=False).encode("utf-8")
    request = Request(url, data=encoded, headers=headers, method=method)
    try:
        with urlopen(request, timeout=20) as response:
            content = response.read().decode("utf-8")
    except HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"Supabase保存APIエラー（{exc.code}）: {detail[:300]}") from exc
    except (URLError, TimeoutError) as exc:
        raise RuntimeError(f"Supabaseへ接続できません: {exc}") from exc
    return json.loads(content) if content else None


def upsert(namespace: str, owner_key: str, record_key: str, payload: dict) -> None:
    if not is_configured():
        return
    _request(
        "POST",
        {"on_conflict": "namespace,owner_key,record_key"},
        {
            "namespace": namespace,
            "owner_key": owner_key,
            "record_key": record_key,
            "payload": payload,
            "updated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        },
        "resolution=merge-duplicates,return=minimal",
    )


def get(namespace: str, owner_key: str, record_key: str) -> dict | None:
    if not is_configured():
        return None
    rows = _request("GET", {
        "namespace": f"eq.{namespace}",
        "owner_key": f"eq.{owner_key}",
        "record_key": f"eq.{record_key}",
        "select": "payload",
        "limit": "1",
    })
    if not isinstance(rows, list) or not rows:
        return None
    payload = rows[0].get("payload")
    return payload if isinstance(payload, dict) else None


def list_records(namespace: str, owner_key: str, prefix: str = "") -> list[dict]:
    if not is_configured():
        return []
    query = {
        "namespace": f"eq.{namespace}",
        "owner_key": f"eq.{owner_key}",
        "select": "record_key,payload,updated_at",
        "order": "updated_at.desc",
    }
    if prefix:
        query["record_key"] = f"like.{quote(prefix, safe='') }*"
    rows = _request("GET", query)
    return rows if isinstance(rows, list) else []

