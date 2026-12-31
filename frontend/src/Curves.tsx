import { useId, useState, type KeyboardEvent, type PointerEvent } from "react";

import { anchor, ticks } from "./Comparison";
import { round } from "./ui";

export type Point = [x: number, y: number];
/** One value that the code reported, plotted against the first value of its lines. */
export interface Curve {
  x: string;
  name: string;
  points: Point[];
}

const MAX_CURVES = 8;
const MAX_POINTS = 4000;
const LINE = /^\[progress\]((?: [\w./-]{1,40}=\S{1,40})+)\s*$/;

/** Adds what progress.report() printed. The code could print anything, so only numbers count. */
export function readProgress(curves: Curve[], lines: string[]): Curve[] {
  const found = curves.map((curve) => ({ ...curve, points: [...curve.points] }));
  for (const line of lines) {
    const pairs = LINE.exec(line)?.[1]!.trim().split(" ").map((pair) => pair.split("="));
    if (!pairs) continue;
    const [first, ...values] = pairs as [string, string][];
    for (const [name, value] of values) {
      const point: Point = [Number(first![1]), Number(value)];
      if (!point.every(Number.isFinite)) continue;
      let curve = found.find((other) => other.name === name && other.x === first![0]);
      if (!curve) {
        if (found.length === MAX_CURVES) continue;
        found.push((curve = { x: first![0], name, points: [] }));
      }
      if (curve.points.length === MAX_POINTS)
        curve.points = curve.points.filter((_, index) => index % 2 === 0);
      curve.points.push(point);
    }
  }
  return found;
}

/** One line on one axis. Pointer or arrow keys show the values. */
export function LineChart({
  name,
  note,
  points,
  xName,
  range,
}: {
  name: string;
  note: string;
  points: Point[];
  xName: string;
  /** The values to cover in any case, such as from none to the limit. */
  range?: [number, number];
}) {
  const [active, setActive] = useState<number | null>(null);
  const label = useId();
  const xs = points.map(([x]) => x);
  const ys = points.map(([, y]) => y);
  const left = Math.min(...xs);
  const width = Math.max(...xs) - left || 1;
  const lowest = Math.min(...ys, range?.[0] ?? Infinity);
  const highest = Math.max(...ys, range?.[1] ?? -Infinity);
  const spread = highest - lowest || Math.abs(highest) * 0.1 || 1;
  const low = range ? lowest : lowest - spread * 0.08;
  const high = highest + spread * 0.08;
  const atX = (x: number) => (points.length === 1 ? 50 : (100 * (x - left)) / width);
  const atY = (y: number) => (100 * (high - y)) / (high - low);
  const chosen = active === null ? undefined : points[Math.min(active, points.length - 1)];
  const marked = chosen ?? points.at(-1)!;

  function follow(event: PointerEvent<HTMLDivElement>) {
    const box = event.currentTarget.getBoundingClientRect();
    const at = (100 * (event.clientX - box.left)) / box.width;
    let nearest = 0;
    points.forEach(([x], index) => {
      if (Math.abs(atX(x) - at) < Math.abs(atX(points[nearest]![0]) - at)) nearest = index;
    });
    setActive(nearest);
  }
  function step(event: KeyboardEvent) {
    const move = { ArrowLeft: -1, ArrowRight: 1 }[event.key];
    if (!move) return;
    event.preventDefault();
    const from = active ?? points.length - 1;
    setActive(Math.max(0, Math.min(points.length - 1, from + move)));
  }
  return (
    <figure className="min-w-0 p-4">
      <figcaption id={label} className="flex flex-wrap items-baseline justify-between gap-x-3">
        <span className="break-all font-medium">{name}</span>
        <span className="text-sm text-soft">{note}</span>
      </figcaption>
      <div className="mt-3 flex">
        <div className="relative w-12 shrink-0 text-xs tabular-nums text-muted">
          {ticks(low, high).map((tick) => (
            <span
              key={tick}
              className="absolute right-2 -translate-y-1/2"
              style={{ top: `${atY(tick)}%` }}
            >
              {round(tick)}
            </span>
          ))}
        </div>
        <div
          role="group"
          tabIndex={0}
          aria-labelledby={label}
          onPointerMove={follow}
          onPointerLeave={() => setActive(null)}
          onKeyDown={step}
          onBlur={() => setActive(null)}
          className="relative h-32 min-w-0 flex-1"
        >
          <svg
            aria-hidden
            viewBox="0 0 100 100"
            preserveAspectRatio="none"
            className="absolute inset-0 size-full overflow-visible"
          >
            {ticks(low, high).map((tick) => (
              <line
                key={tick}
                x2={100}
                y1={atY(tick)}
                y2={atY(tick)}
                vectorEffect="non-scaling-stroke"
                className="stroke-line"
              />
            ))}
            <polyline
              points={points.map(([x, y]) => `${atX(x)},${atY(y)}`).join(" ")}
              vectorEffect="non-scaling-stroke"
              strokeWidth={2}
              strokeLinejoin="round"
              strokeLinecap="round"
              className="fill-none stroke-mark-run"
            />
          </svg>
          {chosen && (
            <span
              className="absolute inset-y-0 w-px bg-line-strong"
              style={{ left: `${atX(chosen[0])}%` }}
            />
          )}
          <span
            className="absolute size-2.5 -translate-x-1/2 -translate-y-1/2 rounded-full bg-mark-run ring-2 ring-surface"
            style={{ left: `${atX(marked[0])}%`, top: `${atY(marked[1])}%` }}
          />
          {chosen && (
            <span
              role="status"
              className={`pointer-events-none absolute z-10 whitespace-nowrap rounded bg-code px-2 py-1 text-xs text-code-ink ${atY(chosen[1]) < 50 ? "bottom-0" : "-top-3"}`}
              style={anchor(atX(chosen[0]))}
            >
              <strong>{round(chosen[1])}</strong> at {xName} {round(chosen[0])}
            </span>
          )}
        </div>
      </div>
      <div className="ml-12 mt-1 flex justify-between text-xs tabular-nums text-muted">
        {points.length > 1 && <span>{round(left)}</span>}
        <span className="mx-auto">{xName}</span>
        {points.length > 1 && <span>{round(left + width)}</span>}
      </div>
    </figure>
  );
}

const ROWS = 200;

/** The same numbers as text. Long lists are thinned out, and say so. */
export function Numbers({ curves }: { curves: Curve[] }) {
  return (
    <details className="border-t border-line px-4 py-2 text-sm">
      <summary className="w-fit text-muted hover:text-accent">Show the numbers</summary>
      <div className="mt-2 flex flex-wrap gap-x-8 gap-y-4">
        {curves.map((curve) => {
          const every = Math.ceil(curve.points.length / ROWS);
          return (
            <div key={`${curve.x} ${curve.name}`} className="max-h-64 overflow-auto" tabIndex={0}>
              <table className="tabular-nums">
                {every > 1 && <caption className="text-left text-muted">Every {every}th value</caption>}
                <thead className="text-left text-muted">
                  <tr>
                    <th className="pr-4 font-medium">{curve.x}</th>
                    <th className="font-medium">{curve.name}</th>
                  </tr>
                </thead>
                <tbody>
                  {curve.points
                    .filter((_, index) => index % every === 0)
                    .map(([x, y], index) => (
                      <tr key={index}>
                        <td className="pr-4">{round(x)}</td>
                        <td>{round(y)}</td>
                      </tr>
                    ))}
                </tbody>
              </table>
            </div>
          );
        })}
      </div>
    </details>
  );
}
