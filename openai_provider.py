"""OpenAI Responses APIを用いてJSON応答を取得する共通処理。"""

from __future__ import annotations

import json
import logging
import os
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from uuid import uuid4
from zoneinfo import ZoneInfo

from openai import OpenAI


BASE_DIR = Path(__file__).resolve().parent
ERROR_LOG_DIR = BASE_DIR / "error_logs"
LOGGER = logging.getLogger(__name__)
OPENAI_API_KEY_PLACEHOLDER = "ここにOpenAI APIキーを入力"


def configured_secret(name: str, default: str = "") -> str:
    value = os.getenv(name, "").strip()
    if value:
        return value
    try:
        import streamlit as st

        return str(st.secrets.get(name, default)).strip()
    except Exception:
        return default


# APIキーは環境変数またはStreamlit Secretsからだけ読み取る。
# リポジトリへ秘密鍵を保存しない。
OPENAI_API_KEY = configured_secret("OPENAI_API_KEY", OPENAI_API_KEY_PLACEHOLDER)
OPENAI_MODEL = configured_secret("OPENAI_MODEL", "gpt-4.1-mini")


def _experiment_context() -> dict[str, str]:
    try:
        import streamlit as st
        from streamlit.runtime.scriptrunner import get_script_run_ctx

        if get_script_run_ctx() is None:
            raise RuntimeError("Streamlitセッション外です")
        return {
            "participant_id": str(st.session_state.get("experiment_participant_id", "")),
            "stage": str(st.session_state.get("experiment_stage", "")),
            "condition": str(st.session_state.get("experiment_condition", "")),
            "method_label": str(st.session_state.get("experiment_method_label", "")),
        }
    except Exception:
        return {"participant_id": "", "stage": "", "condition": "", "method_label": ""}


def _safe_error_text(exc: Exception) -> str:
    text = str(exc)
    for secret in (
        OPENAI_API_KEY,
        configured_secret("SUPABASE_SERVICE_ROLE_KEY"),
    ):
        if secret:
            text = text.replace(secret, "[REDACTED]")
    text = re.sub(r"sk-[0-9A-Za-z_-]{16,}", "[REDACTED]", text)
    return text[:8000]


def _error_category(exc: Exception) -> str:
    status = getattr(exc, "status_code", None)
    text = str(exc).upper()
    if status == 429 or "RATE_LIMIT" in text or "QUOTA" in text:
        return "rate_limit_or_quota"
    if status in (401, 403) or "AUTHENTICATION" in text:
        return "authentication_error"
    if status in (408, 504) or "TIMEOUT" in text:
        return "timeout"
    if status is not None and int(status) >= 500:
        return "service_unavailable"
    if "GETADDRINFO" in text or "CONNECTION" in text:
        return "connection_error"
    return "api_error"


def record_openai_api_error(exc: Exception, category: str | None = None) -> dict[str, Any]:
    occurred_utc = datetime.now(timezone.utc)
    context = _experiment_context()
    payload: dict[str, Any] = {
        "occurred_at_utc": occurred_utc.isoformat(timespec="milliseconds"),
        "occurred_at_jst": occurred_utc.astimezone(ZoneInfo("Asia/Tokyo")).isoformat(
            timespec="milliseconds"
        ),
        "service": "OpenAI API",
        "model": OPENAI_MODEL,
        "category": category or _error_category(exc),
        "error_type": type(exc).__name__,
        "error_message": _safe_error_text(exc),
        "source": "openai_provider.openai_json",
        **context,
    }
    LOGGER.error("OPENAI_API_ERROR %s", json.dumps(payload, ensure_ascii=False))

    try:
        ERROR_LOG_DIR.mkdir(parents=True, exist_ok=True)
        with (ERROR_LOG_DIR / "openai_api_errors.jsonl").open(
            "a", encoding="utf-8", newline="\n"
        ) as file:
            file.write(json.dumps(payload, ensure_ascii=False) + "\n")
    except Exception as log_exc:
        LOGGER.warning("OpenAI APIのローカルログ保存に失敗しました: %s", log_exc)

    try:
        import cloud_store

        owner_key = context["participant_id"] or "system"
        record_key = (
            f"openai_{occurred_utc.strftime('%Y%m%dT%H%M%S_%fZ')}_{uuid4().hex[:8]}"
        )
        cloud_store.upsert("api_error_logs", owner_key, record_key, payload)
    except Exception as log_exc:
        LOGGER.warning("OpenAI APIのSupabaseログ保存に失敗しました: %s", log_exc)
    return payload


def _json_text(text: str) -> str:
    stripped = text.strip()
    if "```" in stripped:
        parts = stripped.split("```")
        if len(parts) >= 3:
            stripped = parts[1].removeprefix("json").strip()
    return stripped


def openai_json(prompt: str) -> Any:
    """OpenAI Responses APIへ問い合わせ、応答をJSONとして返す。"""
    if not OPENAI_API_KEY or OPENAI_API_KEY == OPENAI_API_KEY_PLACEHOLDER:
        exc = RuntimeError("OPENAI_API_KEYが設定されていません。")
        record_openai_api_error(exc, "configuration_error")
        raise RuntimeError(
            "OPENAI_API_KEYが設定されていません。.streamlit/secrets.tomlまたは環境変数に設定してください。"
        )

    client = OpenAI(api_key=OPENAI_API_KEY, timeout=60.0, max_retries=2)
    try:
        response = client.responses.create(
            model=OPENAI_MODEL,
            input=prompt,
        )
        text = response.output_text
    except Exception as exc:
        category = _error_category(exc)
        record_openai_api_error(exc, category)
        messages = {
            "rate_limit_or_quota": "OpenAI APIの利用上限またはレート制限に達しました。",
            "authentication_error": "OpenAI APIキーの認証に失敗しました。",
            "timeout": "OpenAI APIの応答が制限時間内に完了しませんでした。",
            "service_unavailable": "OpenAI APIが一時的に利用できません。",
            "connection_error": "OpenAI APIへの接続に失敗しました。",
        }
        friendly = messages.get(category, "OpenAI APIの呼び出しに失敗しました。")
        raise RuntimeError(f"{friendly} 詳細をエラーログに記録しました。") from exc
    finally:
        client.close()

    try:
        return json.loads(_json_text(text))
    except (json.JSONDecodeError, TypeError) as exc:
        record_openai_api_error(exc, "response_parse_error")
        raise RuntimeError("OpenAI APIの応答をJSONとして解析できませんでした。") from exc
