import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";
import { Link, useParams } from "react-router";

import {
  addArxivPaper,
  deletePaper,
  getWorkspace,
  isProcessing,
  listPapers,
  paperName,
  retryPaper,
  uploadPaper,
  type Paper,
  type PaperStatus,
} from "./api";

const STATUS: Record<PaperStatus, { label: string; style: string }> = {
  pending: { label: "Waiting", style: "bg-slate-100 text-slate-700" },
  downloading: { label: "Downloading", style: "bg-sky-100 text-sky-900" },
  parsing: { label: "Reading PDF", style: "bg-sky-100 text-sky-900" },
  indexing: { label: "Indexing", style: "bg-sky-100 text-sky-900" },
  ready: { label: "Ready", style: "bg-emerald-100 text-emerald-900" },
  failed: { label: "Failed", style: "bg-red-100 text-red-900" },
};

export function Library() {
  const { workspaceId = "" } = useParams();
  const queryClient = useQueryClient();
  const [url, setUrl] = useState("");
  const [notice, setNotice] = useState<string | null>(null);

  const workspace = useQuery({
    queryKey: ["workspace", workspaceId],
    queryFn: () => getWorkspace(workspaceId),
  });
  const papersKey = ["papers", workspaceId];
  const papers = useQuery({
    queryKey: papersKey,
    queryFn: () => listPapers(workspaceId),
    refetchInterval: (query) => (query.state.data?.some(isProcessing) ? 1000 : false),
  });

  const known = new Set(papers.data?.map((paper) => paper.id));
  const options = {
    onMutate: () => setNotice(null),
    onSettled: () => queryClient.invalidateQueries({ queryKey: papersKey }),
  };
  const showDuplicate = (paper: Paper) => {
    if (known.has(paper.id)) setNotice(`“${paperName(paper)}” is already in this workspace.`);
  };
  const upload = useMutation({
    ...options,
    mutationFn: (file: File) => uploadPaper(workspaceId, file),
    onSuccess: showDuplicate,
  });
  const arxiv = useMutation({
    ...options,
    mutationFn: () => addArxivPaper(workspaceId, url),
    onSuccess: (paper) => {
      setUrl("");
      showDuplicate(paper);
    },
  });
  const retry = useMutation({ ...options, mutationFn: retryPaper });
  const remove = useMutation({ ...options, mutationFn: deletePaper });
  const error = upload.error ?? arxiv.error ?? retry.error ?? remove.error;

  function submitArxiv(event: FormEvent) {
    event.preventDefault();
    upload.reset();
    arxiv.mutate();
  }

  return (
    <main className="mx-auto w-full max-w-4xl px-6 py-8">
      <Link to="/" className="text-sm text-indigo-700 hover:underline">
        ← Workspaces
      </Link>
      <h1 className="mt-1 break-words text-xl font-semibold">
        {workspace.data?.name ?? (workspace.isError ? workspace.error.message : "Loading…")}
      </h1>

      <div className="mt-6 flex flex-wrap items-center gap-3">
        <label className="cursor-pointer rounded-md bg-indigo-700 px-4 py-2 font-medium text-white focus-within:ring-2 focus-within:ring-indigo-400 focus-within:ring-offset-2 hover:bg-indigo-800">
          {upload.isPending ? "Uploading…" : "Upload PDF"}
          <input
            type="file"
            accept="application/pdf,.pdf"
            className="sr-only"
            disabled={upload.isPending}
            onChange={(event) => {
              const file = event.target.files?.[0];
              event.target.value = "";
              if (file) {
                arxiv.reset();
                upload.mutate(file);
              }
            }}
          />
        </label>
        <span className="text-slate-600">or</span>
        <form onSubmit={submitArxiv} className="flex min-w-64 flex-1 gap-2">
          <input
            aria-label="arXiv link or ID"
            placeholder="arXiv link or ID, such as 1607.01759"
            value={url}
            onChange={(event) => setUrl(event.target.value)}
            className="min-w-0 flex-1 rounded-md border border-slate-400 bg-white px-3 py-2"
          />
          <button
            type="submit"
            disabled={!url.trim() || arxiv.isPending}
            className="rounded-md border border-indigo-700 px-4 py-2 font-medium text-indigo-700 hover:bg-indigo-50 disabled:opacity-50"
          >
            Add
          </button>
        </form>
      </div>
      {error && (
        <p role="alert" className="mt-3 text-red-700">
          {error.message}
        </p>
      )}
      {notice && (
        <p role="status" className="mt-3 text-slate-700">
          {notice}
        </p>
      )}

      <div className="mt-6">
        {papers.isPending && <p className="text-slate-600">Loading papers…</p>}
        {papers.isError && (
          <p role="alert" className="text-red-700">
            Could not load papers. {papers.error.message}
          </p>
        )}
        {papers.data?.length === 0 && (
          <p className="text-slate-600">No papers yet. Upload a PDF or add an arXiv link.</p>
        )}
        {!!papers.data?.length && (
          <ul className="divide-y divide-slate-200 rounded-md border border-slate-200 bg-white">
            {papers.data.map((paper) => (
              <li key={paper.id} className="flex items-start justify-between gap-4 px-4 py-3">
                <div className="min-w-0">
                  {paper.status === "ready" ? (
                    <Link
                      to={`/papers/${paper.id}`}
                      className="break-words font-medium text-indigo-700 hover:underline"
                    >
                      {paperName(paper)}
                    </Link>
                  ) : (
                    <span className="break-words font-medium">{paperName(paper)}</span>
                  )}
                  <p className="text-sm text-slate-600">
                    {[
                      paper.authors.slice(0, 3).join(", ") +
                        (paper.authors.length > 3 ? " and others" : ""),
                      paper.year,
                      paper.page_count && `${paper.page_count} pages`,
                    ]
                      .filter(Boolean)
                      .join(" · ")}
                  </p>
                  {paper.error && <p className="text-sm text-red-700">{paper.error}</p>}
                </div>
                <div className="flex shrink-0 items-center gap-3 text-sm">
                  <span
                    className={`rounded-full px-2.5 py-0.5 font-medium ${STATUS[paper.status].style}`}
                  >
                    {STATUS[paper.status].label}
                  </span>
                  {paper.status === "failed" && (
                    <button
                      type="button"
                      onClick={() => retry.mutate(paper.id)}
                      className="text-indigo-700 hover:underline"
                    >
                      Retry
                    </button>
                  )}
                  <button
                    type="button"
                    aria-label={`Delete ${paperName(paper)}`}
                    onClick={() => {
                      if (window.confirm(`Delete “${paperName(paper)}” from this workspace?`))
                        remove.mutate(paper.id);
                    }}
                    className="text-slate-600 hover:text-red-700 hover:underline"
                  >
                    Delete
                  </button>
                </div>
              </li>
            ))}
          </ul>
        )}
      </div>
    </main>
  );
}
