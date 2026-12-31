import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Link } from "react-router";

import { addArxivPaper, findRelated, getRelated, type Paper } from "./api";
import { input, smallButton } from "./ui";

/** Papers on arXiv that are close to this one. The user sees and can change the words that are sent. */
export function Related({ paper }: { paper: Paper }) {
  const queryClient = useQueryClient();
  const key = ["related", paper.id];
  const [typed, setTyped] = useState<string | null>(null);
  const related = useQuery({
    queryKey: key,
    queryFn: () => getRelated(paper.id),
    refetchInterval: ({ state }) => (state.data?.status === "working" ? 1000 : false),
  });
  const search = useMutation({
    mutationFn: (words: string) => findRelated(paper.id, words),
    onSuccess: (started) => {
      setTyped(null); // shows the words that were really sent
      queryClient.setQueryData(key, started);
    },
  });
  const add = useMutation({
    mutationFn: (arxivId: string) => addArxivPaper(paper.workspace_id, arxivId),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: key }),
  });
  if (!related.data)
    return related.isError ? (
      <p role="alert" className="p-4 text-bad">
        Could not load the related papers. {related.error.message}
      </p>
    ) : null;
  const { found, status, error } = related.data;
  const words = typed ?? related.data.words;
  const working = search.isPending || status === "working";
  const problem = search.error?.message ?? add.error?.message ?? error;
  return (
    <section className="space-y-4 p-4">
      <div>
        <h2 className="font-semibold">Related papers on arXiv</h2>
        <p className="mt-1 text-sm text-soft">
          A search sends arXiv up to six of the words below, and the arXiv numbers of papers that this
          one cites. The results are sorted on this computer, by how close their abstracts are to
          this one.
        </p>
      </div>
      <form
        className="flex flex-wrap gap-2"
        onSubmit={(event) => {
          event.preventDefault();
          search.mutate(words.trim());
        }}
      >
        <input
          aria-label="Words to search for"
          maxLength={200}
          value={words}
          onChange={(event) => setTyped(event.target.value)}
          className={`min-w-0 flex-1 basis-48 ${input}`}
        />
        <button type="submit" disabled={working || words.trim().length < 2} className={smallButton}>
          Search arXiv
        </button>
      </form>
      {working && (
        <p role="status" className="text-sm text-info">
          Searching arXiv. It often takes 10 seconds or more to answer…
        </p>
      )}
      {!working && problem && (
        <p role="alert" className="text-sm text-bad">
          {problem}
        </p>
      )}
      {status === "done" && !working && found.length === 0 && (
        <p className="text-sm text-soft">Nothing was found. Try fewer or other words.</p>
      )}
      <ul className="divide-y divide-line">
        {found.map((item) => (
          <li key={item.arxiv_id} className="space-y-1 py-3">
            <h3 className="break-words font-paper text-base font-semibold leading-snug">
              <a
                href={`https://arxiv.org/abs/${encodeURI(item.arxiv_id)}`}
                target="_blank"
                rel="noreferrer"
                className="hover:text-accent hover:underline"
              >
                {item.title}
              </a>
            </h3>
            <p className="text-sm text-muted">
              {item.authors.slice(0, 3).join(", ")}
              {item.authors.length > 3 && " and others"} · {item.year}
              {item.cited && " · Cited by this paper"}
            </p>
            <details className="text-sm">
              <summary className="w-fit text-muted hover:text-accent">Abstract</summary>
              <p className="mt-1 break-words font-paper text-base leading-snug">{item.abstract}</p>
            </details>
            {item.paper_id ? (
              <Link
                to={`/papers/${item.paper_id}`}
                className="text-sm font-medium text-accent hover:underline"
              >
                In your library
              </Link>
            ) : (
              <button
                type="button"
                aria-label={`Add “${item.title}” to the library`}
                disabled={add.isPending}
                onClick={() => add.mutate(item.arxiv_id)}
                className={smallButton}
              >
                {add.isPending && add.variables === item.arxiv_id ? "Adding…" : "Add to the library"}
              </button>
            )}
          </li>
        ))}
      </ul>
    </section>
  );
}
