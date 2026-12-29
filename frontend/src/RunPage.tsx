import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import { Link, useNavigate, useParams } from "react-router";

import { cancelRun, deleteRun, getRun, getRunLog, isActive, runFileUrl, type Run } from "./api";
import { smallButton } from "./PlanField";
import { Card, duration, fileSize, primary, round, StatusBadge, VerdictBadge, when } from "./ui";

const SHOWN = 200_000; // characters of the log; the rest stays on disk

/** Follows the log while the run is active, then reads what is left. */
function useLog(run: Run | undefined) {
  const [text, setText] = useState("");
  const id = run?.id;
  const active = run ? isActive(run) : false;
  const offset = useRef(0);
  useEffect(() => {
    if (!id) return;
    let stopped = false;
    let timer: ReturnType<typeof setTimeout>;
    async function read() {
      const part = await getRunLog(id!, offset.current).catch(() => null);
      if (stopped) return;
      if (part?.text) {
        offset.current = part.offset;
        setText((old) => (old + part.text).slice(-SHOWN));
      }
      if (part?.text || active) timer = setTimeout(read, part?.text ? 200 : 1000);
    }
    void read();
    return () => {
      stopped = true;
      clearTimeout(timer);
    };
  }, [id, active]);
  return text;
}

function Log({ text, active }: { text: string; active: boolean }) {
  const box = useRef<HTMLPreElement>(null);
  const atEnd = useRef(true);
  useEffect(() => {
    if (box.current && atEnd.current) box.current.scrollTop = box.current.scrollHeight;
  }, [text]);
  return (
    <Card title="Log">
      <pre
        ref={box}
        tabIndex={0}
        aria-label="Log"
        onScroll={({ currentTarget: el }) => {
          atEnd.current = el.scrollHeight - el.scrollTop - el.clientHeight < 40;
        }}
        className="max-h-96 min-h-24 overflow-auto rounded-md bg-slate-900 p-4 text-xs text-slate-100"
      >
        {text || (active ? "Waiting for output…" : "The run printed nothing.")}
      </pre>
    </Card>
  );
}

function Clock({ run }: { run: Run }) {
  const [now, setNow] = useState(Date.now);
  const active = isActive(run);
  useEffect(() => {
    if (!active) return;
    const timer = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(timer);
  }, [active]);
  if (!run.started_at) return <>Not started</>;
  const end = run.finished_at ? Date.parse(run.finished_at) : now;
  return <>{duration((end - Date.parse(run.started_at)) / 1000)}</>;
}

const text = (value: unknown) =>
  value !== null && typeof value === "object" ? JSON.stringify(value) : String(value);

export function RunPage() {
  const { runId = "" } = useParams();
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const key = ["run", runId];
  const query = useQuery({
    queryKey: key,
    queryFn: () => getRun(runId),
    refetchInterval: ({ state }) => (state.data && isActive(state.data) ? 1500 : false),
  });
  const run = query.data;
  const log = useLog(run);
  const cancel = useMutation({
    mutationFn: () => cancelRun(runId),
    onSuccess: (updated) => queryClient.setQueryData(key, updated),
  });
  const remove = useMutation({
    mutationFn: () => deleteRun(runId),
    onSuccess: () => navigate(run?.project_id ? `/projects/${run.project_id}` : "/"),
  });
  const error = cancel.error ?? remove.error;

  if (query.isError && !run)
    return (
      <p role="alert" className="p-6 text-red-700">
        {query.error.message}
      </p>
    );
  if (!run) return <p className="p-6 text-slate-600">Loading…</p>;

  const active = isActive(run);
  const record: [string, string][] = [
    ["Code", run.code_hash],
    ...(run.data
      ? ([
          ["Data", `${run.data.name}, ${run.data.content_hash}`],
          ...run.data.files.map((file) => [file.name, file.sha256]),
        ] as [string, string][])
      : []),
    ["Exit code", String(run.exit_code ?? "none")],
    [
      "Limits",
      `${run.limits.cpus} CPUs, ${run.limits.memory_mb} MB, ${duration(run.limits.timeout_seconds)}`,
    ],
    ...Object.entries(run.environment ?? {}).map(([name, value]) => [name, text(value)] as [string, string]),
    ["Settings", text(run.config)],
  ];

  return (
    <main className="mx-auto w-full max-w-4xl px-6 py-8">
      {run.project_id && (
        <Link to={`/projects/${run.project_id}`} className="text-sm text-indigo-700 hover:underline">
          ← Code
        </Link>
      )}
      <div className="mt-1 flex flex-wrap items-start justify-between gap-3">
        <h1 className="min-w-0 flex-1 basis-72 break-words text-xl font-semibold">
          Run: {run.name}
        </h1>
        <div className="flex items-center gap-3">
          <StatusBadge status={run.status} />
          {active ? (
            <button
              type="button"
              disabled={cancel.isPending || run.cancel_requested}
              onClick={() => cancel.mutate()}
              className={smallButton}
            >
              {run.cancel_requested ? "Stopping…" : "Stop the run"}
            </button>
          ) : (
            <button
              type="button"
              disabled={remove.isPending}
              onClick={() => {
                if (window.confirm("Delete this run with its log and files?")) remove.mutate();
              }}
              className="text-sm text-slate-600 hover:text-red-700 hover:underline"
            >
              Delete
            </button>
          )}
        </div>
      </div>
      <p className="mt-2 text-sm text-slate-700">
        Approved {when(run.created_at)} · <Clock run={run} />
        {active && run.started_at && ` of at most ${duration(run.limits.timeout_seconds)}`}
      </p>
      {run.error && (
        <p role="alert" className="mt-4 whitespace-pre-line break-words text-red-700">
          {run.error}
        </p>
      )}

      {run.verdict && (
        <section className="mt-6 flex flex-wrap items-center gap-3 rounded-md border border-slate-200 bg-white p-4">
          <h2 className="font-semibold">Compared with the paper</h2>
          <VerdictBadge verdict={run.verdict} />
          <Link to={`/runs/${run.id}/report`} className={`${primary} sm:ml-auto`}>
            Read the report
          </Link>
        </section>
      )}
      {run.metrics.length > 0 && (
        <Card title="Measured">
          <ul className="divide-y divide-slate-200">
            {run.metrics.map((metric) => (
              <li key={`${metric.name} ${metric.split}`} className="p-4">
                <p className="text-2xl font-semibold">
                  {round(metric.value)} {metric.unit}
                </p>
                <p className="text-slate-700">
                  {metric.name}, on the {metric.split} data
                </p>
              </li>
            ))}
          </ul>
          {run.target && (
            <p className="border-t border-slate-200 p-4 text-sm text-slate-700">
              The paper reports {run.target.reported_value} {run.target.unit}.
            </p>
          )}
        </Card>
      )}
      <Log text={log} active={active} />
      {run.artifacts.length > 0 && (
        <Card title="Output files">
          <ul className="divide-y divide-slate-200">
            {run.artifacts.map((file) => (
              <li key={file.name} className="flex justify-between gap-3 px-4 py-2">
                <a
                  href={runFileUrl(run.id, file.name)}
                  download={file.name}
                  className="break-all text-indigo-700 hover:underline"
                >
                  {file.name}
                </a>
                <span className="text-sm text-slate-600">{fileSize(file.size)}</span>
              </li>
            ))}
          </ul>
        </Card>
      )}
      <details className="mt-6">
        <summary className="cursor-pointer font-semibold">Full record of this run</summary>
        <dl className="mt-2 divide-y divide-slate-200 rounded-md border border-slate-200 bg-white text-sm">
          {record.map(([name, value]) => (
            <div key={name} className="gap-3 px-4 py-2 sm:flex">
              <dt className="w-36 shrink-0 text-slate-600">{name}</dt>
              <dd className="min-w-0 break-all font-mono text-xs leading-5">{value}</dd>
            </div>
          ))}
        </dl>
      </details>
      {error && (
        <p role="alert" className="mt-4 text-red-700">
          {error.message}
        </p>
      )}
    </main>
  );
}
