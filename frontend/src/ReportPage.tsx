import { useQuery } from "@tanstack/react-query";
import type { ReactNode } from "react";
import { Link, useParams } from "react-router";

import {
  getReport,
  isWorking,
  reportFileUrl,
  type Condition,
  type Report,
  type ReportSetting,
} from "./api";
import { Comparison } from "./Comparison";
import { Critic } from "./Critic";
import { Quotes, show } from "./PlanField";
import {
  Badge,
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
  type Tone,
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

const FITS: Record<Condition["fit"], { label: string; tone: Tone }> = {
  same: { label: "Same", tone: "good" },
  unconfirmed: { label: "Not confirmed", tone: "quiet" },
  changed: { label: "Changed", tone: "warn" },
  differs: { label: "Different", tone: "bad" },
};

/** Whether the run measured the same thing as the paper, in the same way. */
function Fairness({ conditions }: { conditions: Condition[] }) {
  return (
    <Card
      title="Is the comparison fair?"
      note="Fixed rules check this. A difference makes the result inconclusive, and a change to the plan rules out a full reproduction."
    >
      <ul className="divide-y divide-line">
        {conditions.map((item) => (
          <li key={item.name} className="break-inside-avoid gap-4 px-4 py-3 sm:flex">
            <div className="flex shrink-0 items-start justify-between gap-2 sm:w-64">
              <span className="text-muted">{item.name}</span>
              <Badge {...FITS[item.fit]} />
            </div>
            <div className="mt-1 min-w-0 flex-1 break-words sm:mt-0">
              {item.paper !== null && item.paper !== item.run && <p>Paper: {item.paper}</p>}
              <p>
                {item.paper !== null && item.paper === item.run ? "Both" : "Run"}: {item.run}
              </p>
              <p className="text-sm text-muted">{item.note}</p>
            </div>
          </li>
        ))}
      </ul>
    </Card>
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
  const query = useQuery({
    queryKey: ["report", runId],
    queryFn: () => getReport(runId),
    refetchInterval: ({ state }) =>
      state.data?.review && isWorking(state.data.review) ? 1000 : false,
  });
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

      {!!report.conditions?.length && <Fairness conditions={report.conditions} />}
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
      {measured !== null && <Critic found={query.data} />}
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
