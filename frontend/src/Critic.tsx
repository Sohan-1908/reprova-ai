import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Link, useNavigate } from "react-router";

import {
  approveChange,
  isWorking,
  reviewRun,
  type ProposedChange,
  type Report,
  type RunReport,
} from "./api";
import { Quotes } from "./PlanField";
import { Steps } from "./Steps";
import { panel, primary, smallButton } from "./ui";

function Change({
  change,
  report,
  improvedBy,
  busy,
  onApprove,
}: {
  change: ProposedChange;
  report: Report;
  improvedBy: string | null;
  busy: boolean;
  onApprove: () => void;
}) {
  const label = report.settings.find((item) => item.path === change.setting)?.label;
  return (
    <div className={`mt-4 break-inside-avoid space-y-3 p-5 ${panel}`}>
      <div>
        <p className="text-sm text-muted">A change to try next</p>
        <h3 className="break-words font-semibold">{change.title}</h3>
      </div>
      {change.kind === "setting" && (
        <p>
          Setting in the plan: {label ?? change.setting}, from <strong>{change.old_value}</strong>{" "}
          to <strong>{change.value}</strong>.
        </p>
      )}
      <p className="max-w-prose break-words">{change.instruction}</p>
      <p className="max-w-prose break-words text-sm text-soft">Why: {change.because}</p>
      {change.evidence.length > 0 && (
        <div>
          <p className="text-sm text-muted">Where the paper says it</p>
          <Quotes
            paperId={report.paper_id}
            quotes={change.evidence.map((item, index) => ({ ...item, id: String(index) }))}
          />
        </div>
      )}
      {change.facts.length > 0 && (
        <ul className="text-sm text-muted">
          {change.facts.map((fact) => (
            <li key={fact} className="break-words border-l-2 border-line pl-3">
              {fact}
            </li>
          ))}
        </ul>
      )}
      {change.code.map((quote) => (
        <figure key={quote.file + quote.text}>
          <figcaption className="text-sm text-muted">Now in {quote.file}</figcaption>
          <pre
            tabIndex={0}
            className="mt-1 overflow-auto rounded bg-code p-3 text-xs text-code-ink"
          >
            {quote.text}
          </pre>
        </figure>
      ))}
      <div className="print:hidden">
        {improvedBy ? (
          <p>
            You approved this change.{" "}
            <Link to={`/projects/${improvedBy}`} className="font-medium text-accent hover:underline">
              Open the changed code
            </Link>
          </p>
        ) : (
          <>
            <button type="button" disabled={busy} onClick={onApprove} className={primary}>
              Approve this change
            </button>
            <p className="mt-2 max-w-prose text-sm text-muted">
              {change.kind === "code"
                ? "The coding agent makes it in a copy of the code"
                : "This changes and approves the plan, and starts from a copy of the code"}{" "}
              and tests it in the sandbox. Then you decide about the run.
            </p>
          </>
        )}
      </div>
    </div>
  );
}

/** The critic looks for reasons in the code, the log and the paper. It cannot change the verdict. */
export function Critic({ found }: { found: RunReport }) {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const ask = useMutation({
    mutationFn: () => reviewRun(found.run_id),
    onSuccess: (updated) => queryClient.setQueryData(["report", found.run_id], updated),
  });
  const approve = useMutation({
    mutationFn: (hash: string) => approveChange(found.run_id, hash),
    onSuccess: (project) => navigate(`/projects/${project.id}`),
    onError: () => queryClient.invalidateQueries({ queryKey: ["report", found.run_id] }),
  });
  const { explanation, review } = found;
  const working = !!review && isWorking(review);
  const error =
    ask.error?.message ??
    approve.error?.message ??
    (review?.status === "failed" ? (review.error ?? "The critic failed.") : null);
  return (
    <section className={`mt-8 ${explanation ? "" : "print:hidden"}`}>
      <h2 className="text-lg font-semibold">What may explain the difference</h2>
      <p className="max-w-prose text-sm text-muted">
        {explanation
          ? `Guesses by the critic (${explanation.model}), not findings. Each one builds on facts recorded in this report.`
          : "The critic is an AI agent. It reads the code, the log and the paper, and may propose one change for the next run. The verdict stays as it is."}
        {!!explanation?.removed && ` Left out because they did not: ${explanation.removed}.`}
      </p>
      {explanation && (
        <>
          <ol className={`mt-2.5 divide-y divide-line ${panel}`}>
            {explanation.reasons.map((reason) => (
              <li key={reason.text} className="space-y-1 break-words p-4">
                <p>{reason.text}</p>
                <p className="text-sm text-soft">To check: {reason.check}</p>
                <ul className="text-sm text-muted">
                  {reason.facts.map((fact) => (
                    <li key={fact} className="border-l-2 border-line pl-3">
                      {fact}
                    </li>
                  ))}
                </ul>
              </li>
            ))}
          </ol>
          {explanation.change ? (
            <Change
              change={explanation.change}
              report={found.report}
              improvedBy={found.improved_by}
              busy={approve.isPending || working}
              onApprove={() => approve.mutate(explanation.change!.content_hash)}
            />
          ) : (
            <p className="mt-3 text-sm text-soft">
              {explanation.refused
                ? `It proposed a change that was not accepted: ${explanation.refused}.`
                : "It found nothing that should be changed."}
            </p>
          )}
          <div className="mt-3">
            <Steps steps={explanation.steps} />
          </div>
        </>
      )}
      {working && (
        <div className={`mt-4 p-5 print:hidden ${panel}`}>
          <Steps steps={review.steps} live />
        </div>
      )}
      <button
        type="button"
        disabled={ask.isPending || working}
        onClick={() => ask.mutate()}
        className={`${smallButton} mt-3 print:hidden`}
      >
        {working ? "The critic is working…" : explanation ? "Ask the critic again" : "Ask the critic"}
      </button>
      {error && !working && (
        <p role="alert" className="mt-2 text-bad">
          {error}
        </p>
      )}
    </section>
  );
}
