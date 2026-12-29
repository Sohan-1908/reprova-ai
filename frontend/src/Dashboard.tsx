import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";

import { createWorkspace, getHealth, listWorkspaces } from "./api";

function SystemStatus() {
  const health = useQuery({ queryKey: ["health"], queryFn: getHealth, refetchInterval: 10_000 });
  if (health.isPending) return <span className="text-sm text-slate-600">Checking system…</span>;
  return health.isError ? (
    <span className="text-sm font-medium text-red-700">API or database unavailable</span>
  ) : (
    <span className="text-sm font-medium text-emerald-700">System ready</span>
  );
}

export function Dashboard() {
  const queryClient = useQueryClient();
  const [name, setName] = useState("");
  const workspaces = useQuery({ queryKey: ["workspaces"], queryFn: listWorkspaces });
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
    <div className="min-h-screen bg-slate-50 text-slate-900">
      <header className="border-b border-slate-200 bg-white">
        <div className="mx-auto flex max-w-4xl items-center justify-between px-6 py-4">
          <h1 className="text-lg font-semibold">Reprova AI</h1>
          <SystemStatus />
        </div>
      </header>

      <main className="mx-auto max-w-4xl px-6 py-8">
        <h2 className="text-xl font-semibold">Workspaces</h2>

        <form onSubmit={submit} className="mt-4 flex gap-2">
          <input
            aria-label="Workspace name"
            placeholder="Workspace name"
            maxLength={200}
            value={name}
            onChange={(event) => setName(event.target.value)}
            className="min-w-0 flex-1 rounded-md border border-slate-400 bg-white px-3 py-2"
          />
          <button
            type="submit"
            disabled={!name.trim() || create.isPending}
            className="rounded-md bg-indigo-700 px-4 py-2 font-medium text-white hover:bg-indigo-800 disabled:opacity-50"
          >
            Create
          </button>
        </form>
        {create.isError && (
          <p role="alert" className="mt-2 text-red-700">
            Could not create the workspace. {create.error.message}
          </p>
        )}

        <div className="mt-6">
          {workspaces.isPending && <p className="text-slate-600">Loading workspaces…</p>}
          {workspaces.isError && (
            <p role="alert" className="text-red-700">
              Could not load workspaces. {workspaces.error.message}
            </p>
          )}
          {workspaces.data?.length === 0 && (
            <p className="text-slate-600">No workspaces yet. Create one to get started.</p>
          )}
          {!!workspaces.data?.length && (
            <ul className="divide-y divide-slate-200 rounded-md border border-slate-200 bg-white">
              {workspaces.data.map((workspace) => (
                <li key={workspace.id} className="flex justify-between gap-4 px-4 py-3">
                  <span className="min-w-0 break-words font-medium">{workspace.name}</span>
                  <time dateTime={workspace.created_at} className="shrink-0 text-slate-600">
                    {new Date(workspace.created_at).toLocaleDateString()}
                  </time>
                </li>
              ))}
            </ul>
          )}
        </div>
      </main>
    </div>
  );
}
