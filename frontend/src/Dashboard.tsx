import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";
import { Link } from "react-router";

import {
  createWorkspace,
  DEMO,
  getOverview,
  isActive,
  listRecentRuns,
  listWorkspaces,
  type Overview,
  type RecentRun,
} from "./api";
import { panel, Rings, RingValues, round, RunBadge, when } from "./ui";

function Runs({ runs }: { runs: RecentRun[] }) {
  return (
    <section className="mt-10">
      <h2 className="text-lg font-semibold">Recent runs</h2>
      <ul className={`mt-2.5 divide-y divide-line ${panel}`}>
        {runs.map((run) => (
          <li key={run.id} className="flex flex-wrap items-center gap-x-6 gap-y-2 px-5 py-4">
            <div className="min-w-0 flex-1 basis-64">
              <Link
                to={`/runs/${run.id}${isActive(run) ? "" : "/report"}`}
                className="break-words font-semibold hover:text-accent hover:underline"
              >
                {run.name}
              </Link>
              <p className="break-words text-sm text-muted">
                <span className="font-paper text-base">{run.paper_title ?? "Untitled paper"}</span> ·{" "}
                {when(run.created_at)}
              </p>
            </div>
            {run.comparison && run.comparison.measured_value !== null && (
              <p className="flex items-center gap-3 text-sm">
                <Rings
                  reported={run.comparison.reported_value}
                  measured={run.comparison.measured_value}
                  tolerance={run.comparison.tolerance}
                  className="h-7"
                />
                <span>
                  <strong className="text-run">{round(run.comparison.measured_value)}</strong> against{" "}
                  <strong className="text-accent">{round(run.comparison.reported_value)}</strong>
                </span>
              </p>
            )}
            <RunBadge run={run} />
          </li>
        ))}
      </ul>
    </section>
  );
}

const DECIDE = {
  target: { label: "Pick the number to reproduce", to: (id: string) => `/plans/${id}` },
  plan: { label: "Check the plan and decide", to: (id: string) => `/plans/${id}` },
  run: { label: "Read the code and approve a run", to: (id: string) => `/projects/${id}` },
  change: { label: "Decide on the critic’s change", to: (id: string) => `/runs/${id}/report` },
};

/** What cannot go on without the user. */
function WaitingForYou({ items }: { items: Overview["waiting"] }) {
  return (
    <section className="mt-10">
      <h2 className="text-lg font-semibold">Waiting for you</h2>
      <ul className={`mt-2.5 divide-y divide-line ${panel}`}>
        {items.map((item) => (
          <li key={`${item.kind} ${item.id}`} className="px-5 py-3.5">
            <Link
              to={DECIDE[item.kind].to(item.id)}
              className="break-words font-semibold hover:text-accent hover:underline"
            >
              {DECIDE[item.kind].label}: {item.title}
            </Link>
            <p className="break-words text-sm text-muted">
              <span className="font-paper text-base">{item.paper_title}</span> · {when(item.since)}
            </p>
          </li>
        ))}
      </ul>
    </section>
  );
}

function RecentPapers({ papers }: { papers: Overview["papers"] }) {
  return (
    <section className="mt-10">
      <h2 className="text-lg font-semibold">Recent papers</h2>
      <ul className={`mt-2.5 divide-y divide-line ${panel}`}>
        {papers.map((paper) => (
          <li
            key={paper.id}
            className="flex flex-wrap items-baseline justify-between gap-x-6 gap-y-1 px-5 py-3"
          >
            <Link
              to={paper.status === "ready" ? `/papers/${paper.id}` : `/workspaces/${paper.workspace_id}`}
              className="min-w-0 flex-1 basis-64 break-words font-paper text-lg font-semibold leading-snug hover:text-accent hover:underline"
            >
              {paper.title}
            </Link>
            <span className="text-sm text-muted">
              {paper.status === "failed" && "Could not be read · "}
              {!["ready", "failed"].includes(paper.status) && "Being processed · "}
              {paper.workspace_name}
            </span>
          </li>
        ))}
      </ul>
    </section>
  );
}

/** The last result that was measured, or what the two rings mean before there is one. */
function Latest({ run }: { run: RecentRun | undefined }) {
  const comparison = run?.comparison;
  const measured = comparison?.measured_value ?? null;
  return (
    <figure className="on-band w-full max-w-sm">
      <Rings
        reported={comparison?.reported_value ?? 0}
        measured={comparison ? measured : 0.5}
        tolerance={comparison?.tolerance ?? 1}
        className="w-full"
      />
      <figcaption className="text-center">
        {comparison && measured !== null ? (
          <RingValues
            reported={`${round(comparison.reported_value)} ${comparison.unit}`}
            measured={`${round(measured)} ${comparison.unit}`}
            runLabel={DEMO ? "This run" : "Your run"}
          />
        ) : (
          <p className="mt-4 text-sm text-band-muted">
            One ring is the paper, the other is your run. The closer the results, the more they
            overlap.
          </p>
        )}
        {run && (
          <Link
            to={`/runs/${run.id}/report`}
            className="mt-4 inline-block text-sm text-band-ink underline decoration-band-line underline-offset-4 hover:decoration-current"
          >
            Read the latest report
          </Link>
        )}
      </figcaption>
    </figure>
  );
}

export function Dashboard() {
  const queryClient = useQueryClient();
  const [name, setName] = useState("");
  const workspaces = useQuery({ queryKey: ["workspaces"], queryFn: listWorkspaces });
  const runs = useQuery({
    queryKey: ["recent-runs"],
    queryFn: listRecentRuns,
    refetchInterval: ({ state }) => (state.data?.some(isActive) ? 3000 : false),
  });
  const overview = useQuery({
    queryKey: ["overview"],
    queryFn: getOverview,
    refetchInterval: ({ state }) =>
      state.data?.papers.some((paper) => !["ready", "failed"].includes(paper.status)) ? 3000 : false,
  });
  const create = useMutation({
    mutationFn: createWorkspace,
    onSuccess: () => {
      setName("");
      return queryClient.invalidateQueries({ queryKey: ["workspaces"] });
    },
  });

  function submit(event: FormEvent) {
    event.preventDefault();
    create.mutate(name.trim());
  }

  return (
    <main className="flex-1 pb-16">
      <div className="bg-band text-band-ink [&_:focus-visible]:outline-band-paper">
        <div className="mx-auto flex max-w-6xl flex-col items-center gap-10 px-6 py-12 md:flex-row md:justify-between md:py-16">
          <div className="max-w-xl">
            <h1 className="text-4xl font-bold leading-[1.05] tracking-tight sm:text-5xl">
              Does the paper’s result hold up?
            </h1>
            <p className="mt-4 text-lg leading-relaxed text-band-muted">
              Pick one number from a machine-learning paper. Reprova finds how it was made, writes the
              code, runs it after you approve, and puts your number next to theirs.
            </p>
            {DEMO && workspaces.data?.[0] && (
              <Link
                to={`/workspaces/${workspaces.data[0].id}`}
                className="mt-7 inline-block rounded-lg bg-band-paper px-5 py-2.5 font-semibold text-band transition-colors hover:bg-band-ink"
              >
                See the recorded work
              </Link>
            )}
            {!DEMO && (
              <form onSubmit={submit} className="mt-7 flex gap-2">
                <input
                  aria-label="Workspace name"
                  placeholder="Name a workspace"
                  maxLength={200}
                  value={name}
                  onChange={(event) => setName(event.target.value)}
                  className="min-w-0 flex-1 rounded-lg border border-band-muted bg-transparent px-3.5 py-2.5 placeholder:text-band-muted"
                />
                <button
                  type="submit"
                  disabled={!name.trim() || create.isPending}
                  className="rounded-lg bg-band-paper px-5 py-2.5 font-semibold text-band transition-colors hover:bg-band-ink disabled:opacity-60 disabled:hover:bg-band-paper"
                >
                  Create
                </button>
              </form>
            )}
            {create.isError && (
              <p role="alert" className="mt-2 text-band-run">
                Could not create the workspace. {create.error.message}
              </p>
            )}
          </div>
          <Latest run={runs.data?.find((run) => run.comparison?.measured_value != null)} />
        </div>
      </div>

      <div className="mx-auto max-w-6xl px-6">
        {!!overview.data?.waiting.length && <WaitingForYou items={overview.data.waiting} />}
        <section className="mt-10">
          <h2 className="text-lg font-semibold">Workspaces</h2>
          {workspaces.isPending && <p className="mt-2 text-muted">Loading workspaces…</p>}
          {workspaces.isError && (
            <p role="alert" className="mt-2 text-bad">
              Could not load workspaces. {workspaces.error.message}
            </p>
          )}
          {workspaces.data?.length === 0 && (
            <p className="mt-2 text-muted">
              No workspaces yet. Name one above, then add the first paper to it.
            </p>
          )}
          {!!workspaces.data?.length && (
            <ul className="mt-2.5 grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
              {workspaces.data.map((workspace) => (
                <li
                  key={workspace.id}
                  className={`relative p-5 transition-colors focus-within:border-accent hover:border-accent ${panel}`}
                >
                  {/* The link covers the whole card. */}
                  <Link
                    to={`/workspaces/${workspace.id}`}
                    className="block break-words text-lg font-semibold after:absolute after:inset-0"
                  >
                    {workspace.name}
                  </Link>
                  <p className="mt-6 flex justify-between gap-3 text-sm text-muted">
                    <span>
                      {workspace.paper_count} {workspace.paper_count === 1 ? "paper" : "papers"}
                    </span>
                    <time dateTime={workspace.created_at}>
                      {new Date(workspace.created_at).toLocaleDateString(undefined, {
                        dateStyle: "medium",
                      })}
                    </time>
                  </p>
                </li>
              ))}
            </ul>
          )}
        </section>
        {runs.isError && (
          <p role="alert" className="mt-8 text-bad">
            Could not load recent runs. {runs.error.message}
          </p>
        )}
        {!!runs.data?.length && <Runs runs={runs.data} />}
        {!!overview.data?.papers.length && <RecentPapers papers={overview.data.papers} />}
      </div>
    </main>
  );
}
