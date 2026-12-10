"""Shared OpenAI (GPT) client for the LLM agents.

Every LLM agent in the app (classify, input assistant, settlement review) goes
through this module so the provider, model, timeout and retry policy live in
one place.  The API key is read from the environment only; it is never logged
or returned to a client.
"""

from __future__ import annotations

import json
import logging
import os
import time
from typing import Any

log = logging.getLogger(__name__)

DEFAULT_MODEL = "gpt-5.4-mini"
DEFAULT_STT_MODEL = "gpt-4o-mini-transcribe"


class LLMUnavailable(RuntimeError):
    """Raised when no key is configured or every attempt failed."""


def openai_configured() -> bool:
    return bool(os.getenv("OPENAI_API_KEY", "").strip())


def openai_model() -> str:
    return os.getenv("OPENAI_MODEL", "").strip() or DEFAULT_MODEL


def stt_model() -> str:
    return os.getenv("OPENAI_STT_MODEL", "").strip() or DEFAULT_STT_MODEL


def _timeout() -> float:
    try:
        return max(5.0, float(os.getenv("OPENAI_TIMEOUT_SECONDS", "40")))
    except ValueError:
        return 40.0


def _client() -> Any:
    key = os.getenv("OPENAI_API_KEY", "").strip()
    if not key:
        raise LLMUnavailable("OPENAI_API_KEY is not configured")
    from openai import OpenAI

    return OpenAI(api_key=key, timeout=_timeout(), max_retries=0)


def _reasoning_kwargs(model: str) -> dict[str, Any]:
    # Reasoning models accept a low effort hint; classic chat models reject it.
    if model.startswith(("gpt-5", "o3", "o4")):
        return {"reasoning_effort": "low"}
    return {}


def chat_json(
    *,
    system: str,
    user: str,
    schema: dict[str, Any],
    schema_name: str,
    strict: bool = True,
    max_tokens: int = 4000,
) -> dict[str, Any]:
    """Return a JSON object that matches ``schema`` (structured outputs).

    One retry is made for rate limits, timeouts and 5xx answers.  Any other
    failure raises :class:`LLMUnavailable` so callers can fall back to rules.
    """
    model = openai_model()
    client = _client()
    last: Exception | None = None
    extra = _reasoning_kwargs(model)
    for attempt in range(3):
        if attempt:
            time.sleep(2)
        try:
            response = client.chat.completions.create(
                model=model,
                messages=[
                    {"role": "system", "content": system},
                    {"role": "user", "content": user},
                ],
                response_format={
                    "type": "json_schema",
                    "json_schema": {"name": schema_name, "strict": strict, "schema": schema},
                },
                max_completion_tokens=max_tokens,
                **extra,
            )
            content = response.choices[0].message.content or ""
            value = json.loads(content)
            if not isinstance(value, dict):
                raise ValueError("model output must be a JSON object")
            return value
        except Exception as exc:  # provider errors are recoverable by design
            last = exc
            status = getattr(exc, "status_code", None)
            retryable = status in {408, 429, 500, 502, 503, 504} or "timeout" in type(
                exc
            ).__name__.lower()
            log.warning(
                "caught_error openai %s attempt=%s status=%s", type(exc).__name__, attempt, status
            )
            if status == 400 and extra:
                # Some models reject the reasoning hint; retry once without it.
                extra = {}
                continue
            if not retryable or attempt >= 1:
                break
    raise LLMUnavailable(f"OpenAI request failed: {type(last).__name__}") from last


def chat_text(*, system: str, user: str, max_tokens: int = 800) -> str:
    model = openai_model()
    client = _client()
    try:
        response = client.chat.completions.create(
            model=model,
            messages=[
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            max_completion_tokens=max_tokens,
            **_reasoning_kwargs(model),
        )
    except Exception as exc:
        log.warning("caught_error openai text %s", type(exc).__name__)
        raise LLMUnavailable(f"OpenAI request failed: {type(exc).__name__}") from exc
    return str(response.choices[0].message.content or "").strip()


def transcribe(audio: bytes, *, filename: str) -> str:
    client = _client()
    try:
        result = client.audio.transcriptions.create(
            model=stt_model(), file=(filename or "recording.webm", audio), language="ko"
        )
    except Exception as exc:
        log.warning("caught_error openai stt %s", type(exc).__name__)
        raise LLMUnavailable(f"OpenAI transcription failed: {type(exc).__name__}") from exc
    return str(getattr(result, "text", "") or "")
