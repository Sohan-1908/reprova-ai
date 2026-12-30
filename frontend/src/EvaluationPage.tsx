import { useQuery } from "@tanstack/react-query";

import { getEvaluations, type Evaluation } from "./api";
import { Badge, PageHead, panel } from "./ui";

function Section({ section }: { section: Evaluation }) {
  return (
    <section id={section.id} className={`mt-8 scroll-mt-6 p-5 sm:p-6 ${panel}`}>
      <div className="flex flex-wrap items-baseline gap-x-3">
        <h2 className="text-lg font-semibold">{section.title}</h2>
        {!section.complete && (
          <Badge label="Incomplete" tone="warn" />
        )}
      </div>
      <p className="text-soft">{section.question}</p>
      <p className="mt-3">
        <span className="text-4xl font-semibold tracking-tight">{section.headline}</span>{" "}
        <span className="ml-1">{section.label}</span>
      </p>
      <div className="mt-3 overflow-x-auto" tabIndex={0} role="group" aria-label={section.title}>
        <table className="w-full text-left">
          <thead>
            <tr className="border-b border-line text-sm text-muted">
              {section.columns.map((column) => (
                <th key={column} className="py-1 pr-4 font-medium">
                  {column}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {section.rows.map((row) => (
              <tr key={row.join()} className="border-b border-line">
                {row.map((cell, index) => (
                  <td key={index} className="py-1 pr-4">
                    {cell}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <h3 className="mt-4 text-sm font-semibold">How it was measured</h3>
      <p className="text-sm text-soft">{section.method}</p>
      <h3 className="mt-3 text-sm font-semibold">What to keep in mind</h3>
      <ul className="list-disc space-y-1 pl-5 text-sm text-soft">
        {section.notes.map((note) => (
          <li key={note}>{note}</li>
        ))}
      </ul>
      <p className="mt-3 break-words text-sm text-muted">
        Measured on {section.date}. {section.by_script ? "Written by the script" : "Copied by hand"}
        {section.command && (
          <>
            {section.by_script ? ": " : " from: "}
            <code className="break-all text-xs">{section.command}</code>
          </>
        )}
      </p>
    </section>
  );
}

export function EvaluationPage() {
  const query = useQuery({ queryKey: ["evaluations"], queryFn: getEvaluations });
  return (
    <main className="mx-auto w-full max-w-5xl flex-1 px-4 pb-20 pt-6 sm:px-6">
      <PageHead
        title="How well Reprova itself works"
        note="Measured on real papers. The test sets are small, so read the numbers as a first check, not as proof."
      />
      {query.data && (
        <ul className={`mt-8 grid divide-line max-sm:divide-y sm:grid-cols-5 sm:divide-x ${panel}`}>
          {query.data.sections.map((section) => (
            <li key={section.id}>
              <a href={`#${section.id}`} className="block h-full px-4 py-3 hover:text-accent">
                <span className="block text-sm text-muted">
                  {section.title}
                  {!section.complete && ", incomplete"}
                </span>
                <span className="text-xl font-semibold tracking-tight">{section.headline}</span>
              </a>
            </li>
          ))}
        </ul>
      )}
      {query.isPending && <p className="mt-6 text-muted">Loading…</p>}
      {query.isError && (
        <p role="alert" className="mt-6 text-bad">
          Could not load the scores. {query.error.message}
        </p>
      )}
      {query.data?.sections.map((section) => (
        <Section key={section.id} section={section} />
      ))}
    </main>
  );
}
