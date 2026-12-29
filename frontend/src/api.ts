export interface Health {
  status: "ok" | "unavailable";
  pgvector: string | null;
}

export interface Workspace {
  id: string;
  name: string;
  created_at: string;
}

export type PaperStatus =
  | "pending"
  | "downloading"
  | "parsing"
  | "indexing"
  | "ready"
  | "failed";

export interface Paper {
  id: string;
  workspace_id: string;
  source: "upload" | "arxiv";
  source_url: string | null;
  file_name: string | null;
  status: PaperStatus;
  error: string | null;
  title: string | null;
  authors: string[];
  abstract: string | null;
  year: number | null;
  page_count: number | null;
  extraction_warnings: string[];
  created_at: string;
}

export interface Section {
  id: string;
  parent_id: string | null;
  heading: string;
  page_start: number;
  page_end: number;
}

/** Fractions of the page, from its top left corner. */
export interface Region {
  page: number;
  x0: number;
  y0: number;
  x1: number;
  y1: number;
}

export interface Chunk {
  id: string;
  section_id: string | null;
  content_type: "abstract" | "paragraph" | "caption" | "table" | "reference";
  text: string;
  page_start: number;
  page_end: number;
  regions: Region[];
}

export interface PaperContent {
  sections: Section[];
  chunks: Chunk[];
}

export interface ChatSettings {
  provider: string;
  model: string;
  ready: boolean;
}

export interface Conversation {
  id: string;
  title: string;
  created_at: string;
}

export interface Citation {
  chunk_id: string;
  page: number;
  section: string | null;
  quote: string;
}

/** A question with its answer. Every citation was checked against the paper's text. */
export interface Exchange {
  id: string;
  conversation_id: string;
  question: string;
  search_query: string;
  statements: { text: string; citations: Citation[] }[];
  missing: string | null;
  removed: number;
  passages: string[];
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(`/api${path}`, init);
  if (!response.ok) {
    const body = await response.json().catch(() => null);
    const detail = typeof body?.detail === "string" ? body.detail : null;
    throw new Error(detail ?? `Request failed (${response.status})`);
  }
  return (response.status === 204 ? undefined : await response.json()) as T;
}

const postJson = (body: unknown): RequestInit => ({
  method: "POST",
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify(body),
});

export const getHealth = () => request<Health>("/health");
export const listWorkspaces = () => request<Workspace[]>("/workspaces");
export const getWorkspace = (id: string) => request<Workspace>(`/workspaces/${id}`);
export const createWorkspace = (name: string) =>
  request<Workspace>("/workspaces", postJson({ name }));

export const listPapers = (workspaceId: string) =>
  request<Paper[]>(`/workspaces/${workspaceId}/papers`);
export const uploadPaper = (workspaceId: string, file: File) => {
  const body = new FormData();
  body.append("file", file);
  return request<Paper>(`/workspaces/${workspaceId}/papers`, { method: "POST", body });
};
export const addArxivPaper = (workspaceId: string, url: string) =>
  request<Paper>(`/workspaces/${workspaceId}/papers/from-arxiv`, postJson({ url }));
export const getPaper = (id: string) => request<Paper>(`/papers/${id}`);
export const getPaperContent = (id: string) => request<PaperContent>(`/papers/${id}/content`);
export const retryPaper = (id: string) => request<Paper>(`/papers/${id}/retry`, { method: "POST" });
export const deletePaper = (id: string) => request<void>(`/papers/${id}`, { method: "DELETE" });
export const paperFileUrl = (id: string) => `/api/papers/${id}/file`;

export const getChatSettings = () => request<ChatSettings>("/chat/settings");
export const listConversations = (paperId: string) =>
  request<Conversation[]>(`/papers/${paperId}/conversations`);
export const getConversation = (id: string) => request<Exchange[]>(`/conversations/${id}`);
export const deleteConversation = (id: string) =>
  request<void>(`/conversations/${id}`, { method: "DELETE" });
export const askQuestion = (paperId: string, question: string, conversationId: string | null) =>
  request<Exchange>(
    `/papers/${paperId}/questions`,
    postJson({ question, conversation_id: conversationId }),
  );

export const isProcessing = (paper: Paper) =>
  paper.status !== "ready" && paper.status !== "failed";
export const paperName = (paper: Paper) =>
  paper.title ?? paper.file_name ?? paper.source_url ?? "Untitled paper";
