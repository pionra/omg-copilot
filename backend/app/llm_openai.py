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
OPENROUTER_BASE_URL = "https://openrouter.ai/api/v1"
OPENROUTER_DEFAULT_MODEL = "openai/gpt-5.4-mini"
OPENROUTER_DEFAULT_STT_MODEL = "openai/gpt-4o-transcribe"


class LLMUnavailable(RuntimeError):
    """Raised when no key is configured or every attempt failed."""


def _openrouter_key() -> str:
    return os.getenv("OPENROUTER_API_KEY", "").strip()


def using_openrouter() -> bool:
    """OpenRouter is used when its key is set (OpenAI-compatible API, prepaid credits)."""
    return bool(_openrouter_key())


def _api_key() -> str:
    return _openrouter_key() or os.getenv("OPENAI_API_KEY", "").strip()


def _base_url() -> str | None:
    explicit = os.getenv("OPENAI_BASE_URL", "").strip()
    if explicit:
        return explicit
    return OPENROUTER_BASE_URL if using_openrouter() else None


def openai_configured() -> bool:
    return bool(_api_key())


def openai_model() -> str:
    default = OPENROUTER_DEFAULT_MODEL if using_openrouter() else DEFAULT_MODEL
    return os.getenv("OPENAI_MODEL", "").strip() or default


def stt_model() -> str:
    default = OPENROUTER_DEFAULT_STT_MODEL if using_openrouter() else DEFAULT_STT_MODEL
    return os.getenv("OPENAI_STT_MODEL", "").strip() or default


def provider_label() -> str:
    return "openrouter" if using_openrouter() else "openai"


def _timeout() -> float:
    try:
        return max(5.0, float(os.getenv("OPENAI_TIMEOUT_SECONDS", "40")))
    except ValueError:
        return 40.0


def _client() -> Any:
    key = _api_key()
    if not key:
        raise LLMUnavailable("OPENAI_API_KEY or OPENROUTER_API_KEY is not configured")
    from openai import OpenAI

    headers = {"X-Title": "OMG Copilot"} if using_openrouter() else None
    return OpenAI(
        api_key=key,
        base_url=_base_url(),
        timeout=_timeout(),
        max_retries=0,
        default_headers=headers,
    )


def _reasoning_kwargs(model: str) -> dict[str, Any]:
    # Reasoning models accept a low effort hint; classic chat models reject it.
    name = model.split("/", 1)[-1]
    if not name.startswith(("gpt-5", "o3", "o4")):
        return {}
    if using_openrouter():
        return {"extra_body": {"reasoning": {"effort": "low"}}}
    return {"reasoning_effort": "low"}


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
    if using_openrouter():
        return _openrouter_transcribe(audio, filename=filename)
    client = _client()
    try:
        result = client.audio.transcriptions.create(
            model=stt_model(), file=(filename or "recording.webm", audio), language="ko"
        )
    except Exception as exc:
        log.warning("caught_error openai stt %s", type(exc).__name__)
        raise LLMUnavailable(f"OpenAI transcription failed: {type(exc).__name__}") from exc
    return str(getattr(result, "text", "") or "")


def _openrouter_transcribe(audio: bytes, *, filename: str) -> str:
    """OpenRouter STT takes base64 JSON (``input_audio``) rather than multipart."""
    import base64
    from urllib import error as url_error
    from urllib import request as url_request

    extension = (filename or "recording.webm").rsplit(".", 1)[-1].lower()
    supported = {"wav", "mp3", "flac", "m4a", "ogg", "webm", "aac"}
    audio_format = extension if extension in supported else "webm"
    body = json.dumps(
        {
            "model": stt_model(),
            "input_audio": {
                "data": base64.b64encode(audio).decode("ascii"),
                "format": audio_format,
            },
            "language": "ko",
        }
    ).encode("utf-8")
    request = url_request.Request(
        f"{(_base_url() or OPENROUTER_BASE_URL).rstrip('/')}/audio/transcriptions",
        data=body,
        headers={
            "Authorization": f"Bearer {_api_key()}",
            "Content-Type": "application/json",
            "X-Title": "OMG Copilot",
        },
        method="POST",
    )
    try:
        with url_request.urlopen(request, timeout=_timeout()) as response:
            value = json.loads(response.read().decode("utf-8"))
    except (url_error.URLError, TimeoutError, OSError, ValueError) as exc:
        log.warning("caught_error openrouter stt %s", type(exc).__name__)
        raise LLMUnavailable(f"OpenRouter transcription failed: {type(exc).__name__}") from exc
    return str(value.get("text", "") if isinstance(value, dict) else "")
