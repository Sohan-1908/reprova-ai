import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";
import { Link } from "react-router";

import { createWorkspace, listWorkspaces } from "./api";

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
    <main className="mx-auto w-full max-w-4xl px-6 py-8">
      <h1 className="text-xl font-semibold">Workspaces</h1>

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
                <Link
                  to={`/workspaces/${workspace.id}`}
                  className="min-w-0 break-words font-medium text-indigo-700 hover:underline"
                >
                  {workspace.name}
                </Link>
                <time dateTime={workspace.created_at} className="shrink-0 text-slate-600">
                  {new Date(workspace.created_at).toLocaleDateString()}
                </time>
              </li>
            ))}
          </ul>
        )}
      </div>
    </main>
  );
}
