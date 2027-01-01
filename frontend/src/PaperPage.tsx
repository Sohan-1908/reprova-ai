import { useQuery } from "@tanstack/react-query";
import { useEffect, useMemo, useState } from "react";
import { Link, useParams, useSearchParams } from "react-router";

import {
  DEMO,
  getPaper,
  getPaperContent,
  isProcessing,
  paperFileUrl,
  paperName,
  type Chunk,
  type Paper,
  type Section,
} from "./api";
import { Chat } from "./Chat";
import { PdfViewer } from "./PdfViewer";
import { Profile } from "./Profile";
import { Related } from "./Related";
import { Reproduce } from "./Reproduce";

const TABS = { overview: "Overview", ask: "Ask", reproduce: "Reproduce", related: "Related", text: "Extracted text" };

function pagesLabel(chunk: Chunk) {
  return chunk.page_start === chunk.page_end
    ? `Page ${chunk.page_start}`
    : `Pages ${chunk.page_start}–${chunk.page_end}`;
}

function Overview({
  paper,
  onOpen,
}: {
  paper: Paper;
  onOpen: (chunkId: string, page: number) => void;
}) {
  return (
    <div className="space-y-4 p-4">
      <h1 className="text-balance font-paper text-2xl font-semibold leading-tight">{paperName(paper)}</h1>
      <p className="text-sm text-soft">
        {paper.authors.length > 0
          ? paper.authors.join(", ")
          : "Authors are only listed for papers added from arXiv."}
        {paper.year && ` · ${paper.year}`}
      </p>
      {paper.source_url && (
        <a
          href={paper.source_url}
          target="_blank"
          rel="noreferrer"
          className="text-sm text-accent hover:underline"
        >
          View on arXiv
        </a>
      )}
      <div>
        <h2 className="font-semibold">Abstract</h2>
        <p className="mt-1 whitespace-pre-line font-paper leading-relaxed">
          {paper.abstract ?? "No abstract was found."}
        </p>
      </div>
      <Profile paperId={paper.id} onOpen={onOpen} />
      {paper.extraction_warnings.length > 0 && (
        <div className="rounded-md border border-warn bg-warn-tint p-3 text-sm">
          <h2 className="font-semibold">Extraction warnings</h2>
          <ul className="mt-1 list-inside list-disc">
            {paper.extraction_warnings.map((warning) => (
              <li key={warning}>{warning}</li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}

export default function PaperPage() {
  const { paperId = "" } = useParams();
  // The selected passage lives in the address, so any passage can be linked to.
  const [params, setParams] = useSearchParams();
  const chunkId = params.get("chunk");
  const quotePage = Number(params.get("page")); // a passage can span pages; 0 if not given
  const [page, setPage] = useState(1);
  const [tab, setTab] = useState<keyof typeof TABS>(
    chunkId ? "text" : params.get("tab") === "related" ? "related" : "overview",
  );

  const paper = useQuery({
    queryKey: ["paper", paperId],
    queryFn: () => getPaper(paperId),
    refetchInterval: (query) =>
      query.state.data && isProcessing(query.state.data) ? 1000 : false,
  });
  const ready = paper.data?.status === "ready";
  const content = useQuery({
    queryKey: ["paper-content", paperId],
    queryFn: () => getPaperContent(paperId),
    enabled: ready,
  });

  const chunks = content.data?.chunks;
  const selected = chunks?.find((chunk) => chunk.id === chunkId);
  const headings = useMemo(
    () => new Map(content.data?.sections.map((section) => [section.id, section.heading])),
    [content.data],
  );

  useEffect(() => {
    if (!selected) return;
    setPage(quotePage || (selected.regions[0]?.page ?? selected.page_start));
    document.getElementById(`chunk-${selected.id}`)?.scrollIntoView({ block: "nearest" });
  }, [selected, quotePage]);

  function openQuote(chunk: string, page: number) {
    setParams({ chunk, page: String(page) }, { replace: true });
  }

  function openSection(section: Section) {
    setParams({}, { replace: true });
    setPage(section.page_start);
  }

  if (paper.isError)
    return (
      <p role="alert" className="p-6 text-bad">
        {paper.error.message}
      </p>
    );
  if (!paper.data) return <p className="p-6 text-muted">Loading…</p>;
  if (!ready)
    return (
      <main className="p-6">
        <p>
          {paper.data.status === "failed"
            ? paper.data.error
            : "This paper is still being processed. It will open when it is ready."}
        </p>
        <Link
          to={`/workspaces/${paper.data.workspace_id}`}
          className="text-accent hover:underline"
        >
          Back to the library
        </Link>
      </main>
    );

  const depth = (section: Section): number => {
    const parent = content.data?.sections.find((other) => other.id === section.parent_id);
    return parent ? depth(parent) + 1 : 0;
  };

  return (
    <main
      className={`grid flex-1 grid-cols-1 lg:flex-none lg:grid-cols-[15rem_minmax(0,1fr)_26rem] ${
        // The online demo has a notice under the header, 37 pixels high.
        DEMO ? "lg:h-[calc(100vh-3.5rem-37px)]" : "lg:h-[calc(100vh-3.5rem)]"
      }`}
    >
      <nav
        aria-label="Sections"
        className="max-h-60 overflow-auto border-r border-line bg-surface p-3 text-sm lg:max-h-none"
      >
        <Link
          to={`/workspaces/${paper.data.workspace_id}`}
          className="text-accent hover:underline"
        >
          Library
        </Link>
        <ul className="mt-3">
          {content.data?.sections.map((section) => (
            <li key={section.id}>
              <button
                type="button"
                onClick={() => openSection(section)}
                style={{ paddingLeft: `${0.5 + depth(section) * 0.9}rem` }}
                className="flex w-full justify-between gap-2 rounded py-1 pr-2 text-left hover:bg-inset"
              >
                <span>{section.heading}</span>
                <span className="text-muted">{section.page_start}</span>
              </button>
            </li>
          ))}
        </ul>
      </nav>

      <section aria-label="PDF" className="h-[80vh] min-w-0 lg:h-auto lg:min-h-0">
        <PdfViewer
          url={paperFileUrl(paper.data)}
          page={page}
          pageCount={paper.data.page_count ?? 1}
          onPageChange={setPage}
          highlights={selected?.regions ?? []}
        />
      </section>

      <section
        aria-label="Details"
        className="flex min-h-0 flex-col border-l border-line bg-surface"
      >
        <div role="tablist" className="flex border-b border-line text-sm font-medium">
          {(Object.keys(TABS) as (keyof typeof TABS)[]).map((name) => (
            <button
              key={name}
              type="button"
              role="tab"
              aria-selected={tab === name}
              onClick={() => setTab(name)}
              className={`flex-auto whitespace-nowrap border-b-2 px-2 py-2.5 ${
                tab === name ? "border-accent text-accent" : "border-transparent"
              }`}
            >
              {TABS[name]}
            </button>
          ))}
        </div>
        <div role="tabpanel" className="min-h-0 flex-1 overflow-auto">
          {tab === "overview" && <Overview paper={paper.data} onOpen={openQuote} />}
          {/* Stays mounted, so that switching tabs does not lose an answer on its way. */}
          <div hidden={tab !== "ask"} className="h-full">
            <Chat
              paperId={paperId}
              openChunk={chunkId}
              onOpen={openQuote}
            />
          </div>
          {tab === "reproduce" && <Reproduce paperId={paperId} />}
          {tab === "related" && <Related paper={paper.data} />}
          {tab === "text" && content.isPending && <p className="p-4">Loading text…</p>}
          {tab === "text" && content.isError && (
            <p role="alert" className="p-4 text-bad">
              {content.error.message}
            </p>
          )}
          {tab === "text" && DEMO && (
            <p className="px-4 pt-4 text-sm text-muted">
              This demo only has the passages that are quoted somewhere in it.
            </p>
          )}
          {tab === "text" && (
            <ul className="space-y-2 p-3">
              {chunks?.map((chunk) => (
                <li key={chunk.id} id={`chunk-${chunk.id}`}>
                  <button
                    type="button"
                    aria-pressed={chunk.id === chunkId}
                    onClick={() => setParams({ chunk: chunk.id }, { replace: true })}
                    className={`w-full rounded-md border p-3 text-left text-sm ${
                      chunk.id === chunkId
                        ? "border-warn bg-warn-tint"
                        : "border-line hover:border-line-strong"
                    }`}
                  >
                    <span className="block text-xs font-medium text-muted">
                      {pagesLabel(chunk)} ·{" "}
                      {headings.get(chunk.section_id ?? "") ?? "Before the first section"}
                      {chunk.content_type === "table" && " · Table"}
                      {chunk.content_type === "caption" && " · Caption"}
                    </span>
                    <span
                      className={`mt-1 block whitespace-pre-wrap break-words ${
                        chunk.content_type === "table" ? "font-mono text-xs" : "font-paper text-base leading-snug"
                      }`}
                    >
                      {chunk.text}
                    </span>
                  </button>
                </li>
              ))}
            </ul>
          )}
        </div>
      </section>
    </main>
  );
}
