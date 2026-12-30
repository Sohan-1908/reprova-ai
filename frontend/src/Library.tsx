import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";
import { Link, useNavigate, useParams } from "react-router";

import {
  addArxivPaper,
  deletePaper,
  deleteWorkspace,
  getWorkspace,
  isProcessing,
  listPapers,
  paperName,
  renameWorkspace,
  retryPaper,
  uploadPaper,
  type Paper,
  type PaperStatus,
  type Workspace,
} from "./api";
import { Goals } from "./Goals";
import { CompareBar, Comparisons, Find, matches, MAX_COMPARED, Tags } from "./Papers";
import { Badge, input, PageHead, panel, primary, quietDelete, smallButton, type Tone } from "./ui";

const STATUS: Record<PaperStatus, { label: string; tone: Tone }> = {
  pending: { label: "Waiting", tone: "quiet" },
  downloading: { label: "Downloading", tone: "busy" },
  parsing: { label: "Reading PDF", tone: "busy" },
  indexing: { label: "Indexing", tone: "busy" },
  ready: { label: "Ready", tone: "good" },
  failed: { label: "Failed", tone: "bad" },
};

/** The name of the workspace, with ways to change or delete it. */
function WorkspaceHead({ workspace, papers }: { workspace: Workspace; papers: number }) {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const [name, setName] = useState<string | null>(null); // while it is being changed
  const rename = useMutation({
    mutationFn: (name: string) => renameWorkspace(workspace.id, name),
    onSuccess: (updated) => {
      queryClient.setQueryData(["workspace", workspace.id], updated);
      setName(null);
    },
  });
  const remove = useMutation({
    mutationFn: () => deleteWorkspace(workspace.id),
    onSuccess: () => navigate("/"),
  });
  const error = rename.error ?? remove.error;
  const contents =
    papers === 0
      ? "It is empty."
      : `This also deletes ${papers === 1 ? "its paper" : `its ${papers} papers`} with all questions, plans, code, runs and reports.`;
  return (
    <>
      {name === null ? (
        <PageHead title={workspace.name}>
          <button type="button" onClick={() => setName(workspace.name)} className={smallButton}>
            Rename
          </button>
          <button
            type="button"
            disabled={remove.isPending}
            onClick={() => {
              if (window.confirm(`Delete the workspace “${workspace.name}”? ${contents}`))
                remove.mutate();
            }}
            className={quietDelete}
          >
            Delete workspace
          </button>
        </PageHead>
      ) : (
        <form
          onSubmit={(event) => {
            event.preventDefault();
            rename.mutate(name.trim());
          }}
          className="mt-5 flex flex-wrap items-center gap-2"
        >
          <input
            autoFocus
            aria-label="New name"
            maxLength={200}
            value={name}
            onChange={(event) => setName(event.target.value)}
            className={`min-w-0 flex-1 basis-60 text-xl font-semibold ${input}`}
          />
          <button type="submit" disabled={!name.trim() || rename.isPending} className={primary}>
            Save
          </button>
          <button type="button" onClick={() => setName(null)} className={`${smallButton} py-2`}>
            Cancel
          </button>
        </form>
      )}
      {error && (
        <p role="alert" className="mt-2 text-bad">
          {error.message}
        </p>
      )}
    </>
  );
}

export function Library() {
  const { workspaceId = "" } = useParams();
  const queryClient = useQueryClient();
  const [url, setUrl] = useState("");
  const [notice, setNotice] = useState<string | null>(null);
  const [words, setWords] = useState("");
  const [ticked, setTicked] = useState<string[]>([]);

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

  const all = papers.data ?? [];
  const shown = words.trim() ? all.filter((paper) => matches(paper, words.trim())) : all;
  const tags = [...new Set(all.flatMap((paper) => paper.tags))].sort();
  const comparable = all.filter((paper) => paper.status === "ready");
  const chosen = ticked.filter((id) => comparable.some((paper) => paper.id === id));

  function submitArxiv(event: FormEvent) {
    event.preventDefault();
    upload.reset();
    arxiv.mutate();
  }

  return (
    <main className="mx-auto w-full max-w-5xl flex-1 px-4 pb-20 pt-6 sm:px-6">
      <Link to="/" className="text-sm font-medium text-accent hover:underline">
        All workspaces
      </Link>
      {workspace.data ? (
        <WorkspaceHead workspace={workspace.data} papers={papers.data?.length ?? 0} />
      ) : (
        <PageHead title={workspace.isError ? workspace.error.message : "Loading…"} />
      )}

      {!!papers.data?.length && <Goals workspaceId={workspaceId} />}

      {!!papers.data?.length && <h2 className="mt-10 text-lg font-semibold">Papers</h2>}
      <div className={`flex flex-wrap items-center gap-3 ${papers.data?.length ? "mt-2.5" : "mt-6"}`}>
        <label className={`cursor-pointer has-focus-visible:outline-2 has-focus-visible:outline-offset-2 has-focus-visible:outline-accent ${primary}`}>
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
        <span className="text-muted">or</span>
        <form onSubmit={submitArxiv} className="flex min-w-64 flex-1 gap-2">
          <input
            aria-label="arXiv link or ID"
            placeholder="arXiv link or ID, such as 1607.01759"
            value={url}
            onChange={(event) => setUrl(event.target.value)}
            className={`min-w-0 flex-1 py-2 ${input}`}
          />
          <button
            type="submit"
            disabled={!url.trim() || arxiv.isPending}
            className="rounded-lg border border-accent px-4 py-2 font-semibold text-accent hover:bg-accent-tint disabled:opacity-50"
          >
            Add
          </button>
        </form>
      </div>
      {error && (
        <p role="alert" className="mt-3 text-bad">
          {error.message}
        </p>
      )}
      {notice && (
        <p role="status" className="mt-3 text-soft">
          {notice}
        </p>
      )}

      {all.length > 0 && (
        <Find workspaceId={workspaceId} words={words} onWords={setWords} tags={tags} />
      )}

      <div className="mt-4">
        {papers.isPending && <p className="text-muted">Loading papers…</p>}
        {papers.isError && (
          <p role="alert" className="text-bad">
            Could not load papers. {papers.error.message}
          </p>
        )}
        {papers.data?.length === 0 && (
          <p className="text-muted">No papers yet. Upload a PDF or add an arXiv link.</p>
        )}
        {all.length > 0 && shown.length === 0 && (
          <p className="text-muted">No paper has “{words.trim()}” in its title, authors, abstract or tags.</p>
        )}
        {shown.length > 0 && (
          <ul className={`divide-y divide-line ${panel}`}>
            {shown.map((paper) => (
              <li key={paper.id} className="flex flex-wrap items-start justify-between gap-x-6 gap-y-2 px-5 py-4">
                {comparable.length > 1 && (
                  <input
                    type="checkbox"
                    aria-label={`Choose ${paperName(paper)} to compare`}
                    checked={chosen.includes(paper.id)}
                    disabled={
                      paper.status !== "ready" ||
                      (chosen.length >= MAX_COMPARED && !chosen.includes(paper.id))
                    }
                    onChange={(event) =>
                      setTicked(
                        event.target.checked
                          ? [...chosen, paper.id]
                          : chosen.filter((id) => id !== paper.id),
                      )
                    }
                    className="-mr-3 mt-2 size-4 shrink-0 accent-accent"
                  />
                )}
                <div className="min-w-0 flex-1 basis-72">
                  {paper.status === "ready" ? (
                    <Link
                      to={`/papers/${paper.id}`}
                      className="break-words font-paper text-xl font-semibold leading-snug hover:text-accent hover:underline"
                    >
                      {paperName(paper)}
                    </Link>
                  ) : (
                    <span className="break-words font-paper text-xl font-semibold leading-snug">{paperName(paper)}</span>
                  )}
                  <p className="text-sm text-muted">
                    {[
                      paper.authors.slice(0, 3).join(", ") +
                        (paper.authors.length > 3 ? " and others" : ""),
                      paper.year,
                      paper.page_count && `${paper.page_count} pages`,
                    ]
                      .filter(Boolean)
                      .join(" · ")}
                  </p>
                  {paper.error && <p className="text-sm text-bad">{paper.error}</p>}
                  <Tags paper={paper} />
                </div>
                <div className="flex shrink-0 items-center gap-3 text-sm">
                  <Badge {...STATUS[paper.status]} />
                  {paper.status === "failed" && (
                    <button
                      type="button"
                      onClick={() => retry.mutate(paper.id)}
                      className="text-accent hover:underline"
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
                    className="text-muted hover:text-bad hover:underline"
                  >
                    Delete
                  </button>
                </div>
              </li>
            ))}
          </ul>
        )}
        {chosen.length > 0 && (
          <CompareBar workspaceId={workspaceId} selected={chosen} onClear={() => setTicked([])} />
        )}
      </div>
      {all.length > 0 && <Comparisons workspaceId={workspaceId} />}
    </main>
  );
}
