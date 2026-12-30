import { useMutation, useQuery } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";
import { Link, useNavigate } from "react-router";

import { createPlan, getChatSettings, isPlanning, listPlans, type PlanStatus } from "./api";
import { Badge, input, primary, type Tone } from "./ui";

const PLAN_STATUS: Record<PlanStatus, { label: string; tone: Tone }> = {
  finding: { label: "Finding result", tone: "busy" },
  choosing: { label: "Choose a result", tone: "warn" },
  drafting: { label: "Drafting", tone: "busy" },
  review: { label: "Needs review", tone: "warn" },
  approved: { label: "Approved", tone: "good" },
  rejected: { label: "Rejected", tone: "quiet" },
  failed: { label: "Failed", tone: "bad" },
};

export const PlanBadge = ({ status }: { status: PlanStatus }) => <Badge {...PLAN_STATUS[status]} />;

/** Starts a plan to reproduce one result of the paper, and lists earlier plans. */
export function Reproduce({ paperId }: { paperId: string }) {
  const navigate = useNavigate();
  const [goal, setGoal] = useState("");
  const settings = useQuery({ queryKey: ["chat-settings"], queryFn: getChatSettings });
  const plans = useQuery({
    queryKey: ["plans", paperId],
    queryFn: () => listPlans(paperId),
    refetchInterval: (query) => (query.state.data?.some(isPlanning) ? 2000 : false),
  });
  const create = useMutation({
    mutationFn: () => createPlan(paperId, goal),
    onSuccess: (plan) => navigate(`/plans/${plan.id}`),
  });

  function submit(event: FormEvent) {
    event.preventDefault();
    create.mutate();
  }

  return (
    <div className="space-y-5 p-4 text-sm">
      <form onSubmit={submit}>
        <label htmlFor="goal" className="font-semibold">
          Which result do you want to reproduce?
        </label>
        <textarea
          id="goal"
          rows={3}
          maxLength={500}
          value={goal}
          onChange={(event) => setGoal(event.target.value)}
          placeholder="Name the method, dataset and metric, such as: test accuracy of the bigram model on AG News"
          className={`mt-2 w-full ${input}`}
        />
        <button
          type="submit"
          disabled={goal.trim().length < 3 || create.isPending || settings.data?.ready === false}
          className={`mt-1 ${primary}`}
        >
          Find this result
        </button>
        {create.isError && (
          <p role="alert" className="mt-2 text-bad">
            {create.error.message}
          </p>
        )}
        {settings.data && (
          <p className="mt-2 text-muted">
            {settings.data.ready
              ? `Passages from this paper are sent to ${settings.data.provider}. Nothing runs until you approve a plan.`
              : "Add REPROVA_GROQ_API_KEY to .env and restart to plan an experiment."}
          </p>
        )}
      </form>

      {plans.isError && (
        <p role="alert" className="text-bad">
          Could not load plans. {plans.error.message}
        </p>
      )}
      {!!plans.data?.length && (
        <section>
          <h2 className="font-semibold">Plans</h2>
          <ul className="mt-2 divide-y divide-line rounded-md border border-line">
            {plans.data.map((plan) => (
              <li key={plan.id} className="flex items-start justify-between gap-3 px-3 py-2">
                <Link
                  to={`/plans/${plan.id}`}
                  className="min-w-0 break-words text-accent hover:underline"
                >
                  {plan.goal}
                </Link>
                <PlanBadge status={plan.status} />
              </li>
            ))}
          </ul>
        </section>
      )}
    </div>
  );
}
