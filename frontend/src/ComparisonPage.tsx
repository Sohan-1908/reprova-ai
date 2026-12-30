import { useMutation, useQuery } from "@tanstack/react-query";
import { Link, useNavigate, useParams } from "react-router";

import { ASPECTS, deleteComparison, getComparison, isWorking, type Comparison } from "./api";
import { Quotes } from "./Profile";
import { Steps } from "./Steps";
import { Badge, PageHead, panel, quietDelete } from "./ui";

const cellId = (paperId: string, entry: number) => `note-${paperId}-${entry}`;

function Points({ comparison }: { comparison: Comparison }) {
  const kinds = [
    { kind: "differ", title: "Where they differ" },
    { kind: "agree", title: "What they share" },
  ];
  return (
    <div className="mt-8 grid gap-4 md:grid-cols-2">
      {kinds.map(({ kind, title }) => {
        const points = comparison.points.filter((point) => point.kind === kind);
        return (
          <section key={kind} className={`p-5 ${panel}`}>
            <h2 className="text-lg font-semibold">{title}</h2>
            {points.length === 0 && <p className="mt-2 text-muted">Nothing that the notes show.</p>}
            <ul className="mt-2 space-y-3">
              {points.map((point) => (
                <li key={point.text}>
                  <p>{point.text}</p>
                  <p className="mt-0.5 flex flex-wrap gap-x-3 text-xs text-muted">
                    {point.entries.map(({ paper_id, entry }) => {
                      const paper = comparison.papers.findIndex((paper) => paper.id === paper_id);
                      const note = comparison.papers[paper]?.entries[entry];
                      return (
                        note && (
                          <a
                            key={cellId(paper_id, entry)}
                            href={`#${cellId(paper_id, entry)}`}
                            className="hover:text-accent hover:underline"
                          >
                            Paper {paper + 1}, {ASPECTS[note.aspect].toLowerCase()}
                          </a>
                        )
                      );
                    })}
                  </p>
                </li>
              ))}
            </ul>
          </section>
        );
      })}
    </div>
  );
}

function Table({ comparison }: { comparison: Comparison }) {
  const navigate = useNavigate();
  return (
    <div
      className={`mt-6 overflow-x-auto ${panel}`}
      tabIndex={0}
      role="group"
      aria-label="The papers side by side"
    >
      <table className="w-full min-w-[44rem] table-fixed text-left align-top text-sm">
        <thead>
          <tr className="border-b border-line-strong">
            <td className="w-28 p-3" />
            {comparison.papers.map((paper, index) => (
              <th key={paper.id} scope="col" className="p-3 align-top font-normal">
                <span className="text-xs text-muted">Paper {index + 1}</span>
                <Link
                  to={`/papers/${paper.id}`}
                  className="block break-words font-paper text-lg font-semibold leading-snug hover:text-accent hover:underline"
                >
                  {paper.title}
                </Link>
                {paper.year && <span className="text-muted">{paper.year}</span>}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {Object.entries(ASPECTS).map(([aspect, label]) => (
            <tr key={aspect} className="border-b border-line last:border-0">
              <th scope="row" className="p-3 align-top font-semibold text-accent">
                {label}
              </th>
              {comparison.papers.map((paper) => {
                const notes = paper.entries
                  .map((entry, index) => ({ entry, index }))
                  .filter(({ entry }) => entry.aspect === aspect);
                return (
                  <td key={paper.id} className="space-y-2 p-3 align-top">
                    {notes.length === 0 && <span className="text-muted">Not found</span>}
                    {notes.map(({ entry, index }) => (
                      <div
                        key={index}
                        id={cellId(paper.id, index)}
                        className="scroll-mt-6 rounded break-words target:bg-accent-tint target:ring-4 target:ring-accent-tint"
                      >
                        {entry.text}
                        <Quotes
                          citations={entry.citations}
                          onOpen={(chunk, page) =>
                            navigate(`/papers/${paper.id}?chunk=${chunk}&page=${page}`)
                          }
                        />
                      </div>
                    ))}
                  </td>
                );
              })}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function ComparisonPage() {
  const { comparisonId = "" } = useParams();
  const navigate = useNavigate();
  const query = useQuery({
    queryKey: ["comparison", comparisonId],
    queryFn: () => getComparison(comparisonId),
    refetchInterval: ({ state }) => (state.data && isWorking(state.data) ? 1000 : false),
  });
  const remove = useMutation({
    mutationFn: () => deleteComparison(comparisonId),
    onSuccess: () => navigate(`/workspaces/${query.data?.workspace_id}`),
  });
  const comparison = query.data;
  if (!comparison)
    return (
      <p role={query.isError ? "alert" : undefined} className="p-6 text-muted">
        {query.isError ? query.error.message : "Loading…"}
      </p>
    );
  const working = isWorking(comparison);
  const error = remove.error?.message ?? comparison.work?.error;
  return (
    <main className="mx-auto w-full max-w-6xl flex-1 px-4 pb-20 pt-6 sm:px-6">
      <Link
        to={`/workspaces/${comparison.workspace_id}`}
        className="text-sm font-medium text-accent hover:underline"
      >
        Library
      </Link>
      <PageHead
        title="Papers side by side"
        note={comparison.focus ? `With a focus on: ${comparison.focus}` : undefined}
      >
        {working && <Badge label="Working" tone="busy" />}
        {!working && (
          <button
            type="button"
            onClick={() => {
              if (window.confirm("Delete this comparison?")) remove.mutate();
            }}
            className={quietDelete}
          >
            Delete
          </button>
        )}
      </PageHead>
      {error && (
        <p role="alert" className="mt-4 text-bad">
          {error}
        </p>
      )}
      {working && (
        <div className={`mt-6 p-5 ${panel}`}>
          <p className="mb-3">{comparison.title}</p>
          <Steps steps={comparison.work?.steps ?? []} live />
        </div>
      )}
      {comparison.status === "done" && <Points comparison={comparison} />}
      {comparison.papers.length > 0 && <Table comparison={comparison} />}
      {comparison.papers.length > 0 && (
        <p className="mt-3 max-w-prose text-sm text-muted">
          “Not found” means that the analyst found nothing it could quote. The paper may still say it.
          The points above are drawn from these notes by an AI, and results are only comparable on the
          same data and metric.
          {comparison.removed > 0 &&
            ` ${comparison.removed} ${comparison.removed === 1 ? "point was" : "points were"} left out because the notes do not support ${comparison.removed === 1 ? "it" : "them"}.`}
        </p>
      )}
      {!working && (
        <div className="mt-4">
          <Steps steps={comparison.work?.steps ?? []} />
        </div>
      )}
    </main>
  );
}
