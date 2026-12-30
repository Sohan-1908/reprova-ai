import json

import httpx
import pytest
from pydantic import BaseModel, SecretStr

from app.core import llm
from app.core.config import get_settings


class Answer(BaseModel):
    text: str
    note: str | None = None


@pytest.fixture
def server(monkeypatch):
    """A pretend LLM server: gives `replies` in order and keeps the requests."""
    replies, requests = [], []
    real_client = httpx.Client

    def handle(request):
        requests.append(request)
        return replies.pop(0)

    monkeypatch.setattr(
        llm.httpx, "Client", lambda **kw: real_client(transport=httpx.MockTransport(handle))
    )
    waits = []
    monkeypatch.setattr(llm.time, "sleep", waits.append)
    monkeypatch.setattr(get_settings(), "groq_api_key", SecretStr("secret-key"))
    monkeypatch.setattr(get_settings(), "llm_base_url", "https://api.groq.com/openai/v1")
    server.replies, server.requests, server.waits = replies, requests, waits
    return server


def ok(content):
    return httpx.Response(200, json={"choices": [{"message": {"content": content}}]})


def ask(**kwargs):
    return llm.complete("m", "rules", "question", Answer, max_tokens=10, **kwargs)


def test_request_and_answer(server):
    server.replies.append(ok('{"text": "hi", "note": null}'))
    assert ask() == Answer(text="hi")
    [request] = server.requests
    assert request.headers["authorization"] == "Bearer secret-key"
    schema = json.loads(request.content)["response_format"]["json_schema"]
    assert schema["strict"] is True
    assert schema["schema"]["required"] == ["text", "note"]
    assert schema["schema"]["additionalProperties"] is False


def test_each_piece_of_work_counts_its_own_tokens(server):
    counted = httpx.Response(
        200,
        json={
            "choices": [{"message": {"content": '{"text": "hi"}'}}],
            "usage": {"total_tokens": 7},
        },
    )
    server.replies += [counted, counted, counted]
    ask()
    with llm.metered() as used:
        ask()
        ask()
    assert used == {"requests": 2, "tokens": 14}


def test_key_is_only_sent_to_groq(server, monkeypatch):
    for url in ("http://localhost:11434/v1", "https://api.groq.com.evil.example/v1"):
        monkeypatch.setattr(get_settings(), "llm_base_url", url)
        server.replies.append(ok('{"text": "hi"}'))
        ask()
        assert "authorization" not in server.requests[-1].headers


def test_missing_key_is_explained(server, monkeypatch):
    monkeypatch.setattr(get_settings(), "groq_api_key", SecretStr(""))
    with pytest.raises(llm.LlmError, match="REPROVA_GROQ_API_KEY"):
        ask()
    assert not server.requests


def test_short_rate_limit_is_waited_for(server):
    server.replies += [httpx.Response(429, headers={"retry-after": "7"}), ok('{"text": "hi"}')]
    assert ask().text == "hi"
    assert server.waits == [7.5]


def test_repeated_short_rate_limits_are_waited_for_up_to_the_total(server):
    limited = httpx.Response(429, headers={"retry-after": "1"})
    server.replies += [limited] * 6 + [ok('{"text": "hi"}')]
    assert ask(max_wait=10).text == "hi"
    server.waits.clear()
    server.replies += [limited] * 20
    with pytest.raises(llm.LlmError, match="limit"):
        ask(max_wait=10)
    assert sum(server.waits) <= 10


def test_long_rate_limit_is_reported(server):
    server.replies.append(httpx.Response(429, headers={"retry-after": "1200"}))
    with pytest.raises(llm.LlmError, match="about 20 minutes"):
        ask()
    assert server.waits == []


def test_bad_output_is_retried_then_reported(server):
    server.replies += [ok("not json"), ok('{"text": "hi"}')]
    assert ask().text == "hi"
    server.replies += [ok("no"), httpx.Response(400, json={}), ok('{"wrong": 1}')]
    with pytest.raises(llm.LlmError, match="usable"):
        ask()


def test_retry_after_unusable_output_asks_for_less_reasoning(server):
    server.replies += [httpx.Response(400, json={}), ok('{"text": "hi"}')]
    llm.complete("openai/gpt-oss-120b", "rules", "question", Answer, max_tokens=10)
    first, second = (json.loads(request.content) for request in server.requests)
    assert "reasoning_effort" not in first
    assert second["reasoning_effort"] == "low"


def test_request_that_is_too_large_is_not_repeated(server):
    server.replies.append(httpx.Response(413, json={}))
    with pytest.raises(llm.LlmError, match="REPROVA_LLM_REQUEST_TOKENS"):
        ask()


class Look(BaseModel):
    """Look something up."""

    query: str


class Point(BaseModel):
    place: Answer


def choice(name, form):
    call = {"function": {"name": name, "arguments": json.dumps(form)}}
    return httpx.Response(200, json={"choices": [{"message": {"tool_calls": [call]}}]})


def choose(*tools):
    return llm.call_tool("m", "rules", "question", tools or (Look, Point), max_tokens=10)


def test_the_model_chooses_a_tool(server):
    server.replies.append(choice("look", {"query": "x"}))
    assert choose() == Look(query="x")
    [request] = server.requests
    body = json.loads(request.content)
    assert body["tool_choice"] == "required"
    look, point = (tool["function"] for tool in body["tools"])
    assert (look["name"], look["description"]) == ("look", "Look something up.")
    assert "$ref" not in json.dumps(point)  # models do not follow references
    assert point["parameters"]["properties"]["place"]["required"] == ["text", "note"]


@pytest.mark.parametrize(
    "refused",
    [
        choice("point", {"place": "here"}),
        httpx.Response(400, json={"error": {"failed_generation": '{"name": "point", "x": 1}'}}),
    ],
)
def test_a_badly_filled_form_is_asked_for_again(server, refused):
    server.replies += [refused, ok('{"place": {"text": "here", "note": null}}')]
    assert choose() == Point(place=Answer(text="here"))
    second = json.loads(server.requests[1].content)
    assert "tools" not in second
    assert second["response_format"]["json_schema"]["name"] == "Point"
    assert "You chose point" in second["messages"][1]["content"]


def test_a_prefix_before_the_name_of_a_tool_is_ignored(server):
    server.replies.append(choice("functions.look", {"query": "x"}))
    assert choose() == Look(query="x")


def test_a_tool_that_was_not_offered_is_not_used(server):
    refused = httpx.Response(400, json={"error": {"failed_generation": '{"name": "run_shell"}'}})
    server.replies += [
        choice("run_shell", {"command": "ls"}),
        refused,
        choice("look", {"query": "x"}),
    ]
    assert choose() == Look(query="x")
    said = [json.loads(request.content)["messages"][1]["content"] for request in server.requests]
    assert said[1] == "question"
    assert said[2] == "question\n\nThere is no tool run_shell now. Choose one of: look, point."
    server.replies += [choice("run_shell", {})] * llm.ATTEMPTS
    with pytest.raises(llm.LlmError, match="usable"):
        choose()


def test_numbers_cost_more_tokens_than_words():
    words, numbers = "a sentence about training", "87.5 | 95.1 | 89.7 | 63.4"
    assert len(words) == len(numbers)
    assert llm.estimate_tokens(numbers) > 2 * llm.estimate_tokens(words)


def test_refused_key_does_not_leak_it(server):
    server.replies.append(httpx.Response(401, json={"error": "secret-key"}))
    with pytest.raises(llm.LlmError) as error:
        ask()
    assert "secret-key" not in str(error.value)
