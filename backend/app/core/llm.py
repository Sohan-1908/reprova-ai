"""Calls a language model for output that fits a Pydantic schema, or to choose a tool.

Works with any server that has an OpenAI-style chat API with JSON schema output and tool calls.
Groq by default.
"""

import json
import logging
import math
import re
import time
from collections import Counter
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from typing import Any, TypeVar

import httpx
from pydantic import BaseModel, ValidationError

from app.core.config import get_settings

log = logging.getLogger("reprova.llm")

GROQ_URL = "https://api.groq.com/"
MAX_WAIT_SECONDS = 30  # in total for rate limits; a longer wait is reported instead
ATTEMPTS = 3  # for other failures

T = TypeVar("T", bound=BaseModel)
Result = TypeVar("Result")

spent: Counter[str] = Counter()  # tokens and requests of this process by model, for measuring
_meter: ContextVar[Counter[str] | None] = ContextVar("meter", default=None)


class BadForm(Exception):
    """The model chose this tool, but did not fill in its form correctly."""

    def __init__(self, tool: str):
        self.tool = tool


@contextmanager
def metered() -> Iterator[Counter[str]]:
    """Counts the requests and tokens of this piece of work, and not of other threads."""
    used: Counter[str] = Counter()
    token = _meter.set(used)
    try:
        yield used
    finally:
        _meter.reset(token)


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
    return _room(system, strict_schema(output), max_tokens)


def room_for_tools(system: str, tools: Sequence[type[BaseModel]], max_tokens: int) -> int:
    """The same for a request that offers tools."""
    return _room(system, [describe_tool(tool) for tool in tools], max_tokens)


def _room(system: str, form: Any, max_tokens: int) -> int:
    size = math.ceil(len(json.dumps(form)) / 3.3)  # measured: 3.6 per token
    return get_settings().llm_request_tokens - estimate_tokens(system) - size - max_tokens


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
    body = {
        "response_format": {
            "type": "json_schema",
            "json_schema": {
                "name": output.__name__,
                "strict": True,
                "schema": strict_schema(output),
            },
        }
    }

    def read(message: dict[str, Any]) -> T:
        return output.model_validate_json(message["content"])

    return _request(model, system, user, body, read, max_tokens, max_wait)


def tool_name(tool: type[BaseModel]) -> str:
    """SearchPaper is offered as search_paper."""
    return re.sub(r"(?<!^)(?=[A-Z])", "_", tool.__name__).lower()


def describe_tool(tool: type[BaseModel]) -> dict[str, Any]:
    schema = strict_schema(tool)
    parts = schema.pop("$defs", {})

    def inline(node):
        """Models see tool forms as text, in which references to other parts get lost."""
        if isinstance(node, dict):
            if "$ref" in node:
                return inline(parts[node["$ref"].rsplit("/", 1)[-1]])
            return {key: inline(value) for key, value in node.items()}
        return [inline(item) for item in node] if isinstance(node, list) else node

    schema = inline(schema)
    description = " ".join(schema.pop("description", "").split())
    return {
        "type": "function",
        "function": {
            "name": tool_name(tool),
            "description": description,
            "strict": True,
            "parameters": schema,
        },
    }


def call_tool(
    model: str,
    system: str,
    user: str,
    tools: Sequence[type[BaseModel]],
    max_tokens: int,
    max_wait: float = MAX_WAIT_SECONDS,
) -> BaseModel:
    """Let the model choose one of the tools. Returns the filled-in form of that tool."""
    if len(tools) == 1:  # nothing to choose, and models sometimes call a tool they remember
        return complete(model, system, user, tools[0], max_tokens, max_wait)
    offered = {tool_name(tool): tool for tool in tools}
    body = {
        "tools": [describe_tool(tool) for tool in tools],
        "tool_choice": "required",
        "parallel_tool_calls": False,
    }

    def read(message: dict[str, Any]) -> BaseModel:
        call = message["tool_calls"][0]["function"]
        name = call["name"].rsplit(".", 1)[-1]  # sometimes it says functions.answer
        try:
            return offered[name].model_validate_json(call["arguments"])
        except ValidationError:
            raise BadForm(name) from None

    try:
        return _request(model, system, user, body, read, max_tokens, max_wait)
    except BadForm as chosen:
        # Tool forms are not enforced while the model writes, but JSON output is.
        user += f"\n\nYou chose {chosen.tool}. Fill in its form."
        return complete(model, system, user, offered[chosen.tool], max_tokens, max_wait)


def _attempted_tool(response: httpx.Response) -> str | None:
    """Groq refuses a tool call whose form is wrong, and quotes what the model wrote."""
    try:
        written = response.json()["error"]["failed_generation"]
        found = re.search(r'"name"\s*:\s*"(\w+)', written)
    except (KeyError, TypeError, ValueError):
        return None
    return found and found[1]


def _request(
    model: str,
    system: str,
    user: str,
    form: dict[str, Any],
    read: Callable[[dict[str, Any]], Result],
    max_tokens: int,
    max_wait: float,
) -> Result:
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
        **form,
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
                    answer = response.json()
                    tokens = (answer.get("usage") or {}).get("total_tokens", 0)
                    spent[f"{model} requests"] += 1
                    spent[f"{model} tokens"] += tokens
                    if (used := _meter.get()) is not None:
                        used.update(requests=1, tokens=tokens)
                    return read(answer["choices"][0]["message"])
            except (ValidationError, KeyError, IndexError, TypeError, ValueError):
                log.warning("LLM output did not fit (attempt %s): %s", attempt, response.text[:600])
            if response.status_code == 400:
                names = [tool["function"]["name"] for tool in form.get("tools", [])]
                if (tool := _attempted_tool(response)) in names:
                    raise BadForm(tool)
                if tool:  # it would make the same choice again
                    note = f"There is no tool {tool} now. Choose one of: {', '.join(names)}."
                    body["messages"][1]["content"] = f"{user}\n\n{note}"
                log.warning("LLM call refused (attempt %s): %s", attempt, response.text[:600])
            # Often the model used up its tokens on reasoning. Asking the same again would not help.
            if source.name == "Groq" and "gpt-oss" in model:
                body["reasoning_effort"] = "low"
    raise LlmError(f"{source.name} did not give a usable answer. Try again.")
