export interface Health {
  status: "ok" | "unavailable";
  pgvector: string | null;
}

export interface Workspace {
  id: string;
  name: string;
  created_at: string;
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(`/api${path}`, {
    ...init,
    headers: { "Content-Type": "application/json" },
  });
  if (!response.ok) throw new Error(`Request failed (${response.status})`);
  return (await response.json()) as T;
}

export const getHealth = () => request<Health>("/health");
export const listWorkspaces = () => request<Workspace[]>("/workspaces");
export const createWorkspace = (name: string) =>
  request<Workspace>("/workspaces", { method: "POST", body: JSON.stringify({ name }) });
