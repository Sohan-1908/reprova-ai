import { useState, type FormEvent } from "react";
import { Link } from "react-router";

import type { Evidence, FieldValue, Sourced } from "./api";

export type Kind = "text" | "number" | "lines";

export const smallButton =
  "rounded border border-slate-400 bg-white px-2 py-0.5 text-sm hover:bg-slate-50 disabled:opacity-50";
const input = "w-full rounded-md border border-slate-400 bg-white px-3 py-1.5";

const BADGES = {
  reported: { label: "From the paper", style: "bg-emerald-100 text-emerald-900" },
  assumed: { label: "Assumption", style: "bg-violet-100 text-violet-900" },
  unknown: { label: "Not found", style: "bg-amber-100 text-amber-900" },
};

export const show = (value: FieldValue | null) =>
  Array.isArray(value) ? value.join("; ") : String(value ?? "");

export function Quotes({ paperId, quotes }: { paperId: string; quotes: Evidence[] }) {
  return (
    <ul className="mt-1 space-y-1">
      {quotes.map((item) => (
        <li key={item.id} className="border-l-2 border-slate-300 pl-3 text-sm text-slate-700">
          <span className="whitespace-pre-line break-words">“{item.quote}”</span>{" "}
          {item.chunk_id ? (
            <Link
              to={`/papers/${paperId}?chunk=${item.chunk_id}&page=${item.page}`}
              target="_blank"
              className="whitespace-nowrap text-indigo-700 hover:underline"
              aria-label={`Open page ${item.page} in a new tab`}
            >
              page {item.page} ↗
            </Link>
          ) : (
            <span className="whitespace-nowrap">page {item.page}</span>
          )}
        </li>
      ))}
    </ul>
  );
}

/** Turn typed text into a value, or say what is wrong with it. */
function parse(kind: Kind, text: string): { value: FieldValue } | { problem: string } {
  if (!text.trim()) return { problem: "Enter a value." };
  if (kind === "number") {
    const value = Number(text);
    return Number.isFinite(value) ? { value } : { problem: "Enter a number, such as 0.1 or 1e-4." };
  }
  if (kind === "lines") {
    return {
      value: text
        .split("\n")
        .map((line) => line.trim())
        .filter(Boolean),
    };
  }
  return { value: text.trim() };
}

export function ValueForm({
  label,
  kind,
  initial,
  busy,
  onSave,
  onCancel,
}: {
  label: string;
  kind: Kind;
  initial: Sourced;
  busy: boolean;
  onSave: (field: Sourced) => void;
  onCancel: () => void;
}) {
  const [text, setText] = useState(
    Array.isArray(initial.value) ? initial.value.join("\n") : show(initial.value),
  );
  const [reason, setReason] = useState(
    initial.provenance === "assumed" ? (initial.rationale ?? "") : "",
  );
  const [problem, setProblem] = useState<string | null>(null);

  function submit(event: FormEvent) {
    event.preventDefault();
    const parsed = parse(kind, text);
    if ("problem" in parsed) return setProblem(parsed.problem);
    if (!reason.trim()) return setProblem("Say why you chose this value.");
    setProblem(null);
    onSave({
      provenance: "assumed",
      value: parsed.value,
      evidence_ids: [],
      rationale: reason.trim(),
    });
  }

  return (
    <form onSubmit={submit} className="mt-2 space-y-2 rounded-md bg-slate-50 p-3 text-sm">
      <label className="block">
        Value{kind === "lines" && " (one step per line)"}
        {kind === "number" ? (
          <input
            aria-label={`${label}: value`}
            inputMode="decimal"
            value={text}
            onChange={(event) => setText(event.target.value)}
            className={input}
          />
        ) : (
          <textarea
            aria-label={`${label}: value`}
            rows={kind === "lines" ? 3 : 2}
            value={text}
            onChange={(event) => setText(event.target.value)}
            className={input}
          />
        )}
      </label>
      <label className="block">
        Reason
        <input
          aria-label={`${label}: reason`}
          value={reason}
          onChange={(event) => setReason(event.target.value)}
          className={input}
        />
      </label>
      {problem && (
        <p role="alert" className="text-red-700">
          {problem}
        </p>
      )}
      <div className="flex gap-2">
        <button type="submit" disabled={busy} className={smallButton}>
          Save as assumption
        </button>
        <button type="button" onClick={onCancel} className={smallButton}>
          Cancel
        </button>
      </div>
    </form>
  );
}

/** One value of the plan, where it came from, and the ways to change it. */
export function PlanField({
  label,
  kind,
  field,
  original,
  suggestion,
  evidence,
  paperId,
  busy,
  editing,
  onEdit,
  onSave,
  onRemove,
}: {
  label: string;
  kind: Kind;
  field: Sourced;
  original?: Sourced; // as extracted from the paper
  suggestion?: { value: FieldValue; rationale: string };
  evidence: Map<string, Evidence>;
  paperId: string;
  busy: boolean;
  editing: boolean;
  onEdit: (open: boolean) => void;
  onSave: (field: Sourced) => void;
  onRemove?: () => void;
}) {
  const badge = BADGES[field.provenance];
  const quotes = field.evidence_ids.flatMap((id) => evidence.get(id) ?? []);
  return (
    <li className="px-4 py-3">
      <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1">
        <span className="w-36 shrink-0 text-sm font-medium text-slate-600">{label}</span>
        <span className="min-w-0 flex-1 basis-48 break-words">
          {field.provenance !== "unknown" && show(field.value)}
        </span>
        <span className={`rounded-full px-2 py-0.5 text-xs font-medium ${badge.style}`}>
          {badge.label}
        </span>
        {!editing && (
          <button
            type="button"
            disabled={busy}
            onClick={() => onEdit(true)}
            aria-label={`${field.value === null ? "Set" : "Change"} ${label}`}
            className={smallButton}
          >
            {field.value === null ? "Set" : "Change"}
          </button>
        )}
      </div>
      <div className="sm:pl-39">
        {field.rationale && (
          <p className="mt-1 break-words text-sm text-slate-700">
            {field.provenance === "assumed" && "Reason: "}
            {field.rationale}
          </p>
        )}
        <Quotes paperId={paperId} quotes={quotes} />
        {!editing && field.provenance === "unknown" && suggestion && (
          <div className="mt-1 text-sm">
            <p className="break-words">
              AI suggestion: <strong className="font-medium">{show(suggestion.value)}</strong>.{" "}
              <span className="text-slate-700">{suggestion.rationale}</span>
            </p>
            <button
              type="button"
              disabled={busy}
              onClick={() => onSave({ provenance: "assumed", evidence_ids: [], ...suggestion })}
              aria-label={`Use the suggestion for ${label}`}
              className={`mt-1 ${smallButton}`}
            >
              Use suggestion
            </button>
          </div>
        )}
        {!editing && field.provenance === "assumed" && original?.provenance === "reported" && (
          <button
            type="button"
            disabled={busy}
            onClick={() => onSave(original)}
            className={`mt-1 ${smallButton}`}
          >
            Use the paper’s value: {show(original.value)}
          </button>
        )}
        {!editing && onRemove && (
          <button
            type="button"
            disabled={busy}
            onClick={onRemove}
            aria-label={`Remove ${label}`}
            className="mt-1 text-sm text-slate-600 hover:text-red-700 hover:underline"
          >
            Remove
          </button>
        )}
        {editing && (
          <ValueForm
            label={label}
            kind={kind}
            initial={field}
            busy={busy}
            onSave={onSave}
            onCancel={() => onEdit(false)}
          />
        )}
      </div>
    </li>
  );
}
