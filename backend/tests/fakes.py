"""Stand-ins for the search models and the LLM, so that tests need no downloads or network."""

import hashlib

import numpy as np

from app.core import llm
from app.retrieval.search import words


def embed(texts):
    """Texts that share words get similar vectors."""
    vectors = np.zeros((len(texts), 384))
    for row, text in enumerate(texts):
        for word in words(text):
            vectors[row, int(hashlib.md5(word.encode()).hexdigest(), 16) % 384] += 1
        vectors[row, 0] += 1e-6
    return vectors / np.linalg.norm(vectors, axis=1, keepdims=True)


def rerank(query, texts):
    return [float(len(set(words(query)) & set(words(text)))) for text in texts]


class FakeLlm:
    """Answers calls from a list. A function is given the prompt and returns the answer.

    An agent's choice is `use("tool_name", ...)`.
    """

    def __init__(self):
        self.answers = []
        self.prompts = []

    def complete(self, model, system, user, output, max_tokens, max_wait):
        return output.model_validate(self._next(user))

    def call_tool(self, model, system, user, tools, max_tokens, max_wait):
        name, form = self._next(user)
        offered = {llm.tool_name(tool): tool for tool in tools}
        assert name in offered, f"{name} is not offered, only {', '.join(offered)}"
        return offered[name].model_validate({"why": "It helps."} | form)

    def _next(self, prompt):
        self.prompts.append(prompt)
        answer = self.answers.pop(0)
        if isinstance(answer, BaseException):
            raise answer
        return answer(prompt) if callable(answer) else answer


def use(name, **form):
    return name, form
