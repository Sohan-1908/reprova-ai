import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";
import { Link, useNavigate, useParams } from "react-router";

import {
  approveRun,
  deleteProject,
  editProject,
  getProject,
  isActive,
  isBuilding,
  retryProject,
  type Limits,
  type Project,
} from "./api";
import { smallButton } from "./PlanField";
import { Card, duration, fileSize, input, primary, StatusBadge, when } from "./ui";

const ORDER = ["model.py", "data.py", "tests.py", "config.json", "README.md", "main.py", "check.py"];
const codeBox = "w-full overflow-auto p-4 font-mono text-[13px] leading-5";

function Files({
  project,
  busy,
  editing,
  onEdit,
  onSave,
}: {
  project: Project;
  busy: boolean;
  editing: boolean;
  onEdit: (open: boolean) => void;
  onSave: (files: Record<string, string>) => void;
}) {
  const names = Object.keys(project.files).sort(
    (a, b) => (ORDER.indexOf(a) + 1 || 99) - (ORDER.indexOf(b) + 1 || 99),
  );
  const [picked, setPicked] = useState("model.py");
  const [draft, setDraft] = useState("");
  const name = names.includes(picked) ? picked : names[0]!;
  const text = project.files[name]!;
  const byAi = project.editable.includes(name);
  const canEdit = byAi && !isBuilding(project) && !project.outdated;

  return (
    <Card
      title="Files"
      note="Files marked AI were written by the AI and are yours to check. The rest comes from the plan or is the same for every project."
    >
      <div className="md:flex">
        <ul className="flex flex-wrap gap-1 border-b border-slate-200 p-2 md:w-48 md:shrink-0 md:flex-col md:flex-nowrap md:border-b-0 md:border-r">
          {names.map((file) => (
            <li key={file}>
              <button
                type="button"
                disabled={editing}
                aria-pressed={file === name}
                onClick={() => setPicked(file)}
                className={`flex w-full items-center justify-between gap-2 rounded px-2 py-1 text-left text-sm disabled:opacity-50 ${file === name ? "bg-indigo-100 font-medium text-indigo-900" : "hover:bg-slate-100"}`}
              >
                {file}
                {project.editable.includes(file) && (
                  <span className="rounded bg-violet-100 px-1.5 text-xs text-violet-900">AI</span>
                )}
              </button>
            </li>
          ))}
        </ul>
        {editing ? (
          <form
            className="min-w-0 flex-1"
            onSubmit={(event) => {
              event.preventDefault();
              onSave({ [name]: draft });
            }}
          >
            <textarea
              aria-label={name}
              value={draft}
              spellCheck={false}
              rows={28}
              onChange={(event) => setDraft(event.target.value)}
              className={`${codeBox} whitespace-pre`}
            />
            <div className="flex flex-wrap items-center gap-2 border-t border-slate-200 p-3 text-sm">
              <button
                type="submit"
                disabled={busy || !draft.trim() || draft === text}
                className={smallButton}
              >
                Save and check
              </button>
              <button type="button" onClick={() => onEdit(false)} className={smallButton}>
                Cancel
              </button>
              <span className="text-slate-600">
                The changed code is tested again. The AI does not change it.
              </span>
            </div>
          </form>
        ) : (
          <div className="min-w-0 flex-1">
            <pre tabIndex={0} aria-label={name} className={`${codeBox} max-h-[36rem]`}>
              {text}
            </pre>
            {canEdit && (
              <div className="border-t border-slate-200 p-3">
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => {
                    setDraft(text);
                    onEdit(true);
                  }}
                  className={smallButton}
                >
                  Edit {name}
                </button>
              </div>
            )}
          </div>
        )}
      </div>
    </Card>
  );
}

function Check({
  check,
  onFix,
}: {
  check: NonNullable<Project["check"]>;
  onFix: (() => void) | null;
}) {
  return (
    <Card title="Check in the sandbox">
      <div className="space-y-2 p-4 text-sm">
        <p className={check.passed ? "text-emerald-800" : "text-red-700"}>
          {check.passed
            ? "The tests passed, and a trial run on a small part of the data worked. This does not show that the method is implemented correctly."
            : "The code did not pass."}
        </p>
        {check.estimated_seconds !== null && (
          <p>
            Estimated time on all the data: about {duration(check.estimated_seconds)}. This assumes
            that time grows with the number of rows.
          </p>
        )}
        {check.passed && check.problem && (
          <div className="rounded bg-amber-50 p-2 text-amber-900">
            <p className="whitespace-pre-line">{check.problem}</p>
            {onFix && (
              <button type="button" onClick={onFix} className={`mt-2 ${smallButton}`}>
                Ask the AI to fix this
              </button>
            )}
          </div>
        )}
        <details open={!check.passed}>
          <summary className="cursor-pointer">Log</summary>
          <pre
            tabIndex={0}
            className="mt-2 max-h-80 overflow-auto rounded bg-slate-900 p-3 text-xs text-slate-100"
          >
            {check.log || "The log is empty."}
          </pre>
        </details>
      </div>
    </Card>
  );
}

function ApproveRun({
  project,
  busy,
  onApprove,
}: {
  project: Project;
  busy: boolean;
  onApprove: (limits: Limits) => void;
}) {
  const { limits, max_limits: max } = project;
  const [texts, setTexts] = useState({
    cpus: String(limits.cpus),
    memory: String(limits.memory_mb),
    minutes: String(limits.timeout_seconds / 60),
  });
  const fields = [
    ["cpus", "CPUs", max.cpus],
    ["memory", "Memory (MB)", max.memory_mb],
    ["minutes", "Time (minutes)", max.timeout_seconds / 60],
  ] as const;
  const valid = fields.every(([name, , most]) => {
    const value = Number(texts[name]);
    return texts[name].trim() !== "" && value > 0 && value <= most;
  });
  const minutes = Number(texts.minutes);
  const estimate = project.check?.estimated_seconds;
  function submit(event: FormEvent) {
    event.preventDefault();
    onApprove({
      cpus: Number(texts.cpus),
      memory_mb: Math.round(Number(texts.memory)),
      timeout_seconds: Math.max(Math.round(minutes * 60), 1),
    });
  }
  return (
    <section className="mt-6 rounded-md border border-slate-300 bg-white p-4">
      <h2 className="font-semibold">Approve a run</h2>
      <p className="mt-1 text-sm text-slate-700">
        This runs exactly the files above on all of {project.dataset.name} (
        {project.dataset.files.map((file) => `${file.name}, ${fileSize(file.size)}`).join("; ")}),
        in a container without internet access. Read data.py and model.py first: the result is only
        as good as this code.
      </p>
      <form onSubmit={submit}>
        <div className="mt-3 flex flex-wrap gap-3 text-sm">
          {fields.map(([name, label, most]) => (
            <label key={name}>
              {label}, at most {most}
              <input
                inputMode="decimal"
                value={texts[name]}
                onChange={(event) => setTexts({ ...texts, [name]: event.target.value })}
                className={`mt-1 block w-40 ${input}`}
              />
            </label>
          ))}
        </div>
        {estimate != null && minutes > 0 && estimate > minutes * 60 && (
          <p className="mt-2 text-sm text-amber-800">
            The estimate is {duration(estimate)}, so the run would probably be stopped before it
            finishes.
          </p>
        )}
        <button type="submit" disabled={busy || !valid} className={`mt-3 ${primary}`}>
          Approve and run
        </button>
        <p className="mt-2 break-all text-xs text-slate-600">
          Your approval covers version {project.content_hash.slice(0, 12)} of the code and data.
        </p>
      </form>
    </section>
  );
}

export function ProjectPage() {
  const { projectId = "" } = useParams();
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const key = ["project", projectId];
  const [editing, setEditing] = useState(false);
  const query = useQuery({
    queryKey: key,
    queryFn: () => getProject(projectId),
    refetchInterval: ({ state }) =>
      state.data && (isBuilding(state.data) || state.data.runs.some(isActive)) ? 1500 : false,
  });
  const project = query.data;
  const change = useMutation({
    mutationFn: (action: () => Promise<Project>) => action(),
    onSuccess: (updated) => {
      queryClient.setQueryData(key, updated);
      setEditing(false);
    },
    onError: () => queryClient.invalidateQueries({ queryKey: key }),
  });
  const approve = useMutation({
    mutationFn: (limits: Limits) => approveRun(projectId, project!.content_hash, limits),
    onSuccess: (run) => navigate(`/runs/${run.id}`),
    onError: () => queryClient.invalidateQueries({ queryKey: key }),
  });
  const remove = useMutation({
    mutationFn: () => deleteProject(projectId),
    onSuccess: () => navigate(`/plans/${project!.plan_id}`),
  });
  const error = change.error ?? approve.error ?? remove.error;
  const busy = change.isPending || approve.isPending || remove.isPending;

  if (query.isError && !project)
    return (
      <p role="alert" className="p-6 text-red-700">
        {query.error.message}
      </p>
    );
  if (!project) return <p className="p-6 text-slate-600">Loading…</p>;

  const fixing = project.status === "writing" && "tests.py" in project.files;
  return (
    <main className="mx-auto w-full max-w-5xl px-6 py-8">
      <Link to={`/plans/${project.plan_id}`} className="text-sm text-indigo-700 hover:underline">
        ← Plan
      </Link>
      <div className="mt-1 flex flex-wrap items-start justify-between gap-3">
        <h1 className="min-w-0 flex-1 basis-72 break-words text-xl font-semibold">
          Code: {project.name}
        </h1>
        <div className="flex items-center gap-3">
          <StatusBadge status={project.status} />
          <button
            type="button"
            disabled={busy}
            onClick={() => {
              if (window.confirm("Delete this code and all its runs?")) remove.mutate();
            }}
            className="text-sm text-slate-600 hover:text-red-700 hover:underline"
          >
            Delete
          </button>
        </div>
      </div>

      {isBuilding(project) && (
        <p role="status" className="mt-6">
          {project.status === "checking"
            ? "Running the tests and a small trial in the sandbox…"
            : fixing
              ? "The check found a problem. The AI is correcting the code…"
              : "Writing the code…"}{" "}
          <span className="text-slate-600">
            This can take a few minutes, because of the AI provider's limits. You can close the
            page; the work goes on.
          </span>
        </p>
      )}
      {project.outdated && (
        <p className="mt-6 rounded-md bg-amber-50 p-3 text-amber-900">
          The plan was changed after this code was written, so the code can no longer be run.
          Approve the plan and write new code.
        </p>
      )}
      {project.status === "failed" && (
        <div className="mt-6">
          <p role="alert" className="text-red-700">
            {project.error}
          </p>
          {!project.outdated && (
            <button
              type="button"
              disabled={busy || editing}
              onClick={() => change.mutate(() => retryProject(project.id))}
              className={`mt-2 ${smallButton}`}
            >
              {project.check && !project.check.passed ? "Let the AI try again" : "Try again"}
            </button>
          )}
        </div>
      )}

      {project.runs.length > 0 && (
        <Card title="Runs">
          <ul className="divide-y divide-slate-200">
            {project.runs.map((run) => (
              <li key={run.id} className="flex items-center justify-between gap-3 px-4 py-2">
                <Link to={`/runs/${run.id}`} className="text-indigo-700 hover:underline">
                  {when(run.created_at)}
                </Link>
                <StatusBadge status={run.status} />
              </li>
            ))}
          </ul>
        </Card>
      )}
      {project.mentions_result.length > 0 && (
        <p role="alert" className="mt-6 rounded-md bg-red-50 p-3 text-red-800">
          The number that the paper reports appears in {project.mentions_result.join(", ")}. Check
          that the code measures the result and does not just return it.
        </p>
      )}
      {project.check && !isBuilding(project) && (
        <Check
          check={project.check}
          onFix={
            project.outdated || busy || editing
              ? null
              : () => change.mutate(() => retryProject(project.id))
          }
        />
      )}
      {project.choices.length > 0 && (
        <Card
          title="Choices the AI made beyond the plan"
          note="Listed by the AI itself, so the list may be incomplete."
        >
          <ul className="list-disc space-y-1 py-4 pl-9 pr-4">
            {project.choices.map((choice, index) => (
              <li key={index} className="break-words">
                {choice}
              </li>
            ))}
          </ul>
        </Card>
      )}
      {Object.keys(project.files).length > 0 && (
        <Files
          project={project}
          busy={busy}
          editing={editing}
          onEdit={setEditing}
          onSave={(files) =>
            change.mutate(() => editProject(project.id, project.content_hash, files))
          }
        />
      )}
      {project.status === "review" && !project.outdated && !project.runs.some(isActive) && (
        <ApproveRun project={project} busy={busy || editing} onApprove={approve.mutate} />
      )}
      {error && (
        <p
          role="alert"
          className="sticky bottom-4 mt-4 rounded-md border border-red-300 bg-red-50 p-3 text-red-800"
        >
          {error.message}
        </p>
      )}
    </main>
  );
}
