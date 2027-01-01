import re
import uuid

import pytest
from sqlalchemy import func, select, text

from app.agents import planner
from app.core import llm
from app.core.config import get_settings
from app.db.models import Evidence, ExperimentPlan, Job, JobStatus, PaperChunk, PlanStatus
from app.jobs import queue
from app.jobs.worker import run_one
from app.planning import extract, service
from app.planning.numbers import column_of, not_stated, numbers_in, states
from app.retrieval.quotes import contains
from app.schemas.experiment import restates_result
from tests.pdfs import make_paper

RATE = "We used a learning rate of 0.25 for five epochs."
ROW = "ours | 91.5 | 98.1"


def quoted(prompt, *quotes):
    """Quotes as the LLM gives them, each naming the passage that has it."""
    passages = re.findall(r'<passage number="(\d+)".*?>\n(.*?)\n</passage>', prompt, re.DOTALL)
    return [
        {"passage": next((int(n) for n, body in passages if contains(body, q)), 1), "text": q}
        for q in quotes
    ]


def results(*items):
    """Each item is (value, quote)."""
    return lambda prompt: {
        "results": [
            {
                "method": "ours",
                "dataset": "AG",
                "metric": "test accuracy",
                "unit": "percent",
                "higher_is_better": True,
                "value": value,
                "quotes": quoted(prompt, quote),
            }
            for value, quote in items
        ]
    }


def facts(other=(), **values):
    """Each value is (value, note, *quotes). Settings that are left out are not in the paper."""

    def build(prompt):
        reply = {name: {"value": None, "note": None, "quotes": []} for name in extract.PATHS}
        for name, (value, note, *quotes) in values.items():
            reply[name] = {"value": value, "note": note, "quotes": quoted(prompt, *quotes)}
        reply["other"] = [
            {"name": name, "value": value, "quotes": quoted(prompt, quote)}
            for name, value, quote in other
        ]
        return reply

    return build


GOOD_FACTS = facts(learning_rate=(0.25, None, RATE), epochs=(5, None, RATE))
PROPOSAL = {
    "steps": ["Load the data", "Train the model"],
    "suggestions": [
        {"setting": "training.batch_size", "value": "32", "reason": "A common size."},
        {"setting": "training.seed", "value": "zero", "reason": "Not a number."},
        {"setting": "dataset.split", "value": "Official", "reason": "As the paper says."},
        {"setting": "training.epochs", "value": "9", "reason": "Not asked for."},
    ],
    "risks": ["The data may differ"],
    "memory_mb": 999_999,
    "minutes": 5,
}


@pytest.fixture
def paper_id(client, sessions):
    workspace = client.post("/api/workspaces", json={"name": "w"}).json()["id"]
    paper = client.post(f"/api/workspaces/{workspace}/papers", files={"file": make_paper()}).json()
    assert run_one(sessions, 60)
    return paper["id"]


@pytest.fixture(autouse=True)
def key(monkeypatch):
    monkeypatch.setattr(llm, "provider", lambda: llm.Provider("Groq", True))


def start(client, sessions, paper_id):
    response = client.post(
        f"/api/papers/{paper_id}/reproduction-plans", json={"goal": "accuracy on AG"}
    )
    assert response.status_code == 201
    assert run_one(sessions, 60)
    return get(client, response.json()["id"])


def get(client, plan_id):
    return client.get(f"/api/plans/{plan_id}").json()


def choose(client, sessions, plan):
    body = {"result_id": plan["results"][0]["id"]}
    response = client.post(f"/api/plans/{plan['id']}/target", json=body)
    assert response.status_code == 200
    assert response.json()["status"] == "drafting"
    assert run_one(sessions, 60)
    return get(client, plan["id"])


@pytest.fixture
def plan(client, sessions, paper_id, fake_llm):
    """A plan waiting for review."""
    fake_llm.answers = [results((91.5, ROW)), GOOD_FACTS, PROPOSAL]
    plan = choose(client, sessions, start(client, sessions, paper_id))
    assert plan["status"] == "review", plan["error"]
    return plan


def edit(client, plan, change, content_hash=None):
    spec = client.get(f"/api/plans/{plan['id']}").json()["spec"]
    change(spec)
    body = {"content_hash": content_hash or get(client, plan["id"])["content_hash"], "spec": spec}
    return client.patch(f"/api/plans/{plan['id']}", json=body)


def assumed(value):
    return {"provenance": "assumed", "value": value, "rationale": "My choice", "evidence_ids": []}


def resolve(spec):
    """Decide everything that blocks approval."""
    for group in (spec["dataset"], spec["training"], spec["target"], spec):
        for name, field in group.items():
            if isinstance(field, dict) and field.get("provenance") == "unknown":
                group[name] = assumed(["none"] if name == "preprocessing" else 1)
                if name in ("name", "version", "split", "optimizer", "architecture", "protocol"):
                    group[name] = assumed("x")
    spec["target"]["tolerance"] = 1.0


def decide(client, plan, decision, content_hash=None):
    body = {"content_hash": content_hash or get(client, plan["id"])["content_hash"]}
    return client.post(f"/api/plans/{plan['id']}/{decision}", json=body)


@pytest.mark.parametrize(
    ("quote", "value", "expected"),
    [
        ("a learning rate of 0.25", 0.25, True),
        ("a learning rate of 0.25", 0.2, False),
        ("a learning rate of 0.25", 25, False),
        ("for five epochs", 5, True),
        ("lr = 3 × 10−4", 0.0003, True),
        ("lr = 1e-4", 0.0001, True),
        ("a rate of 10⁻⁴", 0.0001, True),
        ("10M bins", 10_000_000, True),
        ("1,024 units", 1024, True),
        ("dropout of 10%", 0.1, True),
        ("CIFAR-10", 10, True),
        ("no number here", 1, False),
        ("someone tested it", 1, False),  # "one" only counts as a whole word
    ],
)
def test_a_quote_states_a_number(quote, value, expected):
    assert states(quote, value) is expected


def test_absurd_powers_do_not_crash():
    assert numbers_in("0 ^ -1 and 9e99999 and 7") == [7]


def test_numbers_count_as_stated_whatever_signs_were_typed():
    quote = "We chose among 5e-5 and 10^-4 on 15,000 pairs, with five epochs."
    # A hyphen that does not break, a minus, raised digits and a narrow space, as AI models write.
    for typed in ("5e\u20115", "5e\u22125", "10\u207b\u2074", "15\u202f000 pairs", "5 epochs"):
        assert not_stated(typed, quote) == []
    assert not_stated("6e\u20115 on 16\u202f000 pairs", quote) == ["6e-5", "16000"]


def test_column_is_read_from_the_header():
    table = "Table 1: Accuracy\nModel | AG | DBP\nbow | 88.8 | -\nours | 91.5 | 98.1\ntwin | 7 | 7"
    assert column_of(table, "ours | 91.5 | 98.1", 98.1) == "DBP"
    assert column_of(table, "ours | 91.5 | 98.1", 88.8) is None
    assert column_of(table, "twin | 7 | 7", 7) is None  # could be either
    assert column_of("91.5 | 98.1", "91.5 | 98.1", 98.1) is None  # no header
    # The header has no cell above the row names, so its cells are one place off.
    shifted = "BLEU\nEN-DE | EN-FR | Cost\nold | 24.6 | 39.9 | 2\nbase | 27.3 | 38.1"
    assert column_of(shifted, "base | 27.3 | 38.1", 27.3) is None


def test_results_need_a_quote_that_has_the_value(client, sessions, paper_id, fake_llm):
    fake_llm.answers = [results((99.9, ROW), (91.5, "ours | 91.5 | 99.9"), (98.1, ROW))]
    plan = start(client, sessions, paper_id)
    assert plan["status"] == "choosing"
    [result] = plan["results"]
    assert (result["value"], result["table_column"], result["chosen"]) == (98.1, "DBP", False)
    [evidence] = plan["evidence"]
    assert (evidence["page"], evidence["quote"]) == (2, ROW)
    assert result["evidence_ids"] == [evidence["id"]]


def test_passages_fit_the_request_limit(client, sessions, paper_id, monkeypatch):
    def passages(limit):
        monkeypatch.setattr(get_settings(), "llm_request_tokens", limit)
        with sessions() as db:
            budget = extract.fact_budget()
            found = extract.gather(db, uuid.UUID(paper_id), ["learning rate"], budget)
            return extract.format_passages(found), budget

    everything, budget = passages(8000)
    assert "learning rate of 0.25" in everything
    assert "An earlier paper about classifiers" not in everything  # a reference
    assert budget + extract.FACT_TOKENS < 8000
    fewer, budget = passages(4900)
    assert 0 < llm.estimate_tokens(fewer) <= budget < llm.estimate_tokens(everything)


def test_no_matching_result_can_be_retried(client, sessions, paper_id, fake_llm):
    fake_llm.answers = [{"results": []}, results((91.5, ROW))]
    plan = start(client, sessions, paper_id)
    assert plan["status"] == "failed"
    assert "No reported number" in plan["error"]
    assert client.post(f"/api/plans/{plan['id']}/retry").json()["status"] == "finding"
    assert run_one(sessions, 60)
    assert get(client, plan["id"])["status"] == "choosing"


def test_draft_keeps_paper_values_apart_from_suggestions(plan, sessions):
    training = plan["spec"]["training"]
    rate = training["learning_rate"]
    assert (rate["provenance"], rate["value"]) == ("reported", 0.25)
    evidence = {e["id"]: e for e in plan["evidence"]}
    assert evidence[rate["evidence_ids"][0]]["quote"] == RATE
    assert evidence[rate["evidence_ids"][0]]["page"] == 1

    # Not in the paper: no value in the plan, only a suggestion next to it.
    assert training["batch_size"]["provenance"] == "unknown"
    assert training["batch_size"]["value"] is None
    # The seed was not a number, and the epochs were already known.
    assert plan["suggestions"] == {
        "training.batch_size": {"value": 32, "rationale": "A common size."},
        # A setting that was not found cannot be backed by the paper.
        "dataset.split": {
            "value": "Official",
            "rationale": "Suggested by the AI. Check it before you use it.",
        },
    }
    assert plan["spec"]["dataset"]["name"]["value"] == "AG"  # from the chosen result
    assert plan["spec"]["limits"]["memory_mb"] == 4096  # capped at what the sandbox allows
    assert plan["spec"]["target"]["reported_value"] == 91.5
    assert plan["spec"]["target"]["tolerance"] is None
    with sessions() as db:
        chunk = db.get(PaperChunk, uuid.UUID(evidence[rate["evidence_ids"][0]]["chunk_id"]))
        assert contains(chunk.text, RATE)


def test_every_reported_value_has_evidence_in_the_paper(client, sessions, paper_id, fake_llm):
    fake_llm.answers = [
        results((91.5, ROW)),
        facts(
            learning_rate=(0.5, None, RATE),  # a real quote with another number
            batch_size=(64, None, "We used a batch size of 64."),  # an invented quote
            epochs=(5, None),  # no quote
            optimizer=("SGD", None, RATE),
            dataset_split=(None, "Chosen from 0.25", RATE),
            seed=(None, "The seed is 7", RATE),  # a note with a number that is not in the quote
            other=[("layers", "3", RATE), ("rate again", "0.25", RATE), ("depth", None, RATE)],
        ),
        llm.LlmError("No second try."),
        PROPOSAL,
    ]
    plan = choose(client, sessions, start(client, sessions, paper_id))
    training = plan["spec"]["training"]
    for name in ("learning_rate", "batch_size", "epochs"):
        assert training[name]["provenance"] == "unknown"
        assert training[name]["value"] is None
        assert "could not be confirmed" in training[name]["rationale"]
    assert training["optimizer"]["provenance"] == "reported"
    assert list(training["other"]) == ["rate again"]
    split = plan["spec"]["dataset"]["split"]
    assert (split["provenance"], split["rationale"]) == ("unknown", "Chosen from 0.25")
    assert training["seed"]["rationale"] is None

    known = {e["id"] for e in plan["evidence"]}
    with sessions() as db:
        spec = planner.ExperimentSpec.model_validate(plan["spec"])
        for field in service.sourced_fields(spec).values():
            assert {str(id) for id in field.evidence_ids} <= known
            assert field.provenance != "reported" or field.evidence_ids
        for item in db.scalars(select(Evidence)):
            assert contains(db.get(PaperChunk, item.chunk_id).text, item.quote)


@pytest.mark.parametrize(
    ("name", "value", "expected"),
    [
        ("accuracy on AG", "91.5", True),
        ("Accuracy", "91.5% after 5 epochs", True),
        ("accuracy on Yelp", "98.1", False),
        ("hidden units", "91.5", False),
        ("learning rate", "0.915", False),
    ],
)
def test_the_result_is_told_apart_from_a_setting(name, value, expected):
    assert restates_result(name, value, "test accuracy", 91.5) is expected


def test_the_result_is_not_kept_as_a_setting(client, sessions, paper_id, fake_llm):
    found = facts(other=[("accuracy on AG", "91.5", ROW), ("Yelp score", "98.1", ROW)])
    fake_llm.answers = [results((91.5, ROW)), found, PROPOSAL]
    plan = choose(client, sessions, start(client, sessions, paper_id))
    assert plan["status"] == "review", plan["error"]
    assert list(plan["spec"]["training"]["other"]) == ["Yelp score"]


def test_unconfirmed_values_are_asked_for_once_more(client, sessions, paper_id, fake_llm):
    first = facts(epochs=(5, None), learning_rate=(0.25, None, RATE), other=[("a", "0.25", RATE)])
    second = facts(epochs=(5, None, RATE), learning_rate=(None, None), other=[("b", "5", RATE)])
    fake_llm.answers = [results((91.5, ROW)), first, second, PROPOSAL]
    plan = choose(client, sessions, start(client, sessions, paper_id))
    training = plan["spec"]["training"]
    assert (training["epochs"]["provenance"], training["epochs"]["value"]) == ("reported", 5)
    assert training["learning_rate"]["value"] == 0.25  # confirmed the first time, so it stays
    assert set(training["other"]) == {"a", "b"}
    assert fake_llm.prompts[2].endswith("make the value null: epochs")
    # Every quote that is stored is used, and the other way round.
    spec = planner.ExperimentSpec.model_validate(plan["spec"])
    used = {str(id) for f in service.sourced_fields(spec).values() for id in f.evidence_ids}
    assert used == {e["id"] for e in plan["evidence"]}


def test_limit_reached_while_asking_again_keeps_the_first_answer(
    client, sessions, paper_id, fake_llm
):
    first = facts(epochs=(5, None), learning_rate=(0.25, None, RATE))
    fake_llm.answers = [results((91.5, ROW)), first, llm.LlmError("Limit reached."), PROPOSAL]
    plan = choose(client, sessions, start(client, sessions, paper_id))
    assert plan["status"] == "review"
    assert plan["spec"]["training"]["epochs"]["value"] is None
    assert plan["spec"]["training"]["learning_rate"]["value"] == 0.25


def test_limit_reached_while_drafting_keeps_the_finished_steps(
    client, sessions, paper_id, fake_llm
):
    fake_llm.answers = [results((91.5, ROW)), GOOD_FACTS, llm.LlmError("Limit reached.")]
    plan = choose(client, sessions, start(client, sessions, paper_id))
    assert (plan["status"], plan["error"]) == ("failed", "Limit reached.")

    fake_llm.answers = [PROPOSAL]  # the facts are not extracted again
    assert client.post(f"/api/plans/{plan['id']}/retry").json()["status"] == "drafting"
    assert run_one(sessions, 60)
    assert get(client, plan["id"])["status"] == "review"
    assert fake_llm.answers == []


def test_a_worker_crash_continues_where_it_stopped(client, sessions, paper_id, fake_llm):
    fake_llm.answers = [results((91.5, ROW)), GOOD_FACTS, KeyboardInterrupt()]
    plan = start(client, sessions, paper_id)
    client.post(f"/api/plans/{plan['id']}/target", json={"result_id": plan["results"][0]["id"]})
    with pytest.raises(KeyboardInterrupt):  # nothing is recorded, as if the process was killed
        run_one(sessions, 60)
    assert get(client, plan["id"])["status"] == "drafting"

    with sessions() as db:
        db.execute(text("UPDATE jobs SET lease_expires_at = now() - interval '1 hour'"))
        db.commit()
    fake_llm.answers = [PROPOSAL]
    assert run_one(sessions, 60)
    assert get(client, plan["id"])["status"] == "review"


def test_jobs_that_run_again_change_nothing(client, sessions, plan, fake_llm):
    calls = len(fake_llm.prompts)
    for _ in range(2):
        planner.advance_plan({"plan_id": plan["id"]})
    assert get(client, plan["id"]) == plan
    assert len(fake_llm.prompts) == calls


def test_choosing_twice_or_from_another_plan_is_refused(client, sessions, paper_id, fake_llm):
    fake_llm.answers = [results((91.5, ROW)), results((91.5, ROW))]
    first, second = (start(client, sessions, paper_id) for _ in range(2))
    own, other = first["results"][0]["id"], second["results"][0]["id"]
    url = f"/api/plans/{first['id']}/target"
    assert client.post(url, json={"result_id": other}).status_code == 422
    assert client.post(url, json={"result_id": own}).status_code == 200
    assert client.post(url, json={"result_id": own}).status_code == 409


def test_approval_needs_every_blocker_resolved(client, sessions, plan):
    response = decide(client, plan, "approve")
    assert response.status_code == 409
    assert "tolerance" in response.json()["detail"]
    edited = edit(client, plan, resolve).json()
    assert edited["blockers"] == []
    approved = decide(client, plan, "approve").json()
    assert approved["status"] == "approved"
    [approval] = approved["approvals"]
    assert approval["content_hash"] == edited["content_hash"]
    assert run_one(sessions, 60)  # the workflow moves on
    with planner.checkpoints() as saver:
        graph = planner.GRAPH.compile(checkpointer=saver)
        assert graph.get_state(planner._config(uuid.UUID(plan["id"]))).next == ()


def test_an_edit_needs_a_new_approval(client, sessions, plan):
    edit(client, plan, resolve)
    decide(client, plan, "approve")
    edited = edit(client, plan, lambda spec: spec["target"].update(tolerance=2.0)).json()
    assert edited["status"] == "review"
    with sessions() as db:
        assert not service.is_approved(db, db.get(ExperimentPlan, uuid.UUID(plan["id"])))
        # Even a row changed behind the app's back does not pass for the approved plan.
        db.execute(text("UPDATE experiment_plans SET status = 'approved'"))
        db.commit()
        assert not service.is_approved(db, db.get(ExperimentPlan, uuid.UUID(plan["id"])))
        db.execute(text("UPDATE experiment_plans SET status = 'review'"))
        db.commit()
    assert decide(client, plan, "approve").status_code == 200
    with sessions() as db:
        assert service.is_approved(db, db.get(ExperimentPlan, uuid.UUID(plan["id"])))


def test_only_the_plan_on_screen_can_be_decided_or_edited(client, plan):
    old = plan["content_hash"]
    edit(client, plan, resolve)
    assert decide(client, plan, "approve", old).status_code == 409
    assert decide(client, plan, "reject", old).status_code == 409
    assert edit(client, plan, lambda spec: spec.update(name="x"), old).status_code == 409


def test_rejected_plan_can_be_edited_into_review(client, plan):
    assert decide(client, plan, "reject").json()["status"] == "rejected"
    assert decide(client, plan, "approve").status_code == 409
    assert edit(client, plan, lambda s: s.update(name="Other")).json()["status"] == "review"


@pytest.mark.parametrize(
    "change",
    [
        lambda s: s["training"]["learning_rate"].update(value=0.5),
        lambda s: s["training"]["batch_size"].update(
            provenance="reported",
            value=8,
            evidence_ids=s["training"]["learning_rate"]["evidence_ids"],
        ),
        lambda s: s["training"]["other"].update(
            depth={"provenance": "reported", "value": "2", "evidence_ids": [str(uuid.uuid4())]}
        ),
        lambda s: s["training"].update(
            seed={**assumed(1), "evidence_ids": [str(uuid.uuid4())]},
        ),
        lambda s: s["target"].update(reported_value=80.0),
        lambda s: s.update(paper_id=str(uuid.uuid4())),
        lambda s: s["limits"].update(memory_mb=1_000_000),
        lambda s: s["training"].update(seed={"provenance": "assumed", "value": 1}),
    ],
)
def test_edits_cannot_misstate_the_paper_or_exceed_limits(client, plan, change):
    assert edit(client, plan, change).status_code == 422
    assert get(client, plan["id"]) == plan


def test_a_reported_value_can_be_replaced_by_a_choice_and_restored(client, plan):
    edited = edit(client, plan, lambda s: s["training"].update(learning_rate=assumed(0.5)))
    assert edited.status_code == 200
    paper_value = plan["draft"]["training"]["learning_rate"]
    restored = edit(client, plan, lambda s: s["training"].update(learning_rate=paper_value))
    assert restored.json()["content_hash"] == plan["content_hash"]


def test_deleting_removes_the_saved_steps(client, sessions, plan, paper_id):
    def threads():
        with sessions() as db:
            return db.scalar(text("SELECT count(*) FROM langgraph.checkpoints"))

    before = threads()
    assert before > 0
    assert client.delete(f"/api/papers/{paper_id}").status_code == 204
    assert client.get(f"/api/plans/{plan['id']}").status_code == 404
    assert threads() < before
    with sessions() as db:
        assert db.scalar(select(func.count()).select_from(Evidence)) == 0


def test_plan_deleted_while_the_worker_is_busy(client, sessions, paper_id, fake_llm):
    def delete_first(prompt):
        [plan] = client.get(f"/api/papers/{paper_id}/reproduction-plans").json()
        assert client.delete(f"/api/plans/{plan['id']}").status_code == 204
        return results((91.5, ROW))(prompt)

    fake_llm.answers = [delete_first]
    client.post(f"/api/papers/{paper_id}/reproduction-plans", json={"goal": "accuracy on AG"})
    assert run_one(sessions, 60)
    with sessions() as db:
        assert db.scalar(select(func.count()).select_from(ExperimentPlan)) == 0
        assert {job.status for job in db.scalars(select(Job))} == {JobStatus.SUCCEEDED}


def test_plan_whose_worker_keeps_dying_is_failed(client, sessions, paper_id):
    client.post(f"/api/papers/{paper_id}/reproduction-plans", json={"goal": "accuracy on AG"})
    with sessions() as db:
        for _ in range(4):
            queue.claim_next(db, -1)
    service.fail_lost_plans()
    [plan] = client.get(f"/api/papers/{paper_id}/reproduction-plans").json()
    assert plan["status"] == PlanStatus.FAILED
