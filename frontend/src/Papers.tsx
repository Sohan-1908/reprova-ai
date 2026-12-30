import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";
import { Link, useNavigate } from "react-router";

import {
  comparePapers,
  isWorking,
  listComparisons,
  paperName,
  searchPassages,
  setTags,
  type Paper,
} from "./api";
import { Badge, input, panel, primary, smallButton, when } from "./ui";

export const MAX_COMPARED = 4;

/** Whether every word typed is somewhere in what is known about the paper. */
export function matches(paper: Paper, words: string) {
  const text = [paperName(paper), ...paper.authors, paper.year, ...paper.tags, paper.abstract]
    .join(" ")
    .toLowerCase();
  return words
    .toLowerCase()
    .split(/\s+/)
    .every((word) => text.includes(word));
}

/** One box: typing narrows the list of papers, sending it searches the text inside them. */
export function Find({
  workspaceId,
  words,
  onWords,
  tags,
}: {
  workspaceId: string;
  words: string;
  onWords: (words: string) => void;
  tags: string[];
}) {
  const inside = useMutation({ mutationFn: (q: string) => searchPassages(workspaceId, q) });
  const typed = words.trim();
  const change = (next: string) => {
    inside.reset();
    onWords(next);
  };
  function submit(event: FormEvent) {
    event.preventDefault();
    inside.mutate(typed);
  }
  return (
    <div className="mt-5">
      <form onSubmit={submit} className="flex flex-wrap gap-2">
        <input
          type="search"
          aria-label="Find papers"
          placeholder="Find by title, author, year or tag"
          maxLength={300}
          value={words}
          onChange={(event) => change(event.target.value)}
          className={`min-w-0 flex-1 basis-64 ${input}`}
        />
        <button type="submit" disabled={typed.length < 2 || inside.isPending} className={smallButton}>
          {inside.isPending ? "Searching…" : "Search inside the papers"}
        </button>
      </form>
      {tags.length > 0 && (
        <ul aria-label="Tags" className="mt-2 flex flex-wrap gap-1.5">
          {tags.map((tag) => {
            const active = typed.toLowerCase() === tag.toLowerCase();
            return (
              <li key={tag}>
                <button
                  type="button"
                  aria-pressed={active}
                  onClick={() => change(active ? "" : tag)}
                  className={`rounded-full border px-2.5 py-0.5 text-sm ${
                    active
                      ? "border-accent bg-accent-tint text-accent"
                      : "border-line-strong hover:border-accent hover:text-accent"
                  }`}
                >
                  {tag}
                </button>
              </li>
            );
          })}
        </ul>
      )}
      {inside.isError && (
        <p role="alert" className="mt-2 text-bad">
          {inside.error.message}
        </p>
      )}
      {inside.data && (
        <section className={`mt-3 ${panel}`}>
          <h3 className="px-5 pt-4 font-semibold">
            {inside.data.length ? `Passages about “${typed}”` : `Nothing found about “${typed}”`}
          </h3>
          <ul className="divide-y divide-line">
            {inside.data.map((passage) => (
              <li key={passage.chunk_id} className="px-5 py-3">
                <Link
                  to={`/papers/${passage.paper_id}?chunk=${passage.chunk_id}`}
                  className="text-sm font-semibold text-accent hover:underline"
                >
                  {passage.paper_title}, page {passage.page}
                  {passage.section && ` · ${passage.section}`}
                </Link>
                <p className="line-clamp-3 break-words font-paper leading-snug text-soft">
                  {passage.text}
                </p>
              </li>
            ))}
          </ul>
        </section>
      )}
    </div>
  );
}

/** The user's own labels for a paper. */
export function Tags({ paper }: { paper: Paper }) {
  const queryClient = useQueryClient();
  const [adding, setAdding] = useState<string | null>(null);
  const save = useMutation({
    mutationFn: (tags: string[]) => setTags(paper.id, tags),
    onSuccess: () => {
      setAdding(null);
      return queryClient.invalidateQueries({ queryKey: ["papers", paper.workspace_id] });
    },
  });
  return (
    <div className="mt-1.5 flex flex-wrap items-center gap-1.5 text-sm">
      {paper.tags.map((tag) => (
        <span
          key={tag}
          className="inline-flex items-center gap-1 rounded-full bg-inset px-2.5 py-0.5 text-soft ring-1 ring-inset ring-line"
        >
          {tag}
          <button
            type="button"
            aria-label={`Remove tag ${tag}`}
            onClick={() => save.mutate(paper.tags.filter((other) => other !== tag))}
            className="text-muted hover:text-bad"
          >
            ×
          </button>
        </span>
      ))}
      {adding === null ? (
        paper.tags.length < 10 && (
          <button
            type="button"
            aria-label={`Add a tag to ${paperName(paper)}`}
            onClick={() => setAdding("")}
            className="text-muted hover:text-accent hover:underline"
          >
            Add tag
          </button>
        )
      ) : (
        <form
          onSubmit={(event) => {
            event.preventDefault();
            if (adding.trim()) save.mutate([...paper.tags, adding.trim()]);
            else setAdding(null);
          }}
        >
          <input
            autoFocus
            aria-label="New tag"
            maxLength={40}
            value={adding}
            onChange={(event) => setAdding(event.target.value)}
            onKeyDown={(event) => event.key === "Escape" && setAdding(null)}
            className="w-36 rounded-full border border-line-strong bg-surface px-2.5 py-0.5"
          />
        </form>
      )}
      {save.isError && (
        <span role="alert" className="text-bad">
          {save.error.message}
        </span>
      )}
    </div>
  );
}

/** Starts a comparison of the papers that are ticked. */
export function CompareBar({
  workspaceId,
  selected,
  onClear,
}: {
  workspaceId: string;
  selected: string[];
  onClear: () => void;
}) {
  const navigate = useNavigate();
  const [focus, setFocus] = useState("");
  const compare = useMutation({
    mutationFn: () => comparePapers(workspaceId, selected, focus.trim()),
    onSuccess: (made) => navigate(`/comparisons/${made.id}`),
  });
  const count = selected.length;
  const tooFew = count < 2;
  return (
    <div className={`sticky bottom-4 z-10 mt-3 p-4 shadow-lg ${panel}`}>
      <form
        onSubmit={(event) => {
          event.preventDefault();
          compare.mutate();
        }}
        className="flex flex-wrap items-center gap-3"
      >
        <span className="font-medium">
          {tooFew ? "Tick another paper to compare it with" : `${count} papers chosen`}
        </span>
        {!tooFew && (
          <input
            aria-label="What to compare"
            placeholder="Anything special to look at? (optional)"
            maxLength={300}
            value={focus}
            onChange={(event) => setFocus(event.target.value)}
            className={`min-w-0 flex-1 basis-56 ${input}`}
          />
        )}
        <button
          type="submit"
          disabled={tooFew || compare.isPending || (focus.trim() !== "" && focus.trim().length < 3)}
          className={primary}
        >
          Compare
        </button>
        <button type="button" onClick={onClear} className="text-sm text-muted hover:underline">
          Clear
        </button>
      </form>
      {compare.isError && (
        <p role="alert" className="mt-2 text-bad">
          {compare.error.message}
        </p>
      )}
    </div>
  );
}

export function Comparisons({ workspaceId }: { workspaceId: string }) {
  const comparisons = useQuery({
    queryKey: ["comparisons", workspaceId],
    queryFn: () => listComparisons(workspaceId),
    refetchInterval: ({ state }) => (state.data?.some(isWorking) ? 2000 : false),
  });
  if (!comparisons.data?.length) return null;
  return (
    <section className="mt-10">
      <h2 className="text-lg font-semibold">Comparisons</h2>
      <ul className={`mt-2.5 divide-y divide-line ${panel}`}>
        {comparisons.data.map((comparison) => (
          <li
            key={comparison.id}
            className="flex flex-wrap items-center justify-between gap-x-6 gap-y-1 px-5 py-3.5"
          >
            <div className="min-w-0 flex-1 basis-72">
              <Link
                to={`/comparisons/${comparison.id}`}
                className="break-words font-medium hover:text-accent hover:underline"
              >
                {comparison.title}
              </Link>
              <p className="text-sm text-muted">
                {comparison.focus && `${comparison.focus} · `}
                {when(comparison.created_at)}
              </p>
            </div>
            {isWorking(comparison) && <Badge label="Working" tone="busy" />}
            {comparison.status === "failed" && <Badge label="Stopped" tone="bad" />}
          </li>
        ))}
      </ul>
    </section>
  );
}
