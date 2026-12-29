import { useMutation, useQuery } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";
import { Link, useNavigate } from "react-router";

import { createPlan, getChatSettings, isPlanning, listPlans, type PlanStatus } from "./api";

export const PLAN_STATUS: Record<PlanStatus, { label: string; style: string }> = {
  finding: { label: "Finding result", style: "bg-sky-100 text-sky-900" },
  choosing: { label: "Choose a result", style: "bg-amber-100 text-amber-900" },
  drafting: { label: "Drafting", style: "bg-sky-100 text-sky-900" },
  review: { label: "Needs review", style: "bg-amber-100 text-amber-900" },
  approved: { label: "Approved", style: "bg-emerald-100 text-emerald-900" },
  rejected: { label: "Rejected", style: "bg-slate-200 text-slate-800" },
  failed: { label: "Failed", style: "bg-red-100 text-red-900" },
};

export function PlanBadge({ status }: { status: PlanStatus }) {
  const { label, style } = PLAN_STATUS[status];
  return (
    <span className={`shrink-0 rounded-full px-2.5 py-0.5 text-sm font-medium ${style}`}>
      {label}
    </span>
  );
}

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
          className="mt-2 w-full rounded-md border border-slate-400 bg-white px-3 py-2"
        />
        <button
          type="submit"
          disabled={goal.trim().length < 3 || create.isPending || settings.data?.ready === false}
          className="mt-1 rounded-md bg-indigo-700 px-4 py-2 font-medium text-white hover:bg-indigo-800 disabled:opacity-50"
        >
          Find this result
        </button>
        {create.isError && (
          <p role="alert" className="mt-2 text-red-700">
            {create.error.message}
          </p>
        )}
        {settings.data && (
          <p className="mt-2 text-slate-600">
            {settings.data.ready
              ? `Passages from this paper are sent to ${settings.data.provider}. Nothing runs until you approve a plan.`
              : "Add REPROVA_GROQ_API_KEY to .env and restart to plan an experiment."}
          </p>
        )}
      </form>

      {plans.isError && (
        <p role="alert" className="text-red-700">
          Could not load plans. {plans.error.message}
        </p>
      )}
      {!!plans.data?.length && (
        <section>
          <h2 className="font-semibold">Plans</h2>
          <ul className="mt-2 divide-y divide-slate-200 rounded-md border border-slate-200">
            {plans.data.map((plan) => (
              <li key={plan.id} className="flex items-start justify-between gap-3 px-3 py-2">
                <Link
                  to={`/plans/${plan.id}`}
                  className="min-w-0 break-words text-indigo-700 hover:underline"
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
