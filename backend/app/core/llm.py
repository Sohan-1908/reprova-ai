"""Calls a language model for output that fits a Pydantic schema.

Works with any server that has an OpenAI-style chat API and JSON schema output. Groq by default.
"""

import logging
import time
from dataclasses import dataclass
from typing import TypeVar

import httpx
from pydantic import BaseModel, ValidationError

from app.core.config import get_settings

log = logging.getLogger("reprova.llm")

GROQ_URL = "https://api.groq.com/"
MAX_WAIT_SECONDS = 30  # in total for rate limits; a longer wait is reported instead
ATTEMPTS = 3  # for other failures

T = TypeVar("T", bound=BaseModel)


class LlmError(Exception):
    """No usable answer. The message is shown to the user."""


@dataclass(frozen=True)
class Provider:
    name: str
    ready: bool  # false when a key is needed and missing


def provider() -> Provider:
    settings = get_settings()
    if settings.llm_base_url.startswith(GROQ_URL):
        key = settings.groq_api_key
        return Provider("Groq", bool(key and key.get_secret_value().strip()))
    return Provider(httpx.URL(settings.llm_base_url).host, True)


def strict_schema(model: type[BaseModel]) -> dict:
    """Strict mode needs every property to be required and no others to be allowed."""

    def visit(node):
        if isinstance(node, dict):
            node = {key: visit(value) for key, value in node.items() if key != "default"}
            if node.get("type") == "object":
                node["required"] = list(node.get("properties", {}))
                node["additionalProperties"] = False
        elif isinstance(node, list):
            node = [visit(item) for item in node]
        return node

    return visit(model.model_json_schema())


def _wait_text(seconds: float) -> str:
    minutes = round(seconds / 60)
    return f"about {minutes} minutes" if minutes > 1 else "a minute"


def complete(
    model: str,
    system: str,
    user: str,
    output: type[T],
    max_tokens: int,
    max_wait: float = MAX_WAIT_SECONDS,
) -> T:
    settings = get_settings()
    source = provider()
    if not source.ready:
        raise LlmError("No Groq key is set. Add REPROVA_GROQ_API_KEY to .env and restart.")
    headers = {}
    if source.name == "Groq" and settings.groq_api_key:
        headers["Authorization"] = f"Bearer {settings.groq_api_key.get_secret_value().strip()}"
    body = {
        "model": model,
        "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
        "temperature": 0,
        "max_completion_tokens": max_tokens,
        "response_format": {
            "type": "json_schema",
            "json_schema": {
                "name": output.__name__,
                "strict": True,
                "schema": strict_schema(output),
            },
        },
    }
    with httpx.Client(timeout=90) as client:
        attempt, waited = 0, 0.0
        while attempt < ATTEMPTS:
            attempt += 1
            last = attempt == ATTEMPTS
            try:
                response = client.post(
                    f"{settings.llm_base_url.rstrip('/')}/chat/completions",
                    headers=headers,
                    json=body,
                )
            except httpx.HTTPError as exc:
                if last:
                    raise LlmError(f"{source.name} could not be reached. Try again later.") from exc
                time.sleep(attempt)
                continue
            if response.status_code == 429:
                try:
                    wait = float(response.headers.get("retry-after", 5))
                except ValueError:
                    wait = 5
                # Groq names the shortest wait that could work, which is often a little too short.
                wait = max(wait, 1) + 0.5
                if waited + wait > max_wait:
                    log.warning("rate limited: %s", response.text[:300])
                    raise LlmError(
                        f"The {source.name} usage limit is reached. "
                        f"Try again in {_wait_text(wait)}."
                    )
                time.sleep(wait)
                waited += wait
                attempt -= 1
                continue
            if response.status_code >= 500 and not last:
                time.sleep(attempt)
                continue
            if response.status_code in (401, 403):
                raise LlmError(
                    f"{source.name} refused the key. Check REPROVA_GROQ_API_KEY in .env."
                )
            # Groq answers 400 when the model's own output did not fit the schema.
            if response.status_code != 200 and not (response.status_code == 400 and not last):
                log.error("LLM call failed (%s): %s", response.status_code, response.text[:500])
                raise LlmError(f"{source.name} could not answer. See the API log.")
            try:
                if response.status_code == 200:
                    content = response.json()["choices"][0]["message"]["content"]
                    return output.model_validate_json(content)
            except (ValidationError, KeyError, IndexError, ValueError):
                log.warning("LLM output did not fit the schema (attempt %s)", attempt)
    raise LlmError(f"{source.name} did not give a usable answer. Try again.")
