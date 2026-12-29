"""Stand-ins for the search models and the LLM, so that tests need no downloads or network."""

import hashlib

import numpy as np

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
    """Answers calls from a list. A function is given the prompt and returns the answer."""

    def __init__(self):
        self.answers = []
        self.prompts = []

    def complete(self, model, system, user, output, max_tokens, max_wait):
        self.prompts.append(user)
        answer = self.answers.pop(0)
        if isinstance(answer, BaseException):
            raise answer
        return output.model_validate(answer(user) if callable(answer) else answer)
