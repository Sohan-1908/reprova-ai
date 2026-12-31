# ruff: noqa: F811 (pytest fixtures are used by naming them)
"""Related papers from arXiv, whose answers are replaced."""

import httpx
import pytest

from app.db.models import Job, JobStatus, Paper, PaperChunk, RelatedSearch
from app.ingestion import arxiv
from app.jobs.worker import run_one
from app.retrieval import related
from tests.fakes import use
from tests.test_agents import goal, workspace  # noqa: F401
from tests.test_chat import key, paper_id  # noqa: F401


def entry(id, title, abstract, year=2020):
    return (
        f"<entry><id>http://arxiv.org/abs/{id}v1</id><title>{title}</title>"
        f"<summary>{abstract}</summary><published>{year}-01-01T00:00:00Z</published>"
        "<author><name>A. Author</name></author></entry>"
    )


def feed(*entries):
    return httpx.Response(
        200, text=f'<feed xmlns="http://www.w3.org/2005/Atom">{"".join(entries)}</feed>'
    )


FAR = entry("2001.00001", "Galaxy Surveys", "Telescopes and stars.")
NEAR = entry("2001.00002", "Tiny Classifiers", "We study a tiny model for a small paper.")


@pytest.fixture
def asked(monkeypatch):
    """The requests to arXiv. Each takes the next answer; the last one is repeated."""

    class Arxiv:
        answers = [feed(FAR, NEAR)]
        requests = []

        def handle(self, request):
            self.requests.append(dict(request.url.params))
            answer = self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]
            if isinstance(answer, Exception):
                raise answer
            return answer

    fake = Arxiv()
    fake.requests = []
    real = httpx.Client
    monkeypatch.setattr(
        related.httpx, "Client", lambda **kw: real(transport=httpx.MockTransport(fake.handle))
    )
    monkeypatch.setattr(arxiv, "PAUSE_SECONDS", 0)
    return fake


def look(client, sessions, paper, words="tiny classifiers"):
    response = client.post(f"/api/papers/{paper}/related", json={"words": words})
    assert response.status_code == 202, response.text
    assert response.json()["status"] == "working"
    assert run_one(sessions, 60)
    return client.get(f"/api/papers/{paper}/related").json()


def test_nothing_is_sent_before_the_user_asks(client, paper_id, asked):
    found = client.get(f"/api/papers/{paper_id}/related").json()
    assert found["status"] is None and found["found"] == []
    assert "classifiers" in found["words"]
    assert asked.requests == []


def test_the_closest_papers_come_first(client, sessions, paper_id, asked):
    found = look(client, sessions, paper_id)
    assert found["status"] == "done"
    assert [paper["arxiv_id"] for paper in found["found"]] == ["2001.00002", "2001.00001"]
    assert found["found"][0]["authors"] == ["A. Author"]
    assert found["found"][0]["paper_id"] is None
    assert asked.requests[0]["search_query"] == "all:tiny AND all:classifiers"

    url = f"/api/workspaces/{client.get(f'/api/papers/{paper_id}').json()['workspace_id']}/papers"
    added = client.post(f"{url}/from-arxiv", json={"url": "2001.00002"}).json()
    found = client.get(f"/api/papers/{paper_id}/related").json()["found"]
    assert found[0]["paper_id"] == added["id"]  # it is in the library now


def test_an_uploaded_copy_does_not_find_itself(client, sessions, paper_id, asked):
    title = client.get(f"/api/papers/{paper_id}").json()["title"]
    asked.answers = [feed(entry("2001.00003", title.upper(), "Itself."), NEAR)]
    found = look(client, sessions, paper_id)["found"]
    assert [paper["arxiv_id"] for paper in found] == ["2001.00002"]


def test_a_search_with_few_results_is_widened(client, sessions, paper_id, asked):
    asked.answers = [feed(), feed(NEAR), feed(NEAR, FAR)]
    found = look(client, sessions, paper_id, "one two three four")
    queries = [request["search_query"] for request in asked.requests]
    assert queries == [
        "all:one AND all:two AND all:three AND all:four",
        "all:one AND all:two AND all:three",
        "all:one AND all:two",
    ]
    assert len(found["found"]) == 2


def test_cited_papers_are_looked_up_and_the_paper_itself_is_left_out(
    client, sessions, paper_id, asked
):
    with sessions.begin() as db:
        db.get(Paper, paper_id).source_url = "https://arxiv.org/abs/2001.00001v3"
        chunk = db.query(PaperChunk).filter_by(paper_id=paper_id).first()
        chunk.text += " A. Author. A title. arXiv:1901.00009v2, and nothing else: 1901.00010."
    cited = entry("1901.00009", "Cited", "Something else.")
    asked.answers = [feed(FAR, NEAR), feed(cited)]
    found = look(client, sessions, paper_id)["found"]
    assert asked.requests[1]["id_list"] == "1901.00009"
    assert {paper["arxiv_id"]: paper["cited"] for paper in found} == {
        "2001.00002": False,
        "1901.00009": True,
    }


def test_only_plain_words_reach_arxiv(client, sessions, paper_id, asked):
    look(client, sessions, paper_id, 'tiny" OR all:x) & id_list=1 a b c d e f g')
    (query,) = {request["search_query"] for request in asked.requests[:1]}
    assert query == "all:tiny AND all:or AND all:all AND all:x AND all:id AND all:list"
    assert "id_list" not in asked.requests[0]
    path = f"/api/papers/{paper_id}/related"
    assert client.post(path, json={"words": "///"}).status_code == 422
    assert client.post(path, json={"words": "x" * 300}).status_code == 422


def test_problems_with_arxiv_are_explained(client, sessions, paper_id, asked):
    first = look(client, sessions, paper_id)
    asked.answers = [httpx.ReadTimeout("slow")]
    failed = look(client, sessions, paper_id)
    assert failed["status"] == "failed"
    assert "could not be reached" in failed["error"]
    assert failed["found"] == first["found"]  # the earlier list stays
    asked.answers = [feed(NEAR)]
    again = look(client, sessions, paper_id)
    assert (again["status"], again["error"], len(again["found"])) == ("done", None, 1)


def test_a_search_lost_by_the_worker_is_closed(client, sessions, paper_id, asked):
    client.post(f"/api/papers/{paper_id}/related", json={"words": "tiny"})
    with sessions.begin() as db:
        db.get(Job, db.query(RelatedSearch).one().job_id).status = JobStatus.FAILED
    related.fail_lost_searches()
    assert client.get(f"/api/papers/{paper_id}/related").json()["status"] == "failed"
    assert client.delete(f"/api/papers/{paper_id}").status_code == 204


def test_a_goal_for_related_papers(client, sessions, fake_llm, workspace, asked):
    fake_llm.answers = [use("find_related", paper=1, words=None)]
    found = goal(client, sessions, workspace, "Find papers like this one")
    assert found["related"]["status"] == "working"
    assert "arXiv is being searched" in found["steps"][0]["outcome"]
    assert run_one(sessions, 60)
    (found,) = client.get(f"/api/workspaces/{workspace}/goals").json()
    assert found["related"]["status"] == "done"
    assert asked.requests
