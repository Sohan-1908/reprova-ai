import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Fragment, useState, type FormEvent } from "react";
import { Link, useNavigate } from "react-router";

import { deleteAgentRun, isWorking, listGoals, setGoal, type Goal } from "./api";
import { Answer } from "./Answer";
import { Steps } from "./Steps";
import { Badge, input, panel, primary, quietDelete, when } from "./ui";

const NEXT: Record<NonNullable<Goal["plan"]>["status"], string> = {
  finding: "The planning agent is looking for the reported number.",
  choosing: "Next: pick the number to reproduce.",
  drafting: "The planning agent is drafting the plan.",
  review: "Next: check the plan and decide.",
  approved: "You approved this plan.",
  rejected: "You rejected this plan.",
  failed: "The plan could not be made.",
};

const outcome = (work: Parameters<typeof isWorking>[0], working: string, done: string) =>
  isWorking(work)
    ? working
    : work.status === "failed"
      ? "It stopped before it was finished. Open it to see why."
      : done;

function GoalItem({ goal, onDelete }: { goal: Goal; onDelete: () => void }) {
  const navigate = useNavigate();
  const working = isWorking(goal);
  return (
    <li className="space-y-3 px-5 py-4">
      <div className="flex flex-wrap items-start justify-between gap-x-6 gap-y-1">
        <div className="min-w-0 flex-1 basis-64">
          <h3 className="break-words font-semibold">{goal.goal}</h3>
          <p className="text-sm text-muted">{when(goal.created_at)}</p>
        </div>
        {working && <Badge label="Working" tone="busy" />}
        {goal.status === "failed" && <Badge label="Stopped" tone="bad" />}
        {!working && (
          <button
            type="button"
            aria-label={`Remove “${goal.goal}” from this list`}
            onClick={onDelete}
            className={quietDelete}
          >
            Remove
          </button>
        )}
      </div>
      {working && <Steps steps={goal.steps} live />}
      {goal.error && (
        <p role="alert" className="text-bad">
          {goal.error}
        </p>
      )}
      {goal.answers.map(({ papers, exchange }) => (
        <article key={exchange.id} className="space-y-2 border-l-2 border-line-strong pl-4">
          <p className="break-words text-sm text-muted">
            {exchange.question !== goal.goal && exchange.question}
            {papers.length > 0 && " Answered from "}
            {papers.map((paper, index) => (
              <Fragment key={paper.id}>
                {index > 0 && ", "}
                <Link
                  to={`/papers/${paper.id}`}
                  className="font-paper text-base text-accent hover:underline"
                >
                  {paper.title}
                </Link>
              </Fragment>
            ))}
          </p>
          <Answer
            exchange={{ ...exchange, steps: [] }} // they are among the steps of the goal
            openChunk={null}
            papers={papers}
            onOpen={(chunk, page, paper) =>
              navigate(`/papers/${paper ?? papers[0]!.id}?chunk=${chunk}&page=${page}`)
            }
          />
        </article>
      ))}
      {goal.plan && (
        <p>
          <Link to={`/plans/${goal.plan.id}`} className="font-medium text-accent hover:underline">
            Open the plan: {goal.plan.goal}
          </Link>{" "}
          <span className="text-soft">{NEXT[goal.plan.status]}</span>
        </p>
      )}
      {goal.review && (
        <p>
          <Link
            to={`/runs/${goal.review.run_id}/report`}
            className="font-medium text-accent hover:underline"
          >
            Open the report: {goal.review.name}
          </Link>{" "}
          <span className="text-soft">
            {outcome(goal.review, "The critic is looking into this run.", "The critic has finished.")}
          </span>
        </p>
      )}
      {goal.analysis && (
        <p>
          <Link
            to={`/papers/${goal.analysis.paper.id}`}
            className="font-medium text-accent hover:underline"
          >
            Open the overview: {goal.analysis.paper.title}
          </Link>{" "}
          <span className="text-soft">
            {outcome(goal.analysis, "The analyst is reading the paper.", "The analyst has finished.")}
          </span>
        </p>
      )}
      {goal.comparison && (
        <p>
          <Link
            to={`/comparisons/${goal.comparison.id}`}
            className="font-medium text-accent hover:underline"
          >
            Open the comparison: {goal.comparison.title}
          </Link>{" "}
          <span className="text-soft">
            {outcome(goal.comparison, "The papers are being compared.", "It is ready.")}
          </span>
        </p>
      )}
      {goal.related && (
        <p>
          <Link
            to={`/papers/${goal.related.paper.id}?tab=related`}
            className="font-medium text-accent hover:underline"
          >
            Open the related papers: {goal.related.paper.title}
          </Link>{" "}
          <span className="text-soft">
            {goal.related.status === "working"
              ? "arXiv is being searched."
              : goal.related.status === "failed"
                ? "The search did not work."
                : "The search is done."}
          </span>
        </p>
      )}
      {goal.note && <p className="max-w-prose text-soft">{goal.note}</p>}
      {!working && <Steps steps={goal.steps} />}
    </li>
  );
}

/** One box for any wish. The supervisor decides which agents work on it. */
export function Goals({ workspaceId }: { workspaceId: string }) {
  const queryClient = useQueryClient();
  const key = ["goals", workspaceId];
  const [text, setText] = useState("");
  const goals = useQuery({
    queryKey: key,
    queryFn: () => listGoals(workspaceId),
    refetchInterval: ({ state }) =>
      state.data?.some(
        (goal) =>
          isWorking(goal) ||
          [goal.review, goal.analysis, goal.comparison].some((item) => item && isWorking(item)) ||
          goal.related?.status === "working" ||
          ["finding", "drafting"].includes(goal.plan?.status ?? ""),
      )
        ? 1000
        : false,
  });
  const refresh = () => queryClient.invalidateQueries({ queryKey: key });
  const send = useMutation({
    mutationFn: (goal: string) => setGoal(workspaceId, goal),
    onSuccess: () => {
      setText("");
      return refresh();
    },
  });
  const remove = useMutation({ mutationFn: deleteAgentRun, onSuccess: refresh });
  const busy = send.isPending || !!goals.data?.some(isWorking);
  const error = send.error ?? remove.error ?? goals.error;

  const earlier = goals.data?.slice(1) ?? [];
  const show = (list: Goal[]) =>
    list.map((goal) => (
      <GoalItem key={goal.id} goal={goal} onDelete={() => remove.mutate(goal.id)} />
    ));

  function submit(event: FormEvent) {
    event.preventDefault();
    send.mutate(text.trim());
  }
  return (
    <section className="mt-8">
      <h2 className="text-lg font-semibold">What do you want to do?</h2>
      <p className="max-w-prose text-sm text-muted">
        For example “Which papers use dropout?”, “Compare BERT and LoRA” or “Reproduce the AG News
        accuracy of fastText”. The supervisor passes it to the right agents. Approving a plan or a
        run stays with you.
      </p>
      <form onSubmit={submit} className="mt-2.5 flex flex-wrap gap-2">
        <input
          aria-label="Your goal"
          maxLength={500}
          placeholder="Ask, compare or reproduce, in your own words"
          value={text}
          onChange={(event) => setText(event.target.value)}
          className={`min-w-0 flex-1 basis-64 py-2 ${input}`}
        />
        <button type="submit" disabled={busy || text.trim().length < 3} className={primary}>
          {busy ? "Working…" : "Start"}
        </button>
      </form>
      {error && (
        <p role="alert" className="mt-2 text-bad">
          {error.message}
        </p>
      )}
      {!!goals.data?.length && (
        <ul className={`mt-4 ${panel}`}>{show(goals.data.slice(0, 1))}</ul>
      )}
      {earlier.length > 0 && (
        <details className="mt-3">
          <summary className="w-fit text-sm text-muted hover:text-accent">
            Earlier goals ({earlier.length})
          </summary>
          <ul className={`mt-2 divide-y divide-line ${panel}`}>{show(earlier)}</ul>
        </details>
      )}
    </section>
  );
}
