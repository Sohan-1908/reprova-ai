"""The analyst, comparisons, questions to all papers, and what pages show about them."""

import re
import uuid

import pytest

from app.agents import research
from app.agents.analyst import MAX_NOTES
from app.agents.tools import SearchLibrary, Shelf
from app.core import llm
from app.db.models import AgentRun, Comparison, Conversation, PaperProfile
from app.jobs.worker import run_one
from app.retrieval.quotes import contains
from app.schemas.profile import Aspect
from tests.fakes import use
from tests.pdfs import make_paper
from tests.test_agents import goal, workspace  # noqa: F401
from tests.test_chat import QUOTE, key, paper_id, reply  # noqa: F401
from tests.test_critic import finished  # noqa: F401
from tests.test_planning import plan  # noqa: F401
from tests.test_projects import approved, box, dataset, ready  # noqa: F401
from tests.test_report import run  # noqa: F401

# ruff: noqa: F811 (pytest fixtures are used by naming them)

PROBLEM = ("problem", "It studies a tiny model.", "We study a tiny model.")
TRAINING = ("training", "It trains for five epochs with a learning rate of 0.25.", QUOTE)
FAST = "We used a learning rate of 0.5 for five epochs."


def quoted(prompt, quote):
    passages = re.findall(r'<passage number="(\d+)".*?>\n(.*?)\n</passage>', prompt, re.DOTALL)
    number = next((int(n) for n, body in passages if contains(body, quote)), 1)
    return {"passage": number, "text": quote}


def notes(*items, complete=True):
    return lambda prompt: use(
        "take_notes",
        notes=[{"aspect": a, "text": t, "quotes": [quoted(prompt, q)]} for a, t, q in items],
        complete=complete,
    )


SETUP = use("read_section", heading="2.1 Setup")


def analyse(client, sessions, paper):
    response = client.post(f"/api/papers/{paper}/analysis")
    assert response.status_code == 202, response.text
    assert run_one(sessions, 60)
    return client.get(f"/api/papers/{paper}/analysis").json()


@pytest.fixture
def second(client, sessions, workspace):
    content = make_paper("Another Paper On Speed", "0.5")
    paper = client.post(f"/api/workspaces/{workspace}/papers", files={"file": content}).json()
    assert run_one(sessions, 60)
    return paper["id"]


def test_the_analyst_writes_a_profile(client, sessions, fake_llm, paper_id):
    assert client.get(f"/api/papers/{paper_id}/analysis").json() == {"profile": None, "work": None}
    # The abstract is there from the start, so notes can be the first step.
    fake_llm.answers = [notes(TRAINING, PROBLEM, complete=False), SETUP, notes(TRAINING)]
    found = analyse(client, sessions, paper_id)
    assert found["work"]["status"] == "done"
    assert [entry["aspect"] for entry in found["profile"]["entries"]] == ["problem", "training"]
    citation = found["profile"]["entries"][1]["citations"][0]
    assert (citation["quote"], citation["page"], citation["paper_id"]) == (QUOTE, 1, paper_id)
    # The first note on training quoted a passage it did not have yet.
    first = found["work"]["steps"][0]["outcome"]
    assert first == "noted problem; left out 1 (training: its quote is not in the passage)"
    assert "Aspects without a note: contributions, method" in fake_llm.prompts[1]
    assert "- problem: It studies a tiny model." in fake_llm.prompts[1]


def test_notes_need_their_numbers_in_the_quote(client, sessions, fake_llm, paper_id):
    wrong = ("results", "It reaches 99.9%.", "We study a tiny model.")
    fake_llm.answers = [notes(wrong), notes(PROBLEM)]
    found = analyse(client, sessions, paper_id)
    assert "results: 99.9% is not in its quote" in found["work"]["steps"][0]["outcome"]
    assert [entry["aspect"] for entry in found["profile"]["entries"]] == ["problem"]


def test_notes_are_not_repeated_and_not_endless(client, sessions, fake_llm, paper_id):
    many = [("problem", f"Fact {word}.", "We study a tiny model.") for word in "abcdefgh"]
    fake_llm.answers = [notes(PROBLEM, PROBLEM, *many)]
    assert len(analyse(client, sessions, paper_id)["profile"]["entries"]) == MAX_NOTES


def test_a_profile_is_complete_when_every_aspect_has_a_note(client, sessions, fake_llm, paper_id):
    every = [(a.value, f"About {a.value}.", "We study a tiny model.") for a in Aspect]
    fake_llm.answers = [notes(*every, complete=False)]
    assert analyse(client, sessions, paper_id)["work"]["status"] == "done"


def test_a_stopped_analysis(client, sessions, fake_llm, paper_id):
    limit = llm.LlmError("Limit reached")
    fake_llm.answers = [limit]
    found = analyse(client, sessions, paper_id)
    assert (found["profile"], found["work"]["error"]) == (None, "Limit reached")
    fake_llm.answers = [notes(PROBLEM, complete=False), limit]
    found = analyse(client, sessions, paper_id)  # half a profile is kept
    assert found["work"]["status"] == "failed"
    assert len(found["profile"]["entries"]) == 1
    fake_llm.answers = [SETUP, notes(PROBLEM, TRAINING)]
    assert len(analyse(client, sessions, paper_id)["profile"]["entries"]) == 2
    fake_llm.answers = [notes(PROBLEM, complete=False), limit]  # but it replaces no better one
    assert len(analyse(client, sessions, paper_id)["profile"]["entries"]) == 2


def test_one_analysis_at_a_time(client, paper_id, monkeypatch):
    first = client.post(f"/api/papers/{paper_id}/analysis").json()
    assert client.post(f"/api/papers/{paper_id}/analysis").json()["id"] == first["id"]
    monkeypatch.setattr(llm, "provider", lambda: llm.Provider("Groq", False))
    assert client.post(f"/api/papers/{paper_id}/analysis").status_code == 503


def point(kind, text, *numbers):
    return {"kind": kind, "text": text, "notes": list(numbers)}


def checks(*marks):
    """The second look at the points: the words that back each one. None leaves one without any."""
    return {
        "checks": [
            {"point": number, "claims": [{"claim": "", "words": [words], "backed": backed}]}
            for number, (backed, words) in enumerate(marks, start=1)
        ]
    }


def compare(client, sessions, workspace, *papers, **body):
    url = f"/api/workspaces/{workspace}/comparisons"
    response = client.post(url, json={"paper_ids": papers, **body})
    assert response.status_code == 202, response.text
    assert run_one(sessions, 60)
    return client.get(f"/api/comparisons/{response.json()['id']}").json()


def test_papers_side_by_side(client, sessions, fake_llm, workspace, paper_id, second):
    fake_llm.answers = [SETUP, notes(PROBLEM, TRAINING)]
    analyse(client, sessions, paper_id)
    fake_llm.prompts.clear()
    fake_llm.answers = [
        SETUP,
        notes(("training", "The learning rate is 0.5.", FAST)),
        {
            "findings": [
                point("differ", "One uses a learning rate of 0.25, the other 0.5.", 2, 3),
                point("agree", "Both are good.", 1, 2),  # two notes of the same paper
                point("differ", "One reaches 99.9%.", 1, 3),  # in none of the notes
                point("agree", "Both exist.", 7, 8),
                point("differ", "One only trains a model, the other is fast.", 2, 3),
                point("differ", "It is the sole learning rate of one.", 2, 3),
                point("differ", "One costs more to train.", 2, 3),
                point("agree", "Both are trained for days.", 2, 3),  # no quote has these words
                point("agree", "Both are trained.", 2, 3),  # not judged
            ]
        },
        checks((True, "for five epochs"), (False, "for five epochs"), (True, "trained for days")),
        {"checks": []},
    ]
    found = compare(client, sessions, workspace, paper_id, second, focus="learning rates")
    assert (found["status"], found["removed"]) == ("done", 8)
    assert [len(paper["entries"]) for paper in found["papers"]] == [2, 1]
    [kept] = found["points"]
    assert kept["entries"] == [
        {"paper_id": paper_id, "entry": 1},
        {"paper_id": second, "entry": 0},
    ]
    assert "wants to know about: learning rates" in fake_llm.prompts[-3]
    # The second look sees the quotes, and not the notes that were drawn from them.
    assert f": {QUOTE}\nQuote from Another Paper On Speed: {FAST}" in fake_llm.prompts[-2]
    assert "It trains for five epochs" not in fake_llm.prompts[-2]
    # Only the second paper had to be read, and its steps are shown.
    steps = [(s["agent"], s["tool"]) for s in found["work"]["steps"]]
    assert steps == [
        ("comparer", "profile_paper"),
        ("analyst", "read_section"),
        ("analyst", "take_notes"),
        ("comparer", "find_differences"),
    ]
    assert found["work"]["steps"][-1]["outcome"] == "1 points; 8 left out"
    assert client.get(f"/api/papers/{second}/analysis").json()["profile"]
    [listed] = client.get(f"/api/workspaces/{workspace}/comparisons").json()
    assert (listed["id"], "papers" in listed) == (found["id"], False)

    # A comparison quotes its papers, so it goes with them.
    assert client.delete(f"/api/papers/{second}").status_code == 204
    assert client.get(f"/api/comparisons/{found['id']}").status_code == 404
    with sessions() as db:
        assert db.query(PaperProfile).count() == 1


def test_the_table_stays_if_the_last_step_fails(
    client, sessions, fake_llm, workspace, paper_id, second
):
    fake_llm.answers = [notes(PROBLEM), notes(PROBLEM), llm.LlmError("Limit reached")]
    found = compare(client, sessions, workspace, paper_id, second)
    assert (found["status"], found["work"]["error"]) == ("failed", "Limit reached")
    assert len(found["papers"]) == 2
    assert client.delete(f"/api/comparisons/{found['id']}").status_code == 204
    with sessions() as db:
        assert (db.query(Comparison).count(), db.query(PaperProfile).count()) == (0, 2)
        assert db.query(AgentRun).count() == 0


def test_bad_comparisons(client, workspace, paper_id, second):
    url = f"/api/workspaces/{workspace}/comparisons"
    for papers, status in (
        ([paper_id], 422),
        ([paper_id, paper_id], 422),
        ([paper_id, str(uuid.uuid4())], 404),
    ):
        assert client.post(url, json={"paper_ids": papers}).status_code == status
    made = client.post(url, json={"paper_ids": [paper_id, second]}).json()
    assert client.delete(f"/api/comparisons/{made['id']}").status_code == 409


def test_a_question_to_all_papers(client, sessions, fake_llm, workspace, paper_id, second):
    fake_llm.answers = [
        use("ask_library", question="Which learning rates were used?"),
        use("search_library", query="learning rate epochs", paper=None),
        use("search_library", query="learning rate epochs", paper=9),
        reply(("Small Paper used 0.25.", QUOTE), ("Speed used 0.5.", FAST)),
        use("finish", note="The answer is above."),
    ]
    found = goal(client, sessions, workspace, "Which learning rates do my papers use?")
    assert (found["status"], found["error"]) == ("done", None)
    [answer] = found["answers"]
    cited = [s["citations"][0]["paper_id"] for s in answer["exchange"]["statements"]]
    assert cited == [paper_id, second] == [paper["id"] for paper in answer["papers"]]
    assert found["steps"][2]["outcome"] == "Refused: there is no paper 9"
    assert 'paper="2"' in fake_llm.prompts[2]
    # It belongs to the workspace and not to one paper.
    assert client.get(f"/api/papers/{paper_id}/conversations").json() == []
    client.delete(f"/api/papers/{second}")
    assert client.get(f"/api/workspaces/{workspace}/goals").json()[0]["answers"] == []
    with sessions() as db:
        assert db.query(Conversation).count() == 0


def test_one_paper_does_not_crowd_out_the_others(client, workspace, paper_id, second):
    shelf = Shelf([(uuid.UUID(paper_id), "One"), (uuid.UUID(second), "Two")])
    shelf.use(SearchLibrary(why="", query="learning rate", paper=None))
    assert {str(passage.paper_id) for passage in shelf.passages} == {paper_id, second}
    shelf.use(SearchLibrary(why="", query="learning rate", paper=2))
    new = shelf.passages[5:]
    assert new and {str(passage.paper_id) for passage in new} == {second}


def test_goals_for_the_analyst_and_a_comparison(
    client, sessions, fake_llm, workspace, paper_id, second
):
    fake_llm.answers = [use("analyse_paper", paper=2)]  # the newest paper comes first
    found = goal(client, sessions, workspace, "Summarise the small paper")
    assert found["analysis"]["status"] == "queued"
    assert found["analysis"]["paper"]["id"] == paper_id
    fake_llm.answers = [notes(PROBLEM)]
    assert run_one(sessions, 60)

    fake_llm.answers = [
        use("compare_papers", papers=[1], focus=None),
        use("compare_papers", papers=[2, 1], focus=" "),
    ]
    found = goal(client, sessions, workspace, "Compare my papers")
    assert found["steps"][0]["outcome"] == "Refused: choose two to 4 different papers"
    assert found["steps"][1]["input"] == {"papers": "2, 1", "focus": ""}
    assert "Small Paper" in found["comparison"]["title"]
    fake_llm.answers = [notes(PROBLEM), {"findings": []}]
    assert run_one(sessions, 60)
    made = client.get(f"/api/comparisons/{found['comparison']['id']}").json()
    assert (made["status"], made["focus"], made["points"]) == ("done", None, [])


def test_tags_and_words_inside_papers(client, workspace, paper_id, second):
    url = f"/api/papers/{paper_id}"
    tagged = client.patch(url, json={"tags": [" text ", "Fast", "fast"]}).json()
    assert tagged["tags"] == ["text", "Fast"]
    assert client.patch(url, json={"tags": [" "]}).status_code == 422
    found = client.get(f"/api/workspaces/{workspace}/passages", params={"q": "learning rate"})
    assert {item["paper_id"] for item in found.json()} == {paper_id, second}
    assert found.json()[0]["page"] == 1
    empty = client.post("/api/workspaces", json={"name": "empty"}).json()["id"]
    assert client.get(f"/api/workspaces/{empty}/passages?q=rate").json() == []


def test_agent_usage(client, sessions, fake_llm, workspace, paper_id):
    fake_llm.answers = [
        use("ask_paper", paper=9, question="Which rate?"),
        use("finish", note="No."),
        llm.LlmError("Limit reached"),
    ]
    goal(client, sessions, workspace)
    goal(client, sessions, workspace)
    [stats] = client.get("/api/agent-usage").json()["agents"]
    assert (stats["agent"], stats["runs"], stats["done"]) == ("supervisor", 2, 1)
    assert (stats["steps"], stats["refused"], stats["tokens"]) == (2, 0.5, None)


def test_the_start_page_shows_what_waits(client, plan, paper_id):
    found = client.get("/api/overview").json()
    assert [paper["id"] for paper in found["papers"]] == [paper_id]
    assert [(item["kind"], item["id"]) for item in found["waiting"]] == [("plan", plan["id"])]


def test_code_waits_until_it_ran(client, ready, sessions):
    [item] = client.get("/api/overview").json()["waiting"]
    assert (item["kind"], item["id"]) == ("run", ready["id"])


def test_a_run_without_a_proposal_waits_for_nothing(client, finished):
    assert client.get("/api/overview").json()["waiting"] == []


def test_answers_name_papers_by_title_not_number():
    titles = ["BERT: Pre-training of Deep Transformers", "Bag of Tricks"]
    text = "Paper\u202f1 (BERT) reads text; paper 2 does not, and Paper 7 is unknown. Paper 1 wins."
    expected = "BERT reads text; Bag of Tricks does not, and Paper 7 is unknown. BERT wins."
    assert research.with_titles(text, titles) == expected
