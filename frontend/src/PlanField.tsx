import { useState, type FormEvent } from "react";
import { Link } from "react-router";

import type { Evidence, FieldValue, Mention, Sourced } from "./api";
import { Badge, input as inputStyle, smallButton, type Tone } from "./ui";

export type Kind = "text" | "number" | "lines";

const input = `w-full ${inputStyle}`;

const BADGES: Record<Sourced["provenance"], { label: string; tone: Tone }> = {
  reported: { label: "From the paper", tone: "paper" },
  assumed: { label: "Assumption", tone: "assume" },
  unknown: { label: "Not found", tone: "warn" },
};

export const show = (value: FieldValue | null) =>
  Array.isArray(value) ? value.join("; ") : String(value ?? "");

type Quoted = Pick<Evidence, "id" | "chunk_id" | "page" | "quote">;

export function Quotes({ paperId, quotes }: { paperId: string; quotes: Quoted[] }) {
  return (
    <ul className="mt-1 space-y-1">
      {quotes.map((item) => (
        <li key={item.id} className="border-l-2 border-mark-paper pl-3 text-sm text-soft">
          <span className="whitespace-pre-line break-words font-paper text-[0.95rem]">“{item.quote}”</span>{" "}
          {item.chunk_id ? (
            <Link
              to={`/papers/${paperId}?chunk=${item.chunk_id}&page=${item.page}`}
              target="_blank"
              className="whitespace-nowrap text-accent hover:underline"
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

const MANY = 6;

/** Other values that code found in the paper. Which one fits the result is for the user to say. */
function Mentions({
  found,
  planned,
  paperId,
}: {
  found: Mention[];
  planned: FieldValue | null;
  paperId: string;
}) {
  const known = planned !== null;
  const values = [...new Set(found.flatMap((mention) => mention.values))].filter(
    (value) => value !== planned,
  );
  const some = values.slice(0, MANY).join(", ") + (values.length > MANY ? " and more" : "");
  return (
    <details className="mt-1.5 text-sm">
      <summary className="cursor-pointer break-words text-warn">
        {known ? "The paper also gives" : "The paper mentions"} {some}.{" "}
        {known ? "Check which one belongs to your result." : "Check whether one belongs to your result."}
      </summary>
      <Quotes
        paperId={paperId}
        quotes={found.map((mention, index) => ({ ...mention, id: String(index) }))}
      />
    </details>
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
    <form onSubmit={submit} className="mt-2 space-y-2 rounded-lg bg-inset p-3 text-sm">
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
        <p role="alert" className="text-bad">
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
  mentions = [],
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
  mentions?: Mention[];
  evidence: Map<string, Evidence>;
  paperId: string;
  busy: boolean;
  editing: boolean;
  onEdit: (open: boolean) => void;
  onSave: (field: Sourced) => void;
  onRemove?: () => void;
}) {
  const quotes = field.evidence_ids.flatMap((id) => evidence.get(id) ?? []);
  return (
    <li className="px-5 py-3.5">
      <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1">
        <span className="w-36 shrink-0 text-sm font-medium text-muted">{label}</span>
        <span className="min-w-0 flex-1 basis-48 break-words">
          {field.provenance !== "unknown" && show(field.value)}
        </span>
        <Badge {...BADGES[field.provenance]} />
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
          <p className="mt-1 break-words text-sm text-soft">
            {field.provenance === "assumed" && "Reason: "}
            {field.rationale}
          </p>
        )}
        <Quotes paperId={paperId} quotes={quotes} />
        {mentions.length > 0 && (
          <Mentions found={mentions} planned={field.value} paperId={paperId} />
        )}
        {!editing && field.provenance === "unknown" && suggestion && (
          <div className="mt-1 text-sm">
            <p className="break-words">
              AI suggestion: <strong className="font-medium">{show(suggestion.value)}</strong>.{" "}
              <span className="text-soft">{suggestion.rationale}</span>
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
            className={`mr-3 mt-1 ${smallButton}`}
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
            className="mt-1 text-sm text-muted hover:text-bad hover:underline"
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
