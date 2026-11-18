"""Model providers. Tests use MockProvider. Live extraction uses local Ollama.

The OpenAI SDK client is the same one the document RAG path uses. Nothing here
selects a paid provider.
"""

from __future__ import annotations

import json
import re
import time
from typing import Protocol

from openai import OpenAI

from src import config
from src.ops.errors import ExtractionError

_FENCE = re.compile(r"```(?:json)?\s*(.*?)```", re.S)


class ModelProvider(Protocol):
    def complete_json(self, system: str, user: str) -> dict: ...

    def complete_text(self, system: str, user: str) -> str: ...


def parse_json_object(text: str) -> dict:
    raw = (text or "").strip()
    if not raw:
        raise ExtractionError("The model returned an empty response. No proposals were stored.")
    fenced = _FENCE.search(raw)
    if fenced:
        raw = fenced.group(1).strip()
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        start = raw.find("{")
        end = raw.rfind("}")
        if start < 0 or end <= start:
            raise ExtractionError(
                "The model did not return JSON. No proposals were stored."
            ) from None
        try:
            data = json.loads(raw[start : end + 1])
        except json.JSONDecodeError as exc:
            raise ExtractionError(
                f"Malformed JSON from the model ({exc}). No proposals were stored."
            ) from None
    if not isinstance(data, dict):
        raise ExtractionError("The model returned JSON that is not an object. No proposals were stored.")
    return data


def _transient(exc: Exception) -> bool:
    name = type(exc).__name__.lower()
    return any(token in name for token in ("connection", "timeout", "connect"))


def openai_client() -> OpenAI:
    kwargs: dict = {"api_key": config.OPENAI_API_KEY or "ollama"}
    if config.OPENAI_BASE_URL:
        kwargs["base_url"] = config.OPENAI_BASE_URL
    return OpenAI(**kwargs)


class OpenAICompatibleProvider:
    """Chat completions against the configured OpenAI-compatible endpoint."""

    def __init__(self, model: str, client: OpenAI | None = None):
        self.model = model
        self.client = client or openai_client()

    def complete_json(self, system: str, user: str) -> dict:
        text = self._complete(system, user, json_mode=True)
        return parse_json_object(text)

    def complete_text(self, system: str, user: str) -> str:
        return self._complete(system, user, json_mode=False).strip()

    def _complete(self, system: str, user: str, *, json_mode: bool) -> str:
        kwargs = {
            "model": self.model,
            "temperature": 0,
            "timeout": 180,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
        }
        if json_mode:
            kwargs["response_format"] = {"type": "json_object"}
        modes = (True, False) if json_mode else (False,)
        last_error: Exception | None = None
        for use_json in modes:
            call_kwargs = dict(kwargs)
            if not use_json:
                call_kwargs.pop("response_format", None)
            for attempt in range(3):
                try:
                    completion = self.client.chat.completions.create(**call_kwargs)
                    return completion.choices[0].message.content or ""
                except Exception as exc:
                    last_error = exc
                    if _transient(exc) and attempt < 2:
                        time.sleep(1.5 * (attempt + 1))
                        continue
                    break
        name = type(last_error).__name__ if last_error else "Error"
        raise ExtractionError(
            f"Local model '{self.model}' did not respond ({name}). "
            "No proposals were stored."
        ) from None


class MockProvider:
    """Deterministic extractor and drafter. It only copies explicit labeled lines."""

    def complete_json(self, system: str, user: str) -> dict:
        from src.ops.extract import parse_labeled_transcript

        match = re.search(r"TRANSCRIPT_START\n(.*)\nTRANSCRIPT_END", user, re.S)
        text = match.group(1) if match else user
        return parse_labeled_transcript(text)

    def complete_text(self, system: str, user: str) -> str:
        return (
            "Draft for officer review. This message has not been sent.\n\n"
            + user.strip()[:1200]
        )


def installed_ollama_models() -> list[str]:
    """Return local Ollama tags. Empty when the daemon is not reachable."""
    import urllib.request

    try:
        with urllib.request.urlopen("http://localhost:11434/api/tags", timeout=3) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
    except Exception as exc:
        raise ExtractionError(
            f"Could not list local Ollama models ({type(exc).__name__}). "
            "Start Ollama or run tests with the mock provider."
        ) from None
    names = []
    for item in payload.get("models") or []:
        name = item.get("name")
        if name:
            names.append(name)
    return names


def pick_json_model(preferred: str | None = None) -> str:
    """Choose an installed local model that can be asked for JSON."""
    installed = installed_ollama_models()
    if not installed:
        raise ExtractionError("ollama list returned no models. No extraction was run.")
    order = []
    for name in (
        preferred,
        config.OPS_EXTRACT_MODEL,
        "qwen2.5:7b-instruct-q4_K_M",
        "qwen2.5:3b",
        "qwen2.5-coder:7b",
        "llama3.1:latest",
        "llama3.2:latest",
        "qwen3.5:4b",
    ):
        if name and name not in order:
            order.append(name)
    for name in order:
        if name in installed:
            return name
    raise ExtractionError(
        "None of the preferred JSON models are installed. "
        f"ollama list has: {', '.join(installed)}"
    )
