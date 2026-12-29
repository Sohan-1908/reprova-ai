import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useMemo, useState, type FormEvent, type ReactNode } from "react";
import { Link, useNavigate, useParams } from "react-router";

import {
  choosePlanTarget,
  decidePlan,
  deletePlan,
  editPlan,
  getPlan,
  isPlanning,
  retryPlan,
  type Evidence,
  type ExperimentSpec,
  type Plan,
  type Sourced,
} from "./api";
import { PlanField, Quotes, smallButton, ValueForm, type Kind } from "./PlanField";
import { PlanBadge } from "./Reproduce";

const DATASET: [keyof ExperimentSpec["dataset"], string, Kind][] = [
  ["name", "Dataset", "text"],
  ["version", "Version", "text"],
  ["split", "Data split", "text"],
  ["preprocessing", "Preprocessing", "lines"],
];
const TRAINING: ["optimizer" | "learning_rate" | "batch_size" | "epochs" | "seed", string, Kind][] =
  [
    ["optimizer", "Optimizer", "text"],
    ["learning_rate", "Learning rate", "number"],
    ["batch_size", "Batch size", "number"],
    ["epochs", "Epochs", "number"],
    ["seed", "Random seed", "number"],
  ];
const primary =
  "rounded-md bg-indigo-700 px-4 py-2 font-medium text-white hover:bg-indigo-800 disabled:opacity-50";
const input = "rounded-md border border-slate-400 bg-white px-3 py-1.5";

function Card({ title, note, children }: { title: string; note?: string; children: ReactNode }) {
  return (
    <section className="mt-6">
      <h2 className="font-semibold">{title}</h2>
      {note && <p className="text-sm text-slate-600">{note}</p>}
      <div className="mt-2 rounded-md border border-slate-200 bg-white">{children}</div>
    </section>
  );
}

function ChooseTarget({
  plan,
  evidence,
  busy,
  onChoose,
}: {
  plan: Plan;
  evidence: Map<string, Evidence>;
  busy: boolean;
  onChoose: (resultId: string) => void;
}) {
  return (
    <Card
      title="Choose the number to reproduce"
      note="Check it against the paper: the quote is real, but the AI chose what it means."
    >
      <ul className="divide-y divide-slate-200">
        {plan.results.map((result) => (
          <li key={result.id} className="flex flex-wrap items-start justify-between gap-4 p-4">
            <div className="min-w-0 flex-1 basis-72">
              <p className="text-lg font-semibold">
                {result.value} {result.unit}
              </p>
              <p className="break-words">
                {result.metric} of {result.method} on {result.dataset}
              </p>
              {result.table_column && (
                <p className="text-sm text-slate-700">Table column: {result.table_column}</p>
              )}
              <Quotes
                paperId={plan.paper_id}
                quotes={result.evidence_ids.flatMap((id) => evidence.get(id) ?? [])}
              />
            </div>
            <button
              type="button"
              disabled={busy}
              onClick={() => onChoose(result.id)}
              aria-label={`Reproduce ${result.value} ${result.unit}, ${result.method}`}
              className={primary}
            >
              Reproduce this
            </button>
          </li>
        ))}
      </ul>
    </Card>
  );
}

/** Text with one item per line. */
function ListEditor({
  label,
  items,
  ordered,
  busy,
  editing,
  onEdit,
  onSave,
}: {
  label: string;
  items: string[];
  ordered?: boolean;
  busy: boolean;
  editing: boolean;
  onEdit: (open: boolean) => void;
  onSave: (items: string[]) => void;
}) {
  const [text, setText] = useState("");
  if (editing)
    return (
      <form
        className="p-4 text-sm"
        onSubmit={(event) => {
          event.preventDefault();
          onSave(
            text
              .split("\n")
              .map((line) => line.trim())
              .filter(Boolean),
          );
        }}
      >
        <label className="block">
          {label}, one per line
          <textarea
            rows={Math.max(items.length * 2, 4)}
            value={text}
            onChange={(event) => setText(event.target.value)}
            className={`mt-1 w-full ${input}`}
          />
        </label>
        <div className="mt-2 flex gap-2">
          <button type="submit" disabled={busy} className={smallButton}>
            Save
          </button>
          <button type="button" onClick={() => onEdit(false)} className={smallButton}>
            Cancel
          </button>
        </div>
      </form>
    );
  const List = ordered ? "ol" : "ul";
  return (
    <div className="p-4">
      <List className={`space-y-1 pl-5 ${ordered ? "list-decimal" : "list-disc"}`}>
        {items.map((item, index) => (
          <li key={index} className="break-words">
            {item}
          </li>
        ))}
      </List>
      <button
        type="button"
        disabled={busy}
        onClick={() => {
          setText(items.join("\n"));
          onEdit(true);
        }}
        aria-label={`Edit ${label.toLowerCase()}`}
        className={`mt-2 ${smallButton}`}
      >
        Edit
      </button>
    </div>
  );
}

function NumbersForm({
  fields,
  busy,
  onSave,
}: {
  fields: { name: string; label: string; value: number | null }[];
  busy: boolean;
  onSave: (values: number[]) => void;
}) {
  const saved = fields.map((field) => (field.value === null ? "" : String(field.value)));
  const [texts, setTexts] = useState(saved);
  const values = texts.map((text) => (text.trim() ? Number(text) : NaN));
  const changed = texts.some((text, index) => text !== saved[index]);
  function submit(event: FormEvent) {
    event.preventDefault();
    onSave(values);
  }
  return (
    <form onSubmit={submit} className="flex flex-wrap items-end gap-3 text-sm">
      {fields.map((field, index) => (
        <label key={field.name}>
          {field.label}
          <input
            inputMode="decimal"
            value={texts[index]}
            onChange={(event) =>
              setTexts(texts.map((text, i) => (i === index ? event.target.value : text)))
            }
            className={`mt-1 block w-32 ${input}`}
          />
        </label>
      ))}
      <button
        type="submit"
        disabled={busy || !changed || values.some((value) => !(value >= 0 && value < Infinity))}
        className={`${smallButton} py-1.5`}
      >
        Save
      </button>
      {changed && <span className="py-1.5 text-amber-800">Not saved yet</span>}
    </form>
  );
}

function AddSetting({
  taken,
  busy,
  onSave,
  onCancel,
}: {
  taken: string[];
  busy: boolean;
  onSave: (name: string, field: Sourced) => void;
  onCancel: () => void;
}) {
  const [name, setName] = useState("");
  const [problem, setProblem] = useState<string | null>(null);
  return (
    <div className="p-4 text-sm">
      <label>
        Name
        <input
          value={name}
          onChange={(event) => setName(event.target.value)}
          className={`ml-2 ${input}`}
        />
      </label>
      {problem && (
        <p role="alert" className="mt-1 text-red-700">
          {problem}
        </p>
      )}
      <ValueForm
        label="New setting"
        kind="text"
        initial={{ provenance: "unknown", value: null, evidence_ids: [], rationale: null }}
        busy={busy}
        onCancel={onCancel}
        onSave={(field) => {
          if (!name.trim()) setProblem("Give the setting a name.");
          else if (taken.includes(name.trim())) setProblem("This setting already exists.");
          else onSave(name.trim(), field);
        }}
      />
    </div>
  );
}

const round = (value: number) => Number(value.toPrecision(6));

function Review({
  plan,
  spec,
  evidence,
  busy,
  onSave,
  onDecide,
}: {
  plan: Plan;
  spec: ExperimentSpec;
  evidence: Map<string, Evidence>;
  busy: boolean;
  onSave: (spec: ExperimentSpec, done: () => void) => void;
  onDecide: (decision: "approve" | "reject") => void;
}) {
  // One editor at a time, so that a decision cannot leave half-typed changes behind.
  const [editing, setEditing] = useState<string | null>(null);
  const editor = (name: string) => ({
    busy,
    editing: editing === name,
    onEdit: (open: boolean) => setEditing(open ? name : null),
  });
  function save(change: (spec: ExperimentSpec) => void) {
    const next = structuredClone(spec);
    change(next);
    onSave(next, () => setEditing(null));
  }
  const field = (
    path: string,
    label: string,
    kind: Kind,
    read: (spec: ExperimentSpec) => Sourced | undefined,
    write: (spec: ExperimentSpec, value: Sourced) => void,
    onRemove?: () => void,
  ) => (
    <PlanField
      key={path}
      label={label}
      kind={kind}
      field={read(spec)!}
      original={plan.draft ? read(plan.draft) : undefined}
      suggestion={plan.suggestions[path]}
      evidence={evidence}
      paperId={plan.paper_id}
      onSave={(value) => save((next) => write(next, value))}
      onRemove={onRemove}
      {...editor(path)}
    />
  );

  const { target, limits, training } = spec;
  const all = [
    ...Object.values(spec.dataset),
    spec.architecture,
    ...TRAINING.map(([name]) => training[name]),
    ...Object.values(training.other),
    target.protocol,
  ];
  const count = (kind: Sourced["provenance"]) =>
    all.filter((item) => item.provenance === kind).length;
  const inReview = plan.status === "review";

  return (
    <>
      <p className="mt-2 text-sm text-slate-700">
        From the paper: {count("reported")} · Assumptions: {count("assumed")} · Not found:{" "}
        {count("unknown")}. Quotes were checked against the paper by code; whether they
        mean what the plan says is for you to judge.
      </p>
      {!inReview && (
        <p className="mt-2 text-sm text-slate-700">
          Changing anything puts this plan back in review.
        </p>
      )}

      <Card title="Target result">
        <div className="space-y-3 p-4">
          <div>
            <p className="text-lg font-semibold">
              {target.reported_value} {target.unit}
            </p>
            <p className="break-words">
              {target.metric}, {spec.name}
            </p>
            <Quotes
              paperId={plan.paper_id}
              quotes={target.evidence_ids.flatMap((id) => evidence.get(id) ?? [])}
            />
          </div>
          <NumbersForm
            key={String(target.tolerance)}
            fields={[
              { name: "tolerance", label: `Tolerance (${target.unit})`, value: target.tolerance },
            ]}
            busy={busy}
            onSave={([tolerance]) =>
              save((next) => {
                next.target.tolerance = tolerance!;
              })
            }
          />
          <p className="text-sm text-slate-700">
            {target.tolerance === null
              ? "How far may a run differ and still count as reproduced? You decide this now, so that it cannot be fitted to the result."
              : `A run counts as reproduced from ${round(target.reported_value - target.tolerance)} to ${round(target.reported_value + target.tolerance)} ${target.unit}.`}
          </p>
        </div>
        <ul className="border-t border-slate-200">
          {field(
            "target.protocol",
            "How it is measured",
            "text",
            (s) => s.target.protocol,
            (s, value) => (s.target.protocol = value),
          )}
        </ul>
      </Card>

      <Card title="Data">
        <ul className="divide-y divide-slate-200">
          {DATASET.map(([name, label, kind]) =>
            field(
              `dataset.${name}`,
              label,
              kind,
              (s) => s.dataset[name],
              (s, value) => (s.dataset[name] = value),
            ),
          )}
        </ul>
      </Card>

      <Card title="Model and training">
        <ul className="divide-y divide-slate-200">
          {field(
            "architecture",
            "Model",
            "text",
            (s) => s.architecture,
            (s, value) => (s.architecture = value),
          )}
          {TRAINING.map(([name, label, kind]) =>
            field(
              `training.${name}`,
              label,
              kind,
              (s) => s.training[name],
              (s, value) => (s.training[name] = value),
            ),
          )}
          {Object.keys(training.other)
            .sort()
            .map((name) =>
              field(
                `training.other.${name}`,
                name,
                "text",
                (s) => s.training.other[name],
                (s, value) => (s.training.other[name] = value),
                () => save((next) => delete next.training.other[name]),
              ),
            )}
        </ul>
        <div className="border-t border-slate-200">
          {editing === "new setting" ? (
            <AddSetting
              taken={Object.keys(training.other)}
              busy={busy}
              onCancel={() => setEditing(null)}
              onSave={(name, value) => save((next) => (next.training.other[name] = value))}
            />
          ) : (
            <button
              type="button"
              disabled={busy}
              onClick={() => setEditing("new setting")}
              className={`m-4 ${smallButton}`}
            >
              Add a setting
            </button>
          )}
        </div>
      </Card>

      <Card title="Steps" note="Proposed by the AI. These are not quotes from the paper.">
        <ListEditor
          label="Steps"
          ordered
          items={spec.implementation_steps}
          onSave={(items) => save((next) => (next.implementation_steps = items))}
          {...editor("steps")}
        />
      </Card>

      <Card title="Why the result may differ" note="Proposed by the AI.">
        <ListEditor
          label="Risks"
          items={spec.risks}
          onSave={(items) => save((next) => (next.risks = items))}
          {...editor("risks")}
        />
      </Card>

      <Card
        title="Limits for the full run"
        note="Estimated by the AI. The run is stopped when it passes one of them."
      >
        <div className="p-4">
          <NumbersForm
            key={JSON.stringify(limits)}
            fields={[
              { name: "cpus", label: "CPUs", value: limits.cpus },
              { name: "memory", label: "Memory (MB)", value: limits.memory_mb },
              { name: "time", label: "Time (minutes)", value: limits.timeout_seconds / 60 },
            ]}
            busy={busy}
            onSave={([cpus, memory, minutes]) =>
              save((next) => {
                next.limits = {
                  cpus: cpus!,
                  memory_mb: memory!,
                  timeout_seconds: Math.round(minutes! * 60),
                };
              })
            }
          />
        </div>
      </Card>

      {inReview && (
        <section className="mt-6 rounded-md border border-slate-300 bg-white p-4">
          <h2 className="font-semibold">Your decision</h2>
          {plan.blockers.length > 0 && (
            <div className="mt-2 text-sm">
              <p>Before you can approve:</p>
              <ul className="list-inside list-disc">
                {plan.blockers.map((blocker) => (
                  <li key={blocker}>{blocker}</li>
                ))}
              </ul>
            </div>
          )}
          <p className="mt-2 text-sm text-slate-700">
            Approving allows Reprova to write the code for exactly this plan and test it in the
            sandbox. The full run needs a second approval.
          </p>
          <div className="mt-3 flex flex-wrap items-center gap-3">
            <button
              type="button"
              disabled={busy || editing !== null || plan.blockers.length > 0}
              onClick={() => onDecide("approve")}
              className={primary}
            >
              Approve plan
            </button>
            <button
              type="button"
              disabled={busy || editing !== null}
              onClick={() => onDecide("reject")}
              className="rounded-md border border-slate-400 px-4 py-2 font-medium hover:bg-slate-50 disabled:opacity-50"
            >
              Reject
            </button>
            {editing !== null && (
              <span className="text-sm text-amber-800">Save or cancel your open edit first.</span>
            )}
          </div>
        </section>
      )}
    </>
  );
}

export function PlanPage() {
  const { planId = "" } = useParams();
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const key = ["plan", planId];
  const query = useQuery({
    queryKey: key,
    queryFn: () => getPlan(planId),
    refetchInterval: (q) => (q.state.data && isPlanning(q.state.data) ? 1500 : false),
  });
  const plan = query.data;
  const evidence = useMemo(
    () => new Map(plan?.evidence.map((item) => [item.id, item])),
    [plan?.evidence],
  );

  const change = useMutation({
    mutationFn: (action: () => Promise<Plan>) => action(),
    onSuccess: (updated) => queryClient.setQueryData(key, updated),
    // The plan may have changed in another tab.
    onError: () => queryClient.invalidateQueries({ queryKey: key }),
  });
  const remove = useMutation({
    mutationFn: () => deletePlan(planId),
    onSuccess: () => navigate(`/papers/${plan!.paper_id}`),
  });
  const error = change.error ?? remove.error;

  if (query.isError && !plan)
    return (
      <p role="alert" className="p-6 text-red-700">
        {query.error.message}
      </p>
    );
  if (!plan) return <p className="p-6 text-slate-600">Loading…</p>;

  return (
    <main className="mx-auto w-full max-w-4xl px-6 py-8">
      <Link to={`/papers/${plan.paper_id}`} className="text-sm text-indigo-700 hover:underline">
        ← Paper
      </Link>
      <div className="mt-1 flex flex-wrap items-start justify-between gap-3">
        <h1 className="min-w-0 flex-1 basis-72 break-words text-xl font-semibold">
          Reproduce: {plan.goal}
        </h1>
        <div className="flex items-center gap-3">
          <PlanBadge status={plan.status} />
          <button
            type="button"
            onClick={() => {
              if (window.confirm("Delete this plan?")) remove.mutate();
            }}
            className="text-sm text-slate-600 hover:text-red-700 hover:underline"
          >
            Delete
          </button>
        </div>
      </div>

      {isPlanning(plan) && (
        <p role="status" className="mt-6">
          {plan.status === "finding"
            ? "Looking for this result in the paper…"
            : "Collecting the settings and drafting the plan…"}{" "}
          <span className="text-slate-600">
            This can take a minute or two. You can close the page; the work goes on.
          </span>
        </p>
      )}
      {plan.status === "failed" && (
        <div className="mt-6">
          <p role="alert" className="text-red-700">
            {plan.error}
          </p>
          <button
            type="button"
            disabled={change.isPending}
            onClick={() => change.mutate(() => retryPlan(plan.id))}
            className={`mt-2 ${smallButton}`}
          >
            Try again
          </button>
        </div>
      )}
      {plan.status === "approved" && (
        <p role="status" className="mt-6 rounded-md bg-emerald-50 p-3 text-emerald-900">
          You approved this plan. Writing its code is the next part of Reprova and is not built yet.
        </p>
      )}
      {plan.status === "choosing" && (
        <ChooseTarget
          plan={plan}
          evidence={evidence}
          busy={change.isPending}
          onChoose={(resultId) => change.mutate(() => choosePlanTarget(plan.id, resultId))}
        />
      )}
      {plan.spec && !isPlanning(plan) && (
        <Review
          plan={plan}
          spec={plan.spec}
          evidence={evidence}
          busy={change.isPending}
          onSave={(spec, done) =>
            change.mutate(() => editPlan(plan.id, plan.content_hash!, spec), { onSuccess: done })
          }
          onDecide={(decision) =>
            change.mutate(() => decidePlan(plan.id, decision, plan.content_hash!))
          }
        />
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
