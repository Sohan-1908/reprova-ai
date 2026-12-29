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

export type PlanStatus =
  | "finding"
  | "choosing"
  | "drafting"
  | "review"
  | "approved"
  | "rejected"
  | "failed";

export interface PlanSummary {
  id: string;
  paper_id: string;
  goal: string;
  status: PlanStatus;
  error: string | null;
  created_at: string;
}

/** A quote that was found in the paper by code. */
export interface Evidence {
  id: string;
  chunk_id: string | null;
  page: number;
  section: string | null;
  quote: string;
}

export interface ReportedResult {
  id: string;
  method: string;
  dataset: string;
  metric: string;
  unit: string;
  value: number;
  table_column: string | null;
  evidence_ids: string[];
  chosen: boolean;
}

export type FieldValue = string | number | string[];

/** A value with its origin. An unknown field has no value; its rationale says what was found. */
export interface Sourced {
  provenance: "reported" | "assumed" | "unknown";
  value: FieldValue | null;
  evidence_ids: string[];
  rationale: string | null;
}

export interface ExperimentSpec {
  paper_id: string;
  name: string;
  objective: string;
  dataset: Record<"name" | "version" | "split" | "preprocessing", Sourced>;
  architecture: Sourced;
  implementation_steps: string[];
  training: Record<"optimizer" | "learning_rate" | "batch_size" | "epochs" | "seed", Sourced> & {
    other: Record<string, Sourced>;
  };
  target: {
    metric: string;
    unit: string;
    higher_is_better: boolean;
    reported_value: number;
    evidence_ids: string[];
    protocol: Sourced;
    tolerance: number | null;
  };
  limits: { cpus: number; memory_mb: number; timeout_seconds: number };
  risks: string[];
}

export interface Plan extends PlanSummary {
  model: string | null;
  results: ReportedResult[];
  evidence: Evidence[];
  draft: ExperimentSpec | null;
  spec: ExperimentSpec | null;
  content_hash: string | null;
  suggestions: Record<string, { value: FieldValue; rationale: string }>;
  blockers: string[];
  approvals: { decision: "approved" | "rejected"; content_hash: string; created_at: string }[];
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(`/api${path}`, init);
  if (!response.ok) {
    const body = await response.json().catch(() => null);
    // FastAPI gives a list when the request itself does not fit the schema.
    const detail = Array.isArray(body?.detail) ? body.detail[0]?.msg : body?.detail;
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

export const listPlans = (paperId: string) =>
  request<PlanSummary[]>(`/papers/${paperId}/reproduction-plans`);
export const createPlan = (paperId: string, goal: string) =>
  request<PlanSummary>(`/papers/${paperId}/reproduction-plans`, postJson({ goal }));
export const getPlan = (id: string) => request<Plan>(`/plans/${id}`);
export const choosePlanTarget = (id: string, resultId: string) =>
  request<Plan>(`/plans/${id}/target`, postJson({ result_id: resultId }));
export const editPlan = (id: string, contentHash: string, spec: ExperimentSpec) =>
  request<Plan>(`/plans/${id}`, {
    ...postJson({ content_hash: contentHash, spec }),
    method: "PATCH",
  });
export const decidePlan = (id: string, decision: "approve" | "reject", contentHash: string) =>
  request<Plan>(`/plans/${id}/${decision}`, postJson({ content_hash: contentHash }));
export const retryPlan = (id: string) => request<Plan>(`/plans/${id}/retry`, { method: "POST" });
export const deletePlan = (id: string) => request<void>(`/plans/${id}`, { method: "DELETE" });

export const isPlanning = (plan: PlanSummary) =>
  plan.status === "finding" || plan.status === "drafting";
export const isProcessing = (paper: Paper) =>
  paper.status !== "ready" && paper.status !== "failed";
export const paperName = (paper: Paper) =>
  paper.title ?? paper.file_name ?? paper.source_url ?? "Untitled paper";
