import type { ReactNode } from "react";
import { Link } from "react-router";

import type { ProjectStatus, RunStatus, Verdict } from "./api";

export const primary =
  "rounded-lg bg-accent px-4 py-2 font-semibold text-on-accent transition-colors hover:bg-accent-strong disabled:opacity-50 disabled:hover:bg-accent";
export const smallButton =
  "rounded-md border border-line-strong bg-surface px-2.5 py-1 text-sm font-medium transition-colors hover:border-accent hover:text-accent disabled:pointer-events-none disabled:opacity-50";
export const input = "rounded-lg border border-line-strong bg-surface px-3 py-1.5";
export const panel = "rounded-xl border border-line bg-surface shadow-xs print:shadow-none";
export const quietDelete = "text-sm text-muted hover:text-bad hover:underline";

/** The rings of the paper and of your run. */
export const Logo = ({ className }: { className: string }) => (
  <svg viewBox="0 0 34 24" aria-hidden className={className}>
    <circle cx="12" cy="12" r="10" strokeWidth="3" className="fill-none stroke-mark-paper" />
    <circle cx="22" cy="12" r="10" strokeWidth="3" className="fill-none stroke-mark-run" />
  </svg>
);

export function Card({
  title,
  note,
  children,
}: {
  title: string;
  note?: ReactNode;
  children: ReactNode;
}) {
  return (
    <section className="mt-8">
      <h2 className="break-after-avoid text-lg font-semibold">{title}</h2>
      {note && <p className="max-w-prose text-sm text-muted">{note}</p>}
      <div className={`mt-2.5 ${panel}`}>{children}</div>
    </section>
  );
}

const STEPS = ["Paper", "Plan", "Code", "Run", "Report"] as const;
export type Step = (typeof STEPS)[number];

/** Where a page stands on the way from a paper to a report, with links to the steps that exist. */
export function Trail({ current, links }: { current: Step; links: Partial<Record<Step, string>> }) {
  return (
    <nav aria-label="Steps" className="print:hidden">
      <ol className="flex flex-wrap items-center gap-y-1 text-sm">
        {STEPS.map((step, index) => {
          const to = links[step];
          return (
            <li key={step} className="flex items-center">
              {index > 0 && <span aria-hidden className="mx-1 h-px w-2.5 bg-line-strong sm:mx-1.5 sm:w-7" />}
              {step === current ? (
                <span
                  aria-current="step"
                  className="rounded-full bg-accent px-3 py-0.5 font-semibold text-on-accent"
                >
                  {step}
                </span>
              ) : to ? (
                <Link
                  to={to}
                  className="rounded-full px-1.5 py-0.5 font-medium text-accent hover:underline"
                >
                  {step}
                </Link>
              ) : (
                <span className="px-1.5 py-0.5 text-muted">{step}</span>
              )}
            </li>
          );
        })}
      </ol>
    </nav>
  );
}

export function PageHead({
  title,
  note,
  children,
}: {
  title: ReactNode;
  note?: ReactNode;
  children?: ReactNode;
}) {
  return (
    <div className="mt-5 flex flex-wrap items-start justify-between gap-x-6 gap-y-3">
      <div className="min-w-0 flex-1 basis-72">
        <h1 className="break-words text-2xl font-semibold leading-tight tracking-tight sm:text-3xl">
          {title}
        </h1>
        {note && <div className="mt-1.5 break-words text-soft">{note}</div>}
      </div>
      {children && <div className="flex flex-wrap items-center gap-3 pt-1">{children}</div>}
    </div>
  );
}

const TONES = {
  busy: "bg-info-tint text-info",
  good: "bg-good-tint text-good",
  warn: "bg-warn-tint text-warn",
  bad: "bg-bad-tint text-bad",
  assume: "bg-assume-tint text-assume",
  paper: "bg-accent-tint text-accent",
  quiet: "bg-inset text-soft ring-1 ring-inset ring-line",
};
export type Tone = keyof typeof TONES;

export function Badge({ label, tone }: { label: string; tone: Tone }) {
  return (
    <span
      className={`inline-flex shrink-0 items-center gap-1.5 rounded-full px-2.5 py-0.5 text-sm font-medium ${TONES[tone]}`}
    >
      {tone === "busy" && (
        <span aria-hidden className="size-1.5 rounded-full bg-current motion-safe:animate-pulse" />
      )}
      {label}
    </span>
  );
}

const STATUS: Record<ProjectStatus | RunStatus, { label: string; tone: Tone }> = {
  writing: { label: "Writing", tone: "busy" },
  checking: { label: "Checking", tone: "busy" },
  review: { label: "Ready to review", tone: "warn" },
  queued: { label: "Waiting", tone: "busy" },
  running: { label: "Running", tone: "busy" },
  // Not "reproduced": that is decided separately.
  completed: { label: "Finished", tone: "good" },
  failed: { label: "Failed", tone: "bad" },
  timed_out: { label: "Out of time", tone: "bad" },
  out_of_memory: { label: "Out of memory", tone: "bad" },
  cancelled: { label: "Cancelled", tone: "quiet" },
};

const VERDICT: Record<Verdict, { label: string; tone: Tone }> = {
  reproduced: { label: "Reproduced under the stated conditions", tone: "good" },
  partially_reproduced: { label: "Partially reproduced", tone: "warn" },
  not_reproduced: { label: "Not reproduced", tone: "bad" },
  inconclusive: { label: "Inconclusive", tone: "quiet" },
};

export const StatusBadge = ({ status }: { status: ProjectStatus | RunStatus }) => (
  <Badge {...STATUS[status]} />
);
export const VerdictBadge = ({ verdict }: { verdict: Verdict }) => <Badge {...VERDICT[verdict]} />;

/** The verdict of a run that measured something, and otherwise how the run ended. */
export const RunBadge = ({ run }: { run: { status: RunStatus; verdict: Verdict | null } }) =>
  run.verdict && run.status === "completed" ? (
    <VerdictBadge verdict={run.verdict} />
  ) : (
    <StatusBadge status={run.status} />
  );

const RADIUS = 48;

/**
 * One ring for the paper and one for the run. They cover each other when the results are equal, are one
 * radius apart at the edge of the tolerance, and only touch at twice the tolerance.
 */
export function Rings({
  reported,
  measured,
  tolerance,
  className,
}: {
  reported: number;
  measured: number | null;
  tolerance: number;
  className?: string;
}) {
  const gap = measured === null ? 0 : measured - reported;
  const share = gap === 0 ? 0 : tolerance > 0 ? gap / tolerance : Math.sign(gap) * 2.25;
  const shift = Math.max(-2.25, Math.min(2.25, share)) * RADIUS;
  const ring = { cy: 56, r: RADIUS, strokeWidth: 3 };
  return (
    <svg
      viewBox="0 0 224 112"
      aria-hidden
      className={`[print-color-adjust:exact] ${className ?? ""}`}
    >
      <g transform={`translate(${112 - shift / 2} 0)`}>
        <circle {...ring} fillOpacity={0.16} className="fill-mark-paper stroke-mark-paper" />
        <circle cy={56} r={3.5} className="fill-mark-paper" />
        {measured !== null && (
          <g className="drift" style={{ transform: `translateX(${shift}px)` }}>
            <circle {...ring} className="fill-none stroke-mark-run" />
            <circle cy={56} r={3.5} className="fill-mark-run" />
          </g>
        )}
      </g>
    </svg>
  );
}

/** The two values under the rings, on the side where their ring is. */
export function RingValues({
  reported,
  measured,
  runLabel,
}: {
  reported: string;
  measured: string;
  runLabel: string;
}) {
  const runFirst = Number.parseFloat(measured) < Number.parseFloat(reported);
  const values = [
    { label: "The paper", value: reported, style: "text-accent" },
    { label: runLabel, value: measured, style: "text-run" },
  ];
  return (
    <dl className="mt-3 grid grid-cols-2 gap-4">
      {(runFirst ? values.reverse() : values).map(({ label, value, style }, index) => (
        <div key={label} className={index === 0 ? "text-right" : ""}>
          <dt className="text-sm text-muted">{label}</dt>
          <dd className={`text-lg font-semibold tracking-tight sm:whitespace-nowrap ${style}`}>
            {value}
          </dd>
        </div>
      ))}
    </dl>
  );
}

/** The unit of a difference: 92 and 93 percent are 1 percentage point apart. */
export const points = (unit: string) =>
  ["percent", "%"].includes(unit.trim().toLowerCase()) ? "percentage points" : unit;
/** A difference needs fewer digits than the values it comes from. */
export const roundGap = (value: number) => Number(Math.abs(value).toPrecision(3));
export const round = (value: number) => Number(value.toPrecision(5));

export const when = (time: string) =>
  new Date(time).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });

export function duration(seconds: number) {
  if (seconds < 90) return `${Math.max(Math.round(seconds), 0)} seconds`;
  if (seconds < 90 * 60) return `${Math.round(seconds / 60)} minutes`;
  return `${(seconds / 3600).toFixed(1)} hours`;
}

export function fileSize(bytes: number) {
  if (bytes < 1000) return `${bytes} bytes`;
  return bytes < 1e6 ? `${Math.round(bytes / 1000)} KB` : `${(bytes / 1e6).toFixed(1)} MB`;
}
