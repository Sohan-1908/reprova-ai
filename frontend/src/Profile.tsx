import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { analysePaper, ASPECTS, getAnalysis, isWorking, type Citation } from "./api";
import { Steps } from "./Steps";
import { primary, smallButton, when } from "./ui";

/** What the analyst wrote about the paper, aspect by aspect, with the quotes. */
export function Profile({
  paperId,
  onOpen,
}: {
  paperId: string;
  onOpen: (chunkId: string, page: number) => void;
}) {
  const queryClient = useQueryClient();
  const key = ["analysis", paperId];
  const analysis = useQuery({
    queryKey: key,
    queryFn: () => getAnalysis(paperId),
    refetchInterval: ({ state }) =>
      state.data?.work && isWorking(state.data.work) ? 1000 : false,
  });
  const start = useMutation({
    mutationFn: () => analysePaper(paperId),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: key }),
  });
  if (!analysis.data)
    return analysis.isError ? (
      <p role="alert" className="text-bad">
        Could not load the overview. {analysis.error.message}
      </p>
    ) : null;
  const { profile, work } = analysis.data;
  const working = start.isPending || (work !== null && isWorking(work));
  const error = start.error?.message ?? (work?.status === "failed" ? work.error : null);
  const aspects = Object.keys(ASPECTS) as (keyof typeof ASPECTS)[];
  const noted = (aspect: string) => profile?.entries.filter((entry) => entry.aspect === aspect) ?? [];
  const missing = aspects.filter((aspect) => !noted(aspect).length);

  return (
    <section className="space-y-4 border-t border-line pt-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 className="font-semibold">In short</h2>
        {profile && !working && (
          <button type="button" onClick={() => start.mutate()} className={smallButton}>
            Read it again
          </button>
        )}
      </div>
      {!profile && !working && (
        <>
          <p className="text-sm text-soft">
            The analyst reads the paper and notes its problem, method, data, results and limitations.
            Each note comes with a quote that is checked against the paper.
          </p>
          <button type="button" onClick={() => start.mutate()} className={primary}>
            Analyse this paper
          </button>
        </>
      )}
      {error && (
        <p role="alert" className="text-sm text-bad">
          {error}
        </p>
      )}
      {working && <Steps steps={work?.steps ?? []} live />}
      {profile && (
        <>
          <dl className="space-y-4">
            {aspects
              .filter((aspect) => noted(aspect).length)
              .map((aspect) => (
                <div key={aspect}>
                  <dt className="text-sm font-semibold text-accent">{ASPECTS[aspect]}</dt>
                  {noted(aspect).map((entry, index) => (
                    <dd key={index} className="mt-1 text-sm leading-relaxed">
                      {entry.text} <Quotes citations={entry.citations} onOpen={onOpen} />
                    </dd>
                  ))}
                </div>
              ))}
          </dl>
          {missing.length > 0 && (
            <p className="rounded-md border border-line bg-inset p-2 text-sm text-soft">
              Nothing noted on: {missing.map((aspect) => ASPECTS[aspect].toLowerCase()).join(", ")}.
              The analyst does not read every passage, so the paper may still say something.
            </p>
          )}
          <p className="text-xs text-muted">
            Written by {profile.model} on {when(profile.created_at)}.
          </p>
          {!working && <Steps steps={profile.steps} />}
        </>
      )}
    </section>
  );
}

/** The quotes behind a statement, folded, each with a link to its place in the paper. */
export function Quotes({
  citations,
  onOpen,
}: {
  citations: Citation[];
  onOpen: (chunkId: string, page: number) => void;
}) {
  const pages = [...new Set(citations.map((citation) => citation.page))];
  return (
    <details className="text-xs">
      <summary className="w-fit text-muted hover:text-accent">
        Quote, page {pages.join(" and ")}
      </summary>
      <ul className="mt-1 space-y-1">
        {citations.map((citation, index) => (
          <li key={index}>
            <button
              type="button"
              onClick={() => onOpen(citation.chunk_id, citation.page)}
              className="w-full break-words border-l-2 border-accent pl-2 text-left font-paper text-[0.95rem] leading-snug text-soft hover:text-accent"
            >
              “{citation.quote}”
            </button>
          </li>
        ))}
      </ul>
    </details>
  );
}
