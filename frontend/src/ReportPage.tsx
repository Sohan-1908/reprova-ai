import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import type { ReactNode } from "react";
import { Link, useParams } from "react-router";

import {
  explainReport,
  getReport,
  reportFileUrl,
  type Report,
  type ReportSetting,
  type RunReport,
} from "./api";
import { Comparison } from "./Comparison";
import { Quotes, show } from "./PlanField";
import {
  Card,
  duration,
  PageHead,
  panel,
  points,
  Rings,
  RingValues,
  round,
  roundGap,
  RunBadge,
  smallButton,
  Trail,
  VerdictBadge,
  when,
} from "./ui";

function List({ items }: { items: string[] }) {
  return (
    <ul className="list-disc space-y-1 py-3 pl-9 pr-4">
      {items.map((item) => (
        <li key={item} className="break-words">
          {item}
        </li>
      ))}
    </ul>
  );
}

function Rows({ rows }: { rows: [string, ReactNode][] }) {
  return (
    <dl className="divide-y divide-line">
      {rows.map(([name, value]) => (
        <div key={name} className="break-inside-avoid gap-3 px-4 py-2 sm:flex">
          <dt className="shrink-0 text-muted sm:w-48">{name}</dt>
          <dd className="min-w-0 break-words">{value}</dd>
        </div>
      ))}
    </dl>
  );
}

function Settings({ settings, report }: { settings: ReportSetting[]; report: Report }) {
  return (
    <ul className="divide-y divide-line">
      {settings.map((item) => (
        <li key={item.path} className="break-inside-avoid gap-3 px-4 py-2 sm:flex">
          <span className="block shrink-0 text-muted first-letter:uppercase sm:w-48">
            {item.label}
          </span>
          <div className="min-w-0 break-words">
            {show(item.value)}
            {report.unread_settings.some((name) => item.path.endsWith(`.${name}`)) && (
              <strong className="ml-2 text-sm">The code never reads this.</strong>
            )}
            {item.evidence.length > 0 && <Quotes paperId={report.paper_id} quotes={item.evidence} />}
            {item.provenance !== "reported" && (
              <p className="text-sm text-muted">{item.rationale}</p>
            )}
          </div>
        </li>
      ))}
    </ul>
  );
}

function Explanation({ found }: { found: RunReport }) {
  const queryClient = useQueryClient();
  const ask = useMutation({
    mutationFn: () => explainReport(found.run_id),
    onSuccess: (updated) => queryClient.setQueryData(["report", found.run_id], updated),
  });
  const { explanation } = found;
  return (
    <section className={`mt-6 ${explanation ? "" : "print:hidden"}`}>
      <h2 className="font-semibold">Possible reasons for the difference</h2>
      {explanation ? (
        <>
          <p className="text-sm text-muted">
            Guesses by {explanation.model}, not findings. Each one builds on facts recorded in this
            report.
            {explanation.removed > 0 && ` Left out because they did not: ${explanation.removed}.`}
          </p>
          <ol className="mt-2 divide-y divide-line rounded-xl border border-line bg-surface">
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
        </>
      ) : (
        <p className="text-sm text-muted">
          An AI can suggest what may explain the difference, using one request. The verdict stays as
          it is.
        </p>
      )}
      <button
        type="button"
        disabled={ask.isPending}
        onClick={() => ask.mutate()}
        className={`${smallButton} mt-2 print:hidden`}
      >
        {ask.isPending ? "Asking…" : explanation ? "Ask again" : "Suggest possible reasons"}
      </button>
      {ask.isError && (
        <p role="alert" className="mt-2 text-bad">
          {ask.error.message}
        </p>
      )}
    </section>
  );
}

const named = (value: unknown) =>
  value !== null && typeof value === "object"
    ? Object.entries(value).map(([name, version]) => `${name} ${version}`).join(", ")
    : String(value);

function record(runId: string, report: Report): [string, ReactNode][] {
  const mono = (text: string) => <span className="break-all font-mono text-xs">{text}</span>;
  const seconds =
    report.started_at && report.finished_at
      ? (Date.parse(report.finished_at) - Date.parse(report.started_at)) / 1000
      : null;
  return [
    ["Run", mono(runId)],
    ["Finished", report.finished_at ? when(report.finished_at) : "No"],
    ...(seconds === null ? [] : [["Duration", duration(seconds)] as [string, ReactNode]]),
    [
      "Code",
      `Written by ${report.model ?? "an AI"}` +
        (report.edited_files.length ? `, then changed by you: ${report.edited_files.join(", ")}` : ""),
    ],
    ["Code hash", mono(report.code_hash)],
    ...(report.data?.files ?? []).map(
      (file) => [`Data: ${file.name}`, mono(file.sha256)] as [string, ReactNode],
    ),
    [
      "Limits",
      `${report.limits.cpus} CPUs, ${report.limits.memory_mb} MB, ${duration(report.limits.timeout_seconds)}`,
    ],
    ...Object.entries(report.environment ?? {}).map(
      ([name, value]) =>
        [name.replaceAll("_", " "), mono(named(value))] as [string, ReactNode],
    ),
  ];
}

export function ReportPage() {
  const { runId = "" } = useParams();
  const query = useQuery({ queryKey: ["report", runId], queryFn: () => getReport(runId) });
  if (query.isError)
    return (
      <p role="alert" className="p-6 text-bad">
        {query.error.message}
      </p>
    );
  if (!query.data) return <p className="p-6 text-muted">Loading…</p>;

  const { report, other_runs: others } = query.data;
  const { unit, difference } = report;
  const measured = report.measured_value;
  const assumed = report.settings.filter((item) => item.provenance !== "reported");
  const reported = report.settings.filter((item) => item.provenance === "reported");
  const comparison: [string, ReactNode][] = [
    ["Metric", report.metric],
  ];
  if (difference !== null) {
    const sign = difference < 0 ? "−" : "+";
    const relative = report.relative_difference;
    comparison.push([
      "Difference",
      `${sign}${roundGap(difference)} ${points(unit)}` +
        (relative === null ? "" : `, ${sign}${Math.abs(relative).toFixed(2)}% of the paper's value`),
    ]);
  }
  comparison.push(["Tolerance", `${round(report.tolerance)} ${points(unit)}, fixed before the result`]);

  return (
    <main className="mx-auto w-full max-w-5xl flex-1 px-4 pb-20 pt-6 sm:px-6 print:p-0">
      <Trail
        current="Report"
        links={{
          Paper: `/papers/${report.paper_id}`,
          Plan: `/plans/${query.data.plan_id}`,
          Code: `/projects/${query.data.project_id}`,
          Run: `/runs/${runId}`,
        }}
      />
      <PageHead
        title={report.name}
        note={
          <>
            Reproducibility report for{" "}
            <Link to={`/papers/${report.paper_id}`} className="font-paper text-lg text-accent hover:underline">
              {report.paper_title ?? "Untitled paper"}
            </Link>
          </>
        }
      >
        <div className="flex flex-wrap gap-2 print:hidden">
          <a href={reportFileUrl(runId)} download className={smallButton}>
            Download Markdown
          </a>
          <button type="button" onClick={() => window.print()} className={smallButton}>
            Print or save as PDF
          </button>
        </div>
      </PageHead>

      <section className={`mt-8 grid gap-8 p-5 sm:p-7 md:grid-cols-[1fr_auto] md:items-center ${panel}`}>
        <div className="min-w-0">
          <VerdictBadge verdict={report.verdict} />
          {report.reasons.map((reason) => (
            <p key={reason} className="mt-3 max-w-prose break-words">
              {reason}
            </p>
          ))}
          <p className="mt-3 text-sm text-muted">Fixed rules decide this. No AI takes part.</p>
        </div>
        <div className="mx-auto w-full max-w-80 md:w-80">
          <Rings
            reported={report.reported_value}
            measured={measured}
            tolerance={report.tolerance}
            className="w-full"
          />
          <RingValues
            reported={`${round(report.reported_value)} ${unit}`}
            measured={measured === null ? "Nothing" : `${round(measured)} ${unit}`}
            runLabel="This run"
          />
          {measured !== null && (
            <p className="mt-3 text-center text-xs text-muted">
              Rings one radius apart are at the edge of the tolerance.
            </p>
          )}
        </div>
      </section>

      <Card title="Comparison">
        <Rows rows={comparison} />
        {(measured !== null || others.some((run) => run.measured_value !== null)) && (
          <div className="border-t border-line">
            <Comparison report={report} others={others} />
          </div>
        )}
        {report.evidence.length > 0 && (
          <div className="border-t border-line p-4">
            <p className="text-sm text-muted">Where the paper says it</p>
            <Quotes paperId={report.paper_id} quotes={report.evidence} />
          </div>
        )}
      </Card>

      {assumed.length > 0 && (
        <Card title="Assumed, because it was not found in the paper" note="A different choice could change the result.">
          <Settings settings={assumed} report={report} />
        </Card>
      )}
      {reported.length > 0 && (
        <Card title="Taken from the paper">
          <Settings settings={reported} report={report} />
        </Card>
      )}
      {report.choices.length > 0 && (
        <Card title="Choices the AI listed while writing the code">
          <List items={report.choices} />
        </Card>
      )}
      <Card title="Limitations">
        <List items={report.limitations} />
      </Card>
      {measured !== null && <Explanation found={query.data} />}
      {others.length > 0 && (
        <Card title="Other runs for the same result">
          <ul className="divide-y divide-line">
            {others.map((run) => (
              <li key={run.id} className="flex flex-wrap items-center gap-3 px-4 py-2">
                <Link to={`/runs/${run.id}`} className="text-accent hover:underline">
                  {when(run.created_at)}
                </Link>
                {run.measured_value !== null && (
                  <span>
                    {round(run.measured_value)} {unit}
                  </span>
                )}
                <span className="ml-auto">
                  <RunBadge run={run} />
                </span>
              </li>
            ))}
          </ul>
        </Card>
      )}
      <Card title="Record">
        <Rows rows={record(runId, report)} />
      </Card>
    </main>
  );
}
