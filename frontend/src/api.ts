export interface Health {
  status: "ok" | "unavailable";
  pgvector: string | null;
}

export interface Account {
  name: string | null;
  /** False until the first account is made. */
  exists: boolean;
}

export interface Workspace {
  id: string;
  name: string;
  created_at: string;
}

export interface WorkspaceSummary extends Workspace {
  paper_count: number;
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
  tags: string[];
  created_at: string;
}

export interface FoundPassage {
  paper_id: string;
  paper_title: string;
  chunk_id: string;
  page: number;
  section: string | null;
  text: string;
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
  /** Missing in answers from before questions to several papers. */
  paper_id?: string | null;
}

/** One decision of an agent. It has no outcome while its tool is running. */
export interface AgentStep {
  agent: string;
  tool: string;
  why: string | null;
  input: Record<string, string | number | boolean>;
  outcome: string | null;
}

/** Work that an agent does in the background. */
export interface AgentRun {
  id: string;
  goal: string;
  status: "queued" | "running" | "done" | "failed";
  steps: AgentStep[];
  result: { conversation_id?: string } | null;
  error: string | null;
  created_at: string;
}

/** A goal for the supervisor, with what came of it. */
export interface Goal extends AgentRun {
  note: string;
  /** The papers are those that the answer quotes. */
  answers: { papers: NamedPaper[]; exchange: Exchange }[];
  plan: { id: string; paper_title: string | null; goal: string; status: PlanStatus } | null;
  review: { run_id: string; name: string; status: AgentRun["status"]; verdict: Verdict } | null;
  analysis: { paper: NamedPaper; status: AgentRun["status"] } | null;
  comparison: { id: string; title: string; status: AgentRun["status"] } | null;
  related: { paper: NamedPaper; status: SearchStatus | null } | null;
}

export type SearchStatus = "working" | "done" | "failed";

/** The latest search on arXiv for papers close to one paper, the closest first. */
export interface Related {
  /** Before the first search, a suggestion. */
  words: string;
  status: SearchStatus | null;
  error: string | null;
  found: {
    arxiv_id: string;
    title: string;
    authors: string[];
    abstract: string;
    year: number;
    cited: boolean;
    /** Set if the paper is in the library. */
    paper_id: string | null;
  }[];
}

export interface NamedPaper {
  id: string;
  title: string;
}

export const ASPECTS = {
  problem: "Problem",
  contributions: "What is new",
  method: "Method",
  datasets: "Data",
  baselines: "Compared with",
  metrics: "Measured by",
  training: "Training",
  results: "Results",
  limitations: "Limitations",
};

/** One note of the analyst. Its quotes were found in the paper by code. */
export interface ProfileEntry {
  aspect: keyof typeof ASPECTS;
  text: string;
  citations: Citation[];
}

export interface Analysis {
  profile: { entries: ProfileEntry[]; steps: AgentStep[]; model: string; created_at: string } | null;
  /** The analyst's latest work. */
  work: AgentRun | null;
}

export interface ComparisonSummary {
  id: string;
  title: string;
  focus: string | null;
  status: AgentRun["status"];
  created_at: string;
}

export interface Comparison extends ComparisonSummary {
  workspace_id: string;
  papers: { id: string; title: string; year: number | null; entries: ProfileEntry[] }[];
  points: {
    kind: "agree" | "differ";
    text: string;
    entries: { paper_id: string; entry: number }[];
  }[];
  removed: number;
  model: string | null;
  work: AgentRun | null;
}

export interface Overview {
  waiting: {
    kind: "target" | "plan" | "run" | "change";
    id: string;
    title: string;
    paper_title: string;
    since: string;
  }[];
  papers: {
    id: string;
    title: string;
    status: PaperStatus;
    workspace_id: string;
    workspace_name: string;
    created_at: string;
  }[];
}

export interface AgentUsage {
  agents: {
    agent: string;
    runs: number;
    done: number;
    failed: number;
    steps: number;
    refused: number;
    seconds: number;
    tokens: number | null;
  }[];
  decisions: {
    plans_approved: number;
    plans_rejected: number;
    runs_approved: number;
    changes_approved: number;
  };
}

/** What the critic wants to try next. */
export interface ProposedChange {
  content_hash: string;
  kind: "code" | "setting";
  title: string;
  instruction: string;
  because: string;
  code: { file: string; text: string }[];
  facts: string[];
  evidence: Citation[];
  setting: string | null;
  value: string | null;
  old_value: string | null;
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
  steps: AgentStep[];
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
  limits: Limits;
  risks: string[];
}

/** A place where the paper gives another value for a setting than the plan does. */
export interface Mention {
  values: number[];
  quote: string;
  page: number;
  chunk_id: string;
}

export interface Plan extends PlanSummary {
  model: string | null;
  results: ReportedResult[];
  evidence: Evidence[];
  draft: ExperimentSpec | null;
  spec: ExperimentSpec | null;
  content_hash: string | null;
  suggestions: Record<string, { value: FieldValue; rationale: string }>;
  mentions: Record<string, Mention[]>;
  blockers: string[];
  steps: AgentStep[];
  approvals: { decision: "approved" | "rejected"; content_hash: string; created_at: string }[];
}

export interface Dataset {
  id: string;
  name: string;
  catalog_key: string | null;
  status: "downloading" | "ready" | "failed";
  error: string | null;
  files: { name: string; size: number; sha256: string; rows: number }[];
}

/** A dataset that can be downloaded, once the user asks for it. */
export interface CatalogDataset {
  key: string;
  name: string;
  description: string;
  terms: string;
  source: string;
  files: { name: string; size: number }[];
}

export type ProjectStatus = "writing" | "checking" | "review" | "failed";
export type RunStatus =
  | "queued"
  | "running"
  | "completed"
  | "failed"
  | "timed_out"
  | "out_of_memory"
  | "cancelled";

export interface Limits {
  cpus: number;
  memory_mb: number;
  timeout_seconds: number;
}

export interface ProjectSummary {
  id: string;
  plan_id: string;
  status: ProjectStatus;
  error: string | null;
  /** The plan was changed since, so this code can no longer be run. */
  outdated: boolean;
  created_at: string;
}

export type Verdict = "reproduced" | "partially_reproduced" | "not_reproduced" | "inconclusive";

export interface RunSummary {
  id: string;
  status: RunStatus;
  /** Set by fixed rules once the run has ended. */
  verdict: Verdict | null;
  error: string | null;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
}

/** A line of the code. The name is that of the function there. */
export interface Place {
  file: string;
  line: number;
  name: string | null;
}

interface ChecklistItem {
  text: string;
  value: FieldValue | null;
  assumed: boolean;
  places: Place[];
}

export interface Project extends ProjectSummary {
  name: string;
  paper_id: string;
  model: string | null;
  files: Record<string, string>;
  editable: string[];
  choices: string[];
  checklist: { steps: ChecklistItem[]; settings: ChecklistItem[] };
  check: {
    passed: boolean;
    problem: string | null;
    log: string;
    estimated_seconds: number | null;
  } | null;
  repairs_left: number;
  steps: AgentStep[];
  /** Set if this code started from an earlier run, with a change of the critic. */
  change: {
    run_id: string | null;
    measured: number;
    kind: "code" | "setting";
    title: string;
    because: string;
    applied: boolean;
    diff: string;
  } | null;
  content_hash: string;
  /** Files that contain the number they are supposed to measure. */
  mentions_result: string[];
  dataset: Dataset;
  limits: Limits;
  max_limits: Limits;
  runs: RunSummary[];
}

export interface Run extends RunSummary {
  name: string;
  project_id: string | null;
  plan_id: string | null;
  paper_id: string | null;
  cancel_requested: boolean;
  exit_code: number | null;
  code_hash: string;
  approved_hash: string | null;
  config: Record<string, unknown>;
  limits: Limits;
  data: { id: string; name: string; content_hash: string; files: Dataset["files"] } | null;
  environment: Record<string, unknown> | null;
  target: { metric: string; unit: string; reported_value: number } | null;
  metrics: { name: string; value: number; unit: string; split: string }[];
  artifacts: { name: string; size: number; sha256: string }[];
  /** The run whose checkpoint this one started from, and how long that had taken. */
  resumed: { run_id: string | null; seconds: number } | null;
  /** What an approval to continue this run has to name. None if it cannot be continued. */
  resume_hash: string | null;
}

export interface UsagePoint {
  seconds: number;
  cpus: number;
  memory_mb: number;
}

export interface RecentRun {
  id: string;
  name: string;
  status: RunStatus;
  verdict: Verdict | null;
  paper_title: string | null;
  created_at: string;
  comparison: {
    metric: string;
    unit: string;
    reported_value: number;
    measured_value: number | null;
    tolerance: number;
  } | null;
}

export interface ReportSetting {
  path: string;
  label: string;
  value: FieldValue;
  provenance: "reported" | "assumed" | "unknown";
  rationale: string | null;
  evidence: Evidence[];
}

/** One part of the question whether the run may be compared with the paper. */
export interface Condition {
  name: string;
  fit: "same" | "unconfirmed" | "changed" | "differs";
  paper: string | null;
  run: string;
  note: string;
}

export interface Report {
  name: string;
  paper_id: string;
  paper_title: string | null;
  paper_source: string | null;
  verdict: Verdict;
  reasons: string[];
  metric: string;
  unit: string;
  reported_value: number;
  evidence: Evidence[];
  measured_value: number | null;
  difference: number | null;
  relative_difference: number | null;
  tolerance: number;
  planned_tolerance: number;
  settings: ReportSetting[];
  /** Missing in reports from before this check. */
  conditions?: Condition[];
  unread_settings: string[];
  choices: string[];
  limitations: string[];
  started_at: string | null;
  finished_at: string | null;
  model: string | null;
  edited_files: string[];
  code_hash: string;
  data: Run["data"];
  limits: Limits;
  environment: Record<string, unknown> | null;
}

export interface OtherRun {
  id: string;
  status: RunStatus;
  verdict: Verdict | null;
  measured_value: number | null;
  created_at: string;
}

export interface RunReport {
  run_id: string;
  project_id: string;
  plan_id: string;
  report: Report;
  explanation: {
    model: string;
    reasons: { text: string; facts: string[]; check: string }[];
    removed: number;
    change: ProposedChange | null;
    refused: string | null;
    steps: AgentStep[];
  } | null;
  /** The critic's latest work. */
  review: AgentRun | null;
  /** The code that was made with the critic's change. */
  improved_by: string | null;
  other_runs: OtherRun[];
}

export interface Evaluation {
  id: string;
  title: string;
  question: string;
  headline: string;
  label: string;
  date: string;
  complete: boolean;
  by_script: boolean;
  command: string | null;
  method: string;
  columns: string[];
  rows: string[][];
  notes: string[];
}

/** The online demo has no server: it shows recorded answers of the API (scripts/export_demo.py). */
export const DEMO = import.meta.env.MODE === "demo";
/** Sent to the window when the API no longer knows who is asking. */
export const SIGNED_OUT = "reprova-signed-out";
const demoFile = (path: string) => `${import.meta.env.BASE_URL}demo${path}`;

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  if (DEMO && init) throw new Error("This online demo is read-only.");
  const response = await fetch(DEMO ? demoFile(`${path}.json`) : `/api${path}`, init);
  if (!response.ok) {
    // Of these two, 401 can also mean a wrong password.
    if (response.status === 401 && !/^\/(account|session)/.test(path)) {
      window.dispatchEvent(new Event(SIGNED_OUT));
    }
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

export const getAccount = () => request<Account>("/account");
/** The first one is signed in at once. Later ones are added for someone else. */
export const addAccount = (name: string, password: string) =>
  request<Account>("/account", postJson({ name, password }));
export const signIn = (name: string, password: string) =>
  request<Account>("/session", postJson({ name, password }));
export const signOut = () => request<void>("/session", { method: "DELETE" });
export const changePassword = (old: string, next: string) =>
  request<void>("/account/password", { ...postJson({ old, new: next }), method: "PUT" });

export const listWorkspaces = () => request<WorkspaceSummary[]>("/workspaces");
export const getWorkspace = (id: string) => request<Workspace>(`/workspaces/${id}`);
export const createWorkspace = (name: string) =>
  request<Workspace>("/workspaces", postJson({ name }));
export const renameWorkspace = (id: string, name: string) =>
  request<Workspace>(`/workspaces/${id}`, { ...postJson({ name }), method: "PATCH" });
export const deleteWorkspace = (id: string) =>
  request<void>(`/workspaces/${id}`, { method: "DELETE" });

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
export const getRelated = (id: string) => request<Related>(`/papers/${id}/related`);
export const findRelated = (id: string, words: string) =>
  request<Related>(`/papers/${id}/related`, postJson({ words }));
export const getPaperContent = (id: string) => request<PaperContent>(`/papers/${id}/content`);
export const retryPaper = (id: string) => request<Paper>(`/papers/${id}/retry`, { method: "POST" });
export const deletePaper = (id: string) => request<void>(`/papers/${id}`, { method: "DELETE" });
/** The demo loads the PDF from arXiv, because the paper's licence does not allow a copy. */
export const paperFileUrl = (paper: Paper) =>
  DEMO && paper.source_url
    ? paper.source_url.replace("/abs/", "/pdf/")
    : `/api/papers/${paper.id}/file`;

export const getChatSettings = () => request<ChatSettings>("/chat/settings");
export const listConversations = (paperId: string) =>
  request<Conversation[]>(`/papers/${paperId}/conversations`);
export const getConversation = (id: string) => request<Exchange[]>(`/conversations/${id}`);
export const deleteConversation = (id: string) =>
  request<void>(`/conversations/${id}`, { method: "DELETE" });
export const askQuestion = (paperId: string, question: string, conversationId: string | null) =>
  request<AgentRun>(
    `/papers/${paperId}/questions`,
    postJson({ question, conversation_id: conversationId }),
  );

export const listOpenQuestions = (paperId: string) =>
  request<AgentRun[]>(`/papers/${paperId}/questions`);

export const getAgentRun = (id: string) => request<AgentRun>(`/agent-runs/${id}`);
export const deleteAgentRun = (id: string) =>
  request<void>(`/agent-runs/${id}`, { method: "DELETE" });
export const listGoals = (workspaceId: string) =>
  request<Goal[]>(`/workspaces/${workspaceId}/goals`);
export const setGoal = (workspaceId: string, goal: string) =>
  request<Goal>(`/workspaces/${workspaceId}/goals`, postJson({ goal }));

export const getAnalysis = (paperId: string) => request<Analysis>(`/papers/${paperId}/analysis`);
export const analysePaper = (paperId: string) =>
  request<AgentRun>(`/papers/${paperId}/analysis`, { method: "POST" });
export const listComparisons = (workspaceId: string) =>
  request<ComparisonSummary[]>(`/workspaces/${workspaceId}/comparisons`);
export const comparePapers = (workspaceId: string, paperIds: string[], focus: string) =>
  request<Comparison>(
    `/workspaces/${workspaceId}/comparisons`,
    postJson({ paper_ids: paperIds, focus: focus || null }),
  );
export const getComparison = (id: string) => request<Comparison>(`/comparisons/${id}`);
export const deleteComparison = (id: string) =>
  request<void>(`/comparisons/${id}`, { method: "DELETE" });
export const setTags = (paperId: string, tags: string[]) =>
  request<Paper>(`/papers/${paperId}`, { ...postJson({ tags }), method: "PATCH" });
export const searchPassages = (workspaceId: string, words: string) => {
  if (DEMO) throw new Error("This online demo is read-only.");
  return request<FoundPassage[]>(
    `/workspaces/${workspaceId}/passages?q=${encodeURIComponent(words)}`,
  );
};
export const getOverview = () => request<Overview>("/overview");
export const getAgentUsage = () => request<AgentUsage>("/agent-usage");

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

export const listDatasets = () => request<Dataset[]>("/datasets");
export const listCatalog = () => request<CatalogDataset[]>("/datasets/catalog");
export const downloadDataset = (key: string) =>
  request<Dataset>(`/datasets/catalog/${key}`, { method: "POST" });
export const uploadDataset = (name: string, files: File[]) => {
  const body = new FormData();
  body.append("name", name);
  for (const file of files) body.append("files", file);
  return request<Dataset>("/datasets", { method: "POST", body });
};
export const deleteDataset = (id: string) =>
  request<void>(`/datasets/${id}`, { method: "DELETE" });

export const listProjects = (planId: string) =>
  request<ProjectSummary[]>(`/plans/${planId}/projects`);
export const generateProject = (planId: string, datasetId: string) =>
  request<Project>(`/plans/${planId}/generate-project`, postJson({ dataset_id: datasetId }));
export const getProject = (id: string) => request<Project>(`/projects/${id}`);
export const editProject = (id: string, contentHash: string, files: Record<string, string>) =>
  request<Project>(`/projects/${id}`, {
    ...postJson({ content_hash: contentHash, files }),
    method: "PATCH",
  });
export const retryProject = (id: string) =>
  request<Project>(`/projects/${id}/retry`, { method: "POST" });
export const deleteProject = (id: string) =>
  request<void>(`/projects/${id}`, { method: "DELETE" });
/** Approves one run of exactly the code and data that this hash stands for. */
export const approveRun = (projectId: string, contentHash: string, limits: Limits) =>
  request<RunSummary>(
    `/projects/${projectId}/runs`,
    postJson({ content_hash: contentHash, limits }),
  );

export const getRun = (id: string) => request<Run>(`/runs/${id}`);
export const getRunLog = async (id: string, offset: number) => {
  type Part = { text: string; offset: number };
  if (!DEMO) return request<Part>(`/runs/${id}/log?offset=${offset}`);
  return offset ? { text: "", offset } : request<Part>(`/runs/${id}/log`);
};
/** What the container used, without the first `after` measurements. */
export const getRunUsage = async (id: string, after: number) =>
  DEMO && after
    ? []
    : request<UsagePoint[]>(`/runs/${id}/usage${DEMO ? "" : `?after=${after}`}`);
/** Approves going on from exactly the checkpoint that this hash stands for. */
export const resumeRun = (id: string, contentHash: string) =>
  request<RunSummary>(`/runs/${id}/resume`, postJson({ content_hash: contentHash }));
export const cancelRun = (id: string) => request<Run>(`/runs/${id}/cancel`, { method: "POST" });
export const deleteRun = (id: string) => request<void>(`/runs/${id}`, { method: "DELETE" });
export const runFileUrl = (id: string, name: string) => {
  const path = `/runs/${id}/files/${encodeURIComponent(name)}`;
  return DEMO ? demoFile(path) : `/api${path}`;
};

export const listRecentRuns = () => request<RecentRun[]>("/runs");
export const getReport = (id: string) => request<RunReport>(`/runs/${id}/report`);
export const reviewRun = (id: string) =>
  request<RunReport>(`/runs/${id}/review`, { method: "POST" });
/** Approves the critic's change. The coding agent makes it in a copy of the code. */
export const approveChange = (id: string, contentHash: string) =>
  request<Project>(`/runs/${id}/change`, postJson({ content_hash: contentHash }));
export const reportFileUrl = (id: string) =>
  DEMO ? demoFile(`/runs/${id}/report.md`) : `/api/runs/${id}/report.md`;
export const getEvaluations = () => request<{ sections: Evaluation[] }>("/evaluations");

export const isWorking = (work: Pick<AgentRun, "status">) =>
  work.status === "queued" || work.status === "running";
export const isBuilding = (project: ProjectSummary) =>
  project.status === "writing" || project.status === "checking";
export const isActive = (run: { status: RunStatus }) => run.status === "queued" || run.status === "running";

export const isPlanning = (plan: PlanSummary) =>
  plan.status === "finding" || plan.status === "drafting";
export const isProcessing = (paper: Paper) =>
  paper.status !== "ready" && paper.status !== "failed";
export const paperName = (paper: Paper) =>
  paper.title ?? paper.file_name ?? paper.source_url ?? "Untitled paper";
