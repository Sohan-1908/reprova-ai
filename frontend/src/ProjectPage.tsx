import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState, type FormEvent } from "react";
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
  type Place,
  type Project,
} from "./api";
import { Checklist } from "./Checklist";
import { Steps } from "./Steps";
import {
  Card,
  duration,
  fileSize,
  input,
  PageHead,
  panel,
  primary,
  quietDelete,
  RunBadge,
  smallButton,
  StatusBadge,
  Trail,
  when,
} from "./ui";

const ORDER = ["model.py", "data.py", "tests.py", "config.json", "README.md", "main.py", "progress.py", "check.py"];
const codeBox = "w-full overflow-auto p-4 font-mono text-[13px] leading-5";

function Files({
  project,
  place,
  onPick,
  busy,
  editing,
  onEdit,
  onSave,
}: {
  project: Project;
  /** The file on show, and the line to point out. */
  place: { file: string; line?: number };
  onPick: (file: string) => void;
  busy: boolean;
  editing: boolean;
  onEdit: (open: boolean) => void;
  onSave: (files: Record<string, string>) => void;
}) {
  const names = Object.keys(project.files).sort(
    (a, b) => (ORDER.indexOf(a) + 1 || 99) - (ORDER.indexOf(b) + 1 || 99),
  );
  const [draft, setDraft] = useState("");
  const name = names.includes(place.file) ? place.file : names[0]!;
  const text = project.files[name]!;
  const byAi = project.editable.includes(name);
  const canEdit = byAi && !isBuilding(project) && !project.outdated;
  const lines = text.split("\n");
  const marked = name === place.file && place.line ? place.line - 1 : null;
  const mark = useRef<HTMLElement>(null);
  useEffect(() => {
    mark.current?.scrollIntoView({ block: "center" }); // gives a promise, which must not be returned
  }, [place]);

  return (
    <Card
      title="Files"
      note="Files marked AI were written by the AI and are yours to check. The rest comes from the plan or is the same for every project."
    >
      <div className="md:flex">
        <ul className="flex flex-wrap gap-1 border-b border-line p-2 md:w-48 md:shrink-0 md:flex-col md:flex-nowrap md:border-b-0 md:border-r">
          {names.map((file) => (
            <li key={file}>
              <button
                type="button"
                disabled={editing}
                aria-pressed={file === name}
                onClick={() => onPick(file)}
                className={`flex w-full items-center justify-between gap-2 rounded px-2 py-1 text-left text-sm disabled:opacity-50 ${file === name ? "bg-accent-tint font-medium text-accent" : "hover:bg-inset"}`}
              >
                {file}
                {project.editable.includes(file) && (
                  <span className="rounded bg-assume-tint px-1.5 text-xs font-semibold text-assume">AI</span>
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
            <div className="flex flex-wrap items-center gap-2 border-t border-line p-3 text-sm">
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
              <span className="text-muted">
                The changed code is tested again. The AI does not change it.
              </span>
            </div>
          </form>
        ) : (
          <div className="min-w-0 flex-1">
            <pre tabIndex={0} aria-label={name} className={`${codeBox} max-h-[36rem]`}>
              {marked === null ? (
                text
              ) : (
                <>
                  {lines.slice(0, marked).map((line) => `${line}\n`)}
                  <mark ref={mark} className="block w-fit min-w-full bg-warn-tint text-ink">
                    {lines[marked] || " "}
                  </mark>
                  {lines.slice(marked + 1).join("\n")}
                </>
              )}
            </pre>
            {canEdit && (
              <div className="border-t border-line p-3">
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

/** What the critic wanted changed after an earlier run, and what the coding agent made of it. */
function Change({ change }: { change: NonNullable<Project["change"]> }) {
  return (
    <Card title="Changed after an earlier run">
      <div className="space-y-2 p-4">
        <p className="break-words font-medium">{change.title}</p>
        <p className="max-w-prose break-words text-sm text-soft">
          {change.because}{" "}
          {change.run_id ? (
            <Link to={`/runs/${change.run_id}/report`} className="text-accent hover:underline">
              Report of the earlier run
            </Link>
          ) : (
            "The earlier run was deleted."
          )}
        </p>
        {change.diff ? (
          <pre
            tabIndex={0}
            aria-label="Differences from the earlier code"
            className="max-h-96 overflow-auto rounded bg-code p-3 text-xs text-code-ink"
          >
            {change.diff.split("\n").map((line, index) => (
              <span
                key={index}
                className={`block ${line.startsWith("+") ? "bg-good/25" : line.startsWith("-") ? "bg-bad/25" : "opacity-80"}`}
              >
                {line || " "}
              </span>
            ))}
          </pre>
        ) : (
          <p className="text-sm text-muted">
            {change.kind === "setting"
              ? "The code is the same. It reads the new value from config.json."
              : "The code has not been changed yet."}
          </p>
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
        <p className={check.passed ? "text-good" : "text-bad"}>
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
          <div className="rounded bg-warn-tint p-2 text-warn">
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
            className="mt-2 max-h-80 overflow-auto rounded bg-code p-3 text-xs text-code-ink"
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
    <section className={`mt-8 p-5 ${panel}`}>
      <h2 className="font-semibold">Approve a run</h2>
      <p className="mt-1 text-sm text-soft">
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
          <p className="mt-2 text-sm text-warn">
            The estimate is {duration(estimate)}, so the run would probably be stopped before it
            finishes.
          </p>
        )}
        <button type="submit" disabled={busy || !valid} className={`mt-3 ${primary}`}>
          Approve and run
        </button>
        <p className="mt-2 break-all text-xs text-muted">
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
  const [place, setPlace] = useState<Pick<Place, "file"> & Partial<Place>>({ file: "model.py" });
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
      <p role="alert" className="p-6 text-bad">
        {query.error.message}
      </p>
    );
  if (!project) return <p className="p-6 text-muted">Loading…</p>;

  const fixing =
    project.status === "writing" &&
    "tests.py" in project.files &&
    (project.change?.applied ?? true);
  return (
    <main className="mx-auto w-full max-w-5xl flex-1 px-4 pb-20 pt-6 sm:px-6">
      <Trail
        current="Code"
        links={{ Paper: `/papers/${project.paper_id}`, Plan: `/plans/${project.plan_id}` }}
      />
      <PageHead title={project.name} note="The code for this plan">
        <StatusBadge status={project.status} />
        <button
          type="button"
          disabled={busy}
          onClick={() => {
            if (window.confirm("Delete this code and all its runs?")) remove.mutate();
          }}
          className={quietDelete}
        >
          Delete
        </button>
      </PageHead>

      {isBuilding(project) && (
        <p role="status" className="mt-6">
          {project.status === "checking"
            ? "Running the tests and a small trial in the sandbox…"
            : fixing
              ? "The check found a problem. The coding agent is repairing the code…"
              : project.change
                ? "The coding agent is making the change…"
                : "The coding agent is writing the code…"}{" "}
          <span className="text-muted">
            This can take a few minutes, because of the AI provider's limits. You can close the
            page; the work goes on.
          </span>
        </p>
      )}
      {project.steps.length > 0 && (
        <div className="mt-4">
          <Steps key={String(isBuilding(project))} steps={project.steps} live={isBuilding(project)} />
        </div>
      )}
      {project.outdated && (
        <p className="mt-6 rounded-md bg-warn-tint p-3 text-warn">
          The plan was changed after this code was written, so the code can no longer be run.
          Approve the plan and write new code.
        </p>
      )}
      {project.status === "failed" && (
        <div className="mt-6">
          <p role="alert" className="text-bad">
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
          <ul className="divide-y divide-line">
            {project.runs.map((run) => (
              <li key={run.id} className="flex items-center justify-between gap-3 px-4 py-2">
                <Link to={`/runs/${run.id}`} className="text-accent hover:underline">
                  {when(run.created_at)}
                </Link>
                <RunBadge run={run} />
              </li>
            ))}
          </ul>
        </Card>
      )}
      {project.change && <Change change={project.change} />}
      {project.mentions_result.length > 0 && (
        <p role="alert" className="mt-6 rounded-md bg-bad-tint p-3 text-bad">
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
      {!isBuilding(project) && (
        <Checklist checklist={project.checklist} onOpen={editing ? null : setPlace} />
      )}
      {Object.keys(project.files).length > 0 && (
        <Files
          project={project}
          place={place}
          onPick={(file) => setPlace({ file })}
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
          className="sticky bottom-4 mt-4 rounded-md border border-bad bg-bad-tint p-3 text-bad"
        >
          {error.message}
        </p>
      )}
    </main>
  );
}
