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
import { Quotes, show, smallButton } from "./PlanField";
import { Card, duration, points, round, roundGap, RunBadge, VerdictBadge, when } from "./ui";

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
    <dl className="divide-y divide-slate-200">
      {rows.map(([name, value]) => (
        <div key={name} className="break-inside-avoid gap-3 px-4 py-2 sm:flex">
          <dt className="shrink-0 text-slate-600 sm:w-48">{name}</dt>
          <dd className="min-w-0 break-words">{value}</dd>
        </div>
      ))}
    </dl>
  );
}

function Settings({ settings, report }: { settings: ReportSetting[]; report: Report }) {
  return (
    <ul className="divide-y divide-slate-200">
      {settings.map((item) => (
        <li key={item.path} className="break-inside-avoid gap-3 px-4 py-2 sm:flex">
          <span className="block shrink-0 text-slate-600 first-letter:uppercase sm:w-48">
            {item.label}
          </span>
          <div className="min-w-0 break-words">
            {show(item.value)}
            {report.unread_settings.some((name) => item.path.endsWith(`.${name}`)) && (
              <strong className="ml-2 text-sm">The code never reads this.</strong>
            )}
            {item.evidence.length > 0 && <Quotes paperId={report.paper_id} quotes={item.evidence} />}
            {item.provenance !== "reported" && (
              <p className="text-sm text-slate-600">{item.rationale}</p>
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
          <p className="text-sm text-slate-600">
            Guesses by {explanation.model}, not findings. Each one builds on facts recorded in this
            report.
            {explanation.removed > 0 && ` Left out because they did not: ${explanation.removed}.`}
          </p>
          <ol className="mt-2 divide-y divide-slate-200 rounded-md border border-slate-200 bg-white">
            {explanation.reasons.map((reason) => (
              <li key={reason.text} className="space-y-1 break-words p-4">
                <p>{reason.text}</p>
                <p className="text-sm text-slate-700">To check: {reason.check}</p>
                <ul className="text-sm text-slate-600">
                  {reason.facts.map((fact) => (
                    <li key={fact} className="border-l-2 border-slate-300 pl-3">
                      {fact}
                    </li>
                  ))}
                </ul>
              </li>
            ))}
          </ol>
        </>
      ) : (
        <p className="text-sm text-slate-600">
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
        <p role="alert" className="mt-2 text-red-700">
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
      <p role="alert" className="p-6 text-red-700">
        {query.error.message}
      </p>
    );
  if (!query.data) return <p className="p-6 text-slate-600">Loading…</p>;

  const { report, other_runs: others } = query.data;
  const { unit, difference } = report;
  const measured = report.measured_value;
  const assumed = report.settings.filter((item) => item.provenance !== "reported");
  const reported = report.settings.filter((item) => item.provenance === "reported");
  const comparison: [string, ReactNode][] = [
    ["Reported in the paper", `${round(report.reported_value)} ${unit}`],
    ["Measured by this run", measured === null ? "Nothing" : `${round(measured)} ${unit}`],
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
    <main className="mx-auto w-full max-w-4xl px-6 py-8 print:p-0">
      <Link to={`/runs/${runId}`} className="text-sm text-indigo-700 hover:underline print:hidden">
        ← Run
      </Link>
      <div className="mt-1 flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0 flex-1 basis-72 break-words">
          <h1 className="text-xl font-semibold">Reproducibility report: {report.name}</h1>
          <Link to={`/papers/${report.paper_id}`} className="text-indigo-700 hover:underline">
            {report.paper_title ?? "Untitled paper"}
          </Link>
        </div>
        <div className="flex gap-2 print:hidden">
          <a href={reportFileUrl(runId)} download className={smallButton}>
            Download Markdown
          </a>
          <button type="button" onClick={() => window.print()} className={smallButton}>
            Print or save as PDF
          </button>
        </div>
      </div>

      <section className="mt-6 rounded-md border border-slate-200 bg-white p-4">
        <VerdictBadge verdict={report.verdict} />
        {report.reasons.map((reason) => (
          <p key={reason} className="mt-2 break-words">
            {reason}
          </p>
        ))}
        <p className="mt-2 text-sm text-slate-600">Fixed rules decide this. No AI takes part.</p>
      </section>

      <Card title="Comparison">
        <Rows rows={comparison} />
        {(measured !== null || others.some((run) => run.measured_value !== null)) && (
          <div className="border-t border-slate-200">
            <Comparison report={report} others={others} />
          </div>
        )}
        {report.evidence.length > 0 && (
          <div className="border-t border-slate-200 p-4">
            <p className="text-sm text-slate-600">Where the paper says it</p>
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
          <ul className="divide-y divide-slate-200">
            {others.map((run) => (
              <li key={run.id} className="flex flex-wrap items-center gap-3 px-4 py-2">
                <Link to={`/runs/${run.id}`} className="text-indigo-700 hover:underline">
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
