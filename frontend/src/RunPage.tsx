import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import { Link, useNavigate, useParams } from "react-router";

import { cancelRun, deleteRun, getRun, getRunLog, isActive, runFileUrl, type Run } from "./api";
import {
  Card,
  duration,
  fileSize,
  PageHead,
  panel,
  primary,
  quietDelete,
  round,
  smallButton,
  StatusBadge,
  Trail,
  VerdictBadge,
  when,
} from "./ui";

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
        className="max-h-96 min-h-24 overflow-auto rounded-xl bg-code p-4 text-xs text-code-ink"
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
      <p role="alert" className="p-6 text-bad">
        {query.error.message}
      </p>
    );
  if (!run) return <p className="p-6 text-muted">Loading…</p>;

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
    <main className="mx-auto w-full max-w-5xl flex-1 px-4 pb-20 pt-6 sm:px-6">
      {run.project_id && (
        <Trail
          current="Run"
          links={{
            Paper: `/papers/${run.paper_id}`,
            Plan: `/plans/${run.plan_id}`,
            Code: `/projects/${run.project_id}`,
            ...(run.verdict && { Report: `/runs/${run.id}/report` }),
          }}
        />
      )}
      <PageHead title={run.name} note="A run in the sandbox">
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
            className={quietDelete}
          >
            Delete
          </button>
        )}
      </PageHead>
      <p className="mt-2 text-sm text-soft">
        Approved {when(run.created_at)} · <Clock run={run} />
        {active && run.started_at && ` of at most ${duration(run.limits.timeout_seconds)}`}
      </p>
      {run.error && (
        <p role="alert" className="mt-4 whitespace-pre-line break-words text-bad">
          {run.error}
        </p>
      )}

      {run.verdict && (
        <section className={`mt-8 flex flex-wrap items-center gap-3 p-5 ${panel}`}>
          <h2 className="font-semibold">Compared with the paper</h2>
          <VerdictBadge verdict={run.verdict} />
          <Link to={`/runs/${run.id}/report`} className={`${primary} sm:ml-auto`}>
            Read the report
          </Link>
        </section>
      )}
      {run.metrics.length > 0 && (
        <Card title="Measured">
          <ul className="divide-y divide-line">
            {run.metrics.map((metric) => (
              <li key={`${metric.name} ${metric.split}`} className="p-4">
                <p className="text-3xl font-semibold tracking-tight text-run">
                  {round(metric.value)} {metric.unit}
                </p>
                <p className="text-soft">
                  {metric.name}, on the {metric.split} data
                </p>
              </li>
            ))}
          </ul>
          {run.target && (
            <p className="border-t border-line p-4 text-sm text-soft">
              The paper reports {run.target.reported_value} {run.target.unit}.
            </p>
          )}
        </Card>
      )}
      <Log text={log} active={active} />
      {run.artifacts.length > 0 && (
        <Card title="Output files">
          <ul className="divide-y divide-line">
            {run.artifacts.map((file) => (
              <li key={file.name} className="flex justify-between gap-3 px-4 py-2">
                <a
                  href={runFileUrl(run.id, file.name)}
                  download={file.name}
                  className="break-all text-accent hover:underline"
                >
                  {file.name}
                </a>
                <span className="text-sm text-muted">{fileSize(file.size)}</span>
              </li>
            ))}
          </ul>
        </Card>
      )}
      <details className="mt-6">
        <summary className="cursor-pointer font-semibold">Full record of this run</summary>
        <dl className="mt-2 divide-y divide-line rounded-xl border border-line bg-surface text-sm">
          {record.map(([name, value]) => (
            <div key={name} className="gap-3 px-4 py-2 sm:flex">
              <dt className="w-36 shrink-0 text-muted">{name}</dt>
              <dd className="min-w-0 break-all font-mono text-xs leading-5">{value}</dd>
            </div>
          ))}
        </dl>
      </details>
      {error && (
        <p role="alert" className="mt-4 text-bad">
          {error.message}
        </p>
      )}
    </main>
  );
}
