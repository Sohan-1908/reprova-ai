import { useQuery } from "@tanstack/react-query";

import { getEvaluations, type Evaluation } from "./api";

function Section({ section }: { section: Evaluation }) {
  return (
    <section className="mt-6 rounded-md border border-slate-200 bg-white p-4">
      <div className="flex flex-wrap items-baseline gap-x-3">
        <h2 className="text-lg font-semibold">{section.title}</h2>
        {!section.complete && (
          <span className="rounded-full bg-amber-100 px-2.5 py-0.5 text-sm font-medium text-amber-900">
            Incomplete
          </span>
        )}
      </div>
      <p className="text-slate-700">{section.question}</p>
      <p className="mt-3">
        <span className="text-3xl font-semibold">{section.headline}</span> {section.label}
      </p>
      <div className="mt-3 overflow-x-auto" tabIndex={0} role="group" aria-label={section.title}>
        <table className="w-full text-left tabular-nums">
          <thead>
            <tr className="border-b border-slate-300 text-sm text-slate-600">
              {section.columns.map((column) => (
                <th key={column} className="py-1 pr-4 font-medium">
                  {column}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {section.rows.map((row) => (
              <tr key={row.join()} className="border-b border-slate-200">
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
      <p className="text-sm text-slate-700">{section.method}</p>
      <h3 className="mt-3 text-sm font-semibold">What to keep in mind</h3>
      <ul className="list-disc space-y-1 pl-5 text-sm text-slate-700">
        {section.notes.map((note) => (
          <li key={note}>{note}</li>
        ))}
      </ul>
      <p className="mt-3 break-words text-sm text-slate-600">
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
    <main className="mx-auto w-full max-w-4xl px-6 py-8">
      <h1 className="text-xl font-semibold">Evaluation</h1>
      <p className="mt-1 text-slate-700">
        How well Reprova itself works, measured on real papers. The test sets are small, so read
        the numbers as a first check, not as proof.
      </p>
      {query.isPending && <p className="mt-6 text-slate-600">Loading…</p>}
      {query.isError && (
        <p role="alert" className="mt-6 text-red-700">
          Could not load the scores. {query.error.message}
        </p>
      )}
      {query.data?.sections.map((section) => (
        <Section key={section.id} section={section} />
      ))}
    </main>
  );
}
