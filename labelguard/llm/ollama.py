"""Talk only to a local Ollama server. Cloud model names are never selected."""

from __future__ import annotations

import json
import re
from typing import Any

import httpx

from labelguard.config import OLLAMA_HOST, OLLAMA_TIMEOUT


class OllamaError(RuntimeError):
    pass


class OllamaClient:
    def __init__(self, host: str = OLLAMA_HOST, timeout: float = OLLAMA_TIMEOUT) -> None:
        self.host = host.rstrip("/")
        self.timeout = timeout

    def list_models(self) -> list[dict]:
        try:
            response = httpx.get(f"{self.host}/api/tags", timeout=10)
            response.raise_for_status()
        except httpx.HTTPError as exc:
            raise OllamaError("Ollama is not running on this computer.") from exc
        return list(response.json().get("models") or [])

    def resolve(self, preferred: str, *, need_vision: bool) -> tuple[str | None, str]:
        try:
            models = self.list_models()
        except OllamaError as exc:
            return None, str(exc)
        local = [model for model in models if not _is_remote(model)]
        match = _find_named(local, preferred)
        if match and (not need_vision or _has_vision(match)):
            return match["name"], ""
        pool = [model for model in local if _has_vision(model)] if need_vision else [
            model for model in local if "embedding" not in (model.get("capabilities") or [])
        ]
        pool.sort(key=lambda model: int(model.get("size") or 0), reverse=True)
        if pool:
            chosen = pool[0]["name"]
            return chosen, (
                f"Configured model {preferred} is not installed locally. Using {chosen}."
            )
        return None, f"No local {'vision ' if need_vision else ''}model is installed. Pull {preferred} with Ollama."

    def chat(
        self,
        model: str,
        prompt: str,
        *,
        images: list[str] | None = None,
        json_mode: bool = True,
        num_predict: int | None = None,
        timeout: float | None = None,
    ) -> str:
        message: dict[str, Any] = {"role": "user", "content": prompt}
        if images:
            message["images"] = images
        options: dict[str, Any] = {"temperature": 0}
        if num_predict is not None:
            options["num_predict"] = num_predict
        payload: dict[str, Any] = {
            "model": model,
            "messages": [message],
            "stream": False,
            "think": False,
            "options": options,
        }
        if json_mode:
            payload["format"] = "json"
        try:
            data = self._post(payload, timeout=timeout)
        except OllamaError as exc:
            # A timeout means the model is still working. Sending the page again
            # cancels that work. Retry only when the server rejects the think flag.
            if "think" not in payload or not _rejected_option(exc):
                raise
            payload.pop("think", None)
            data = self._post(payload, timeout=timeout)
        content = ((data.get("message") or {}).get("content") or "").strip()
        if not content:
            content = ((data.get("message") or {}).get("thinking") or "").strip()
        return content

    def _post(self, payload: dict, timeout: float | None = None) -> dict:
        try:
            response = httpx.post(
                f"{self.host}/api/chat",
                json=payload,
                timeout=self.timeout if timeout is None else timeout,
            )
            response.raise_for_status()
        except httpx.HTTPError as exc:
            raise OllamaError(f"The local model request failed: {exc}") from exc
        return response.json()


def parse_json_object(text: str) -> dict | None:
    if not text:
        return None
    cleaned = re.sub(r"<think>.*?</think>", "", text, flags=re.S).strip()
    cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", cleaned, flags=re.I)
    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start < 0 or end <= start:
        return None
    try:
        data = json.loads(cleaned[start : end + 1])
    except json.JSONDecodeError:
        return None
    return data if isinstance(data, dict) else None


def _rejected_option(exc: OllamaError) -> bool:
    text = str(exc).lower()
    return "400" in text or "think" in text


def _is_remote(model: dict) -> bool:
    name = str(model.get("name") or "")
    if name.endswith(":cloud") or ".cloud" in name:
        return True
    if model.get("remote_host") or model.get("remote_model"):
        return True
    return False


def _has_vision(model: dict) -> bool:
    return "vision" in (model.get("capabilities") or [])


def _find_named(models: list[dict], preferred: str) -> dict | None:
    for model in models:
        if model.get("name") == preferred:
            return model
    short = preferred.split(":")[0]
    for model in models:
        name = str(model.get("name") or "")
        if name == short or name.split(":")[0] == short:
            return model
    return None
