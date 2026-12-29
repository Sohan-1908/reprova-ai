"""Calls a language model for output that fits a Pydantic schema.

Works with any server that has an OpenAI-style chat API and JSON schema output. Groq by default.
"""

import json
import logging
import math
import re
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
            node = {
                key: visit(value)
                for key, value in node.items()
                # Titles repeat the names and cost tokens. A property called "title" is a dict.
                if key != "default" and not (key == "title" and isinstance(value, str))
            }
            if node.get("type") == "object":
                node["required"] = list(node.get("properties", {}))
                node["additionalProperties"] = False
        elif isinstance(node, list):
            node = [visit(item) for item in node]
        return node

    return visit(model.model_json_schema())


def estimate_tokens(text: str) -> int:
    """Rough and a little high. Tables of numbers need far more tokens than prose."""
    pieces = re.findall(r"[^\W\d_]+|\d+|[^\w\s]|_", text)
    size = {True: 6, False: 3}  # characters per token, for words and for digits
    count = sum(
        math.ceil(len(piece) / size[piece[0].isalpha()]) if piece[0].isalnum() else 1
        for piece in pieces
    )
    return math.ceil(count * 1.1)


def room_for_prompt(system: str, output: type[BaseModel], max_tokens: int) -> int:
    """Tokens left in one request after the rules, the output form and the answer."""
    form = math.ceil(len(json.dumps(strict_schema(output))) / 3.3)  # measured: 3.6 per token
    return get_settings().llm_request_tokens - estimate_tokens(system) - form - max_tokens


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
            if response.status_code == 413:
                log.error("LLM request too large: %s", response.text[:500])
                raise LlmError(
                    f"The request is larger than {source.name} allows. "
                    "Lower REPROVA_LLM_REQUEST_TOKENS in .env."
                )
            if response.status_code in (401, 403):
                raise LlmError(
                    f"{source.name} refused the key. Check REPROVA_GROQ_API_KEY in .env."
                )
            # Groq answers 400 when the model's own output did not fit the schema.
            if response.status_code not in (200, 400):
                log.error("LLM call failed (%s): %s", response.status_code, response.text[:500])
                raise LlmError(f"{source.name} could not answer. See the API log.")
            try:
                if response.status_code == 200:
                    content = response.json()["choices"][0]["message"]["content"]
                    return output.model_validate_json(content)
            except (ValidationError, KeyError, IndexError, ValueError):
                log.warning("LLM output did not fit the schema (attempt %s)", attempt)
            # Often the model used up its tokens on reasoning. Asking the same again would not help.
            if source.name == "Groq" and "gpt-oss" in model:
                body["reasoning_effort"] = "low"
    raise LlmError(f"{source.name} did not give a usable answer. Try again.")
