import type { AgentStep } from "./api";

const AGENTS: Record<string, string> = {
  supervisor: "Supervisor",
  research: "Research agent",
  analyst: "Analyst",
  comparer: "Comparison",
  planner: "Planning agent",
  coder: "Coding agent",
  critic: "Critic",
};

/** What a tool does in words, and which of its inputs to show. */
const TOOLS: Record<string, [string, string?]> = {
  ask_paper: ["Ask the research agent", "question"],
  ask_library: ["Ask all papers", "question"],
  analyse_paper: ["Send a paper to the analyst"],
  compare_papers: ["Compare papers", "focus"],
  find_related: ["Look for related papers on arXiv", "words"],
  search_library: ["Search the papers", "query"],
  take_notes: ["Take notes"],
  profile_paper: ["Have the analyst read", "paper"],
  find_differences: ["Look for what they share and differ in"],
  plan_reproduction: ["Start a reproduction plan", "result"],
  review_run: ["Send a run to the critic"],
  finish: ["Finish"],
  search_paper: ["Search the paper", "query"],
  read_section: ["Read a section", "heading"],
  read_table: ["Read table", "number"],
  answer: ["Answer"],
  read_code: ["Read the code", "file"],
  read_log: ["Read the log"],
  conclude: ["Conclude"],
  find_results: ["Find the reported result"],
  extract_settings: ["Collect the settings"],
  draft_plan: ["Draft the plan"],
  write_code: ["Write the code"],
  write_tests: ["Write tests"],
  run_tests: ["Test it in the sandbox"],
  change_code: ["Make the approved change"],
  change_setting: ["Change a setting"],
  repair_code: ["Repair the code"],
};

export const agentName = (agent: string) => AGENTS[agent] ?? agent;

function Step({ step, nested, live }: { step: AgentStep; nested: boolean; live: boolean }) {
  const [words, detail] = TOOLS[step.tool] ?? [step.tool.replaceAll("_", " ")];
  const shown = detail ? step.input[detail] || undefined : undefined;
  const refused = step.outcome?.startsWith("Refused") || step.outcome?.startsWith("Not accepted");
  return (
    <li className={`relative border-l border-line-strong pb-3 pl-4 last:pb-0 ${nested ? "ml-5" : ""}`}>
      <span
        aria-hidden
        className={`absolute -left-[4.5px] top-1.5 size-2 rounded-full ${
          step.outcome === null
            ? "bg-info motion-safe:animate-pulse"
            : refused
              ? "bg-warn"
              : "bg-line-strong"
        }`}
      />
      <p className="break-words">
        <span className="font-medium">{words}</span>
        {shown !== undefined && <span className="text-soft">: {String(shown)}</span>}
      </p>
      {step.why && <p className="break-words text-muted">{step.why}</p>}
      {step.outcome !== null ? (
        <p className={`break-words ${refused ? "text-warn" : "text-soft"}`}>→ {step.outcome}</p>
      ) : (
        live && <p className="text-info">Working…</p>
      )}
    </li>
  );
}

/** What an agent did and why, step by step. Open while it works, folded once it is done. */
export function Steps({ steps, live = false }: { steps: AgentStep[]; live?: boolean }) {
  if (!steps.length)
    return live ? <p className="text-sm text-muted">Deciding on the first step…</p> : null;
  const first = steps[0]!.agent;
  const thinking = live && steps.at(-1)!.outcome !== null;
  const list = (
    <ol className="mt-2 text-sm">
      {steps.map((step, index) => {
        const heading = step.agent !== steps[index - 1]?.agent;
        return [
          heading && (
            <li
              key={`agent ${index}`}
              className={`pb-1 text-xs font-semibold text-muted ${step.agent === first ? "" : "ml-5"}`}
            >
              {agentName(step.agent)}
            </li>
          ),
          <Step key={index} step={step} nested={step.agent !== first} live={live} />,
        ];
      })}
      {thinking && (
        <li role="status" className="pl-4 pt-2 text-info">
          Deciding on the next step…
        </li>
      )}
    </ol>
  );
  if (live) return list;
  return (
    <details className="text-sm print:hidden">
      <summary className="w-fit text-muted hover:text-accent">
        {steps.length} {steps.length === 1 ? "step" : "steps"} by the{" "}
        {[...new Set(steps.map((step) => agentName(step.agent).toLowerCase()))].join(" and the ")}
      </summary>
      {list}
    </details>
  );
}
