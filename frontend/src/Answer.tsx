import type { Exchange, NamedPaper } from "./api";
import { Steps } from "./Steps";

/** The answer of the research agent, with the quotes it rests on. */
export function Answer({
  exchange,
  openChunk,
  onOpen,
  papers = [],
}: {
  exchange: Exchange;
  openChunk: string | null;
  onOpen: (chunkId: string, page: number, paperId?: string | null) => void;
  /** Given for an answer from several papers, to say where each quote is from. */
  papers?: NamedPaper[];
}) {
  const several = papers.length > 1;
  const source = (id?: string | null) => papers.find((paper) => paper.id === id)?.title;
  const { statements, missing, removed } = exchange;
  return (
    <div className="space-y-3 text-sm">
      {statements.map((statement, index) => (
        <div key={index}>
          <p className="whitespace-pre-line leading-relaxed">{statement.text}</p>
          <ul className="mt-1 space-y-1">
            {statement.citations.map((citation, position) => (
              <li key={position}>
                <button
                  type="button"
                  aria-pressed={citation.chunk_id === openChunk}
                  onClick={() => onOpen(citation.chunk_id, citation.page, citation.paper_id)}
                  className={`w-full break-words rounded border-l-4 px-2 py-1 text-left text-xs ${
                    citation.chunk_id === openChunk
                      ? "border-warn bg-warn-tint"
                      : "border-accent bg-inset hover:bg-inset"
                  }`}
                >
                  <span className="block font-semibold text-accent">
                    {several && `${source(citation.paper_id) ?? "Another paper"} · `}Page {citation.page}
                    {citation.section && ` · ${citation.section}`}
                  </span>
                  <span className="font-paper text-[0.95rem] leading-snug text-soft">“{citation.quote}”</span>
                </button>
              </li>
            ))}
          </ul>
        </div>
      ))}
      {(statements.length === 0 || missing) && (
        <div className="rounded-md border border-warn bg-warn-tint p-2">
          <p className="font-medium">
            {statements.length === 0
              ? "The research agent found no answer in the paper."
              : "Not found in the paper:"}
          </p>
          {missing && <p className="mt-1">{missing}</p>}
          {statements.length === 0 && (
            <p className="mt-1 text-xs text-soft">
              It read {exchange.passages.length} passages, not the whole paper, so the paper may
              still cover it. Try the paper's own words.
            </p>
          )}
        </div>
      )}
      {removed > 0 && (
        <p className="text-xs text-muted">
          {removed === 1 ? "1 statement was" : `${removed} statements were`} left out because the
          quote could not be found in the paper.
        </p>
      )}
      <Steps steps={exchange.steps} />
    </div>
  );
}
