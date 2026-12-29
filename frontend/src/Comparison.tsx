import { useState } from "react";

import type { OtherRun, Report } from "./api";
import { points, round, roundGap } from "./ui";

/** A label centred on its mark, but kept inside the chart near the edges. */
function anchor(percent: number) {
  const shift = percent < 20 ? 0 : percent > 80 ? 100 : 50;
  return { left: `${percent}%`, transform: `translateX(-${shift}%)` };
}

/** Round values for an axis that covers the range with about four steps. */
export function ticks(low: number, high: number) {
  const rough = (high - low) / 4;
  const power = 10 ** Math.floor(Math.log10(rough));
  const step = [1, 2, 5, 10].map((n) => n * power).find((n) => n >= rough) ?? rough;
  const found = [];
  for (let i = Math.ceil(low / step); i * step <= high; i++) found.push(Number((i * step).toPrecision(12)));
  return found;
}

/** Where the runs lie around the value in the paper and the tolerance fixed for it. */
export function Comparison({ report, others }: { report: Report; others: OtherRun[] }) {
  const [active, setActive] = useState<string | null>(null);
  const { reported_value: paper, tolerance, unit } = report;
  const lanes = [
    { name: "This run", values: [report.measured_value], color: "bg-[#257de0]" },
    { name: "Other runs", values: others.map((run) => run.measured_value), color: "bg-slate-500" },
  ].map((lane) => ({ ...lane, values: lane.values.filter((value) => value !== null) }));
  const all = [paper - tolerance, paper + tolerance, ...lanes.flatMap((lane) => lane.values)];
  const spread = Math.max(...all) - Math.min(...all) || Math.abs(paper) * 0.01 || 1;
  const low = Math.min(...all) - spread * 0.15;
  const high = Math.max(...all) + spread * 0.15;
  const at = (value: number) => (100 * (value - low)) / (high - low);

  return (
    <figure className="p-4 [print-color-adjust:exact]">
      <figcaption className="text-sm text-slate-700">
        {report.metric} in {unit}. The shaded area is the tolerance around the paper's value.
      </figcaption>
      <div className="mt-3 flex">
        <div className="w-20 shrink-0 pt-6 text-sm text-slate-700">
          {lanes.map(
            (lane) =>
              lane.values.length > 0 && (
                <div key={lane.name} className="flex h-10 items-center">
                  {lane.name}
                </div>
              ),
          )}
        </div>
        <div className="relative min-w-0 flex-1 pt-6">
          <span className="absolute top-0 whitespace-nowrap text-sm" style={anchor(at(paper))}>
            Paper: {round(paper)}
          </span>
          <div className="relative border-b border-slate-300">
            <div
              className="absolute inset-y-0 bg-slate-200"
              style={{ left: `${at(paper - tolerance)}%`, right: `${100 - at(paper + tolerance)}%` }}
            />
            <div
              className="absolute inset-y-0 border-l-2 border-dashed border-slate-600"
              style={{ left: `calc(${at(paper)}% - 1px)` }}
            />
            {lanes.map(
              (lane) =>
                lane.values.length > 0 && (
                  <div key={lane.name} className="relative h-10">
                    {lane.values.map((value, index) => {
                      const id = `${lane.name} ${index}`;
                      return (
                        <button
                          key={id}
                          type="button"
                          aria-label={`${lane.name}: ${round(value)} ${unit}`}
                          onMouseEnter={() => setActive(id)}
                          onMouseLeave={() => setActive(null)}
                          onFocus={() => setActive(id)}
                          onBlur={() => setActive(null)}
                          className="absolute top-1/2 flex size-7 -translate-x-1/2 -translate-y-1/2 cursor-default items-center justify-center"
                          style={{ left: `${at(value)}%` }}
                        >
                          <span className={`size-3 rounded-full ring-2 ring-white ${lane.color}`} />
                        </button>
                      );
                    })}
                    {lane.values.map(
                      (value, index) =>
                        active === `${lane.name} ${index}` && (
                          <span
                            key={index}
                            role="status"
                            className="pointer-events-none absolute top-9 z-10 whitespace-nowrap rounded bg-slate-900 px-2 py-1 text-sm text-white"
                            style={anchor(at(value))}
                          >
                            {round(value)} {unit}, {value >= paper ? "+" : "−"}
                            {roundGap(value - paper)} {points(unit)} from the paper
                          </span>
                        ),
                    )}
                  </div>
                ),
            )}
          </div>
          <div className="relative h-6 text-xs tabular-nums text-slate-600">
            {ticks(low, high).map((tick) => (
              <span
                key={tick}
                className="absolute top-1 -translate-x-1/2"
                style={{ left: `${at(tick)}%` }}
              >
                {tick}
              </span>
            ))}
          </div>
        </div>
      </div>
    </figure>
  );
}
