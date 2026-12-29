import type { ReactNode } from "react";

import type { ProjectStatus, RunStatus } from "./api";

export const primary =
  "rounded-md bg-indigo-700 px-4 py-2 font-medium text-white hover:bg-indigo-800 disabled:opacity-50";
export const input = "rounded-md border border-slate-400 bg-white px-3 py-1.5";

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
    <section className="mt-6">
      <h2 className="font-semibold">{title}</h2>
      {note && <p className="text-sm text-slate-600">{note}</p>}
      <div className="mt-2 rounded-md border border-slate-200 bg-white">{children}</div>
    </section>
  );
}

const WORKING = "bg-sky-100 text-sky-900";
const FAILED = "bg-red-100 text-red-900";
const STATUS: Record<ProjectStatus | RunStatus, { label: string; style: string }> = {
  writing: { label: "Writing", style: WORKING },
  checking: { label: "Checking", style: WORKING },
  review: { label: "Ready to review", style: "bg-amber-100 text-amber-900" },
  queued: { label: "Waiting", style: WORKING },
  running: { label: "Running", style: WORKING },
  // Not "reproduced": that is decided separately.
  completed: { label: "Finished", style: "bg-emerald-100 text-emerald-900" },
  failed: { label: "Failed", style: FAILED },
  timed_out: { label: "Out of time", style: FAILED },
  out_of_memory: { label: "Out of memory", style: FAILED },
  cancelled: { label: "Cancelled", style: "bg-slate-200 text-slate-800" },
};

export function StatusBadge({ status }: { status: ProjectStatus | RunStatus }) {
  const { label, style } = STATUS[status];
  return (
    <span className={`shrink-0 rounded-full px-2.5 py-0.5 text-sm font-medium ${style}`}>
      {label}
    </span>
  );
}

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
