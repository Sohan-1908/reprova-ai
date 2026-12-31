import type { Place, Project } from "./api";
import { show } from "./PlanField";
import { Card } from "./ui";

type Item = Project["checklist"]["steps"][number];

function Places({ item, onOpen }: { item: Item; onOpen: ((place: Place) => void) | null }) {
  if (!item.places.length)
    return <span className="font-medium text-warn">No place in the code was found</span>;
  return (
    <ul className="flex flex-wrap gap-x-4 gap-y-1">
      {item.places.map((place) => (
        <li key={`${place.file} ${place.line}`}>
          <button
            type="button"
            disabled={!onOpen}
            onClick={() => onOpen?.(place)}
            className="break-all text-left text-accent hover:underline disabled:opacity-50"
          >
            {place.name ? `${place.name}, ` : ""}
            {place.file} line {place.line}
          </button>
        </li>
      ))}
    </ul>
  );
}

/** Each step and setting of the approved plan, with the lines that deal with it. */
export function Checklist({
  checklist,
  onOpen,
}: {
  checklist: Project["checklist"];
  onOpen: ((place: Place) => void) | null;
}) {
  if (!checklist.steps.length && !checklist.settings.length) return null;
  const linked = checklist.steps.some((item) => item.places.length > 0);
  return (
    <Card
      title="From the plan to the code"
      note="The AI names the function for each step, and settings are found by their name. This shows where to look, not that the code there is right."
    >
      {!linked && checklist.steps.length > 0 && (
        <p className="border-b border-line px-4 py-2.5 text-sm text-warn">
          The AI named no functions for the steps of this plan, so look for them in data.py and
          model.py yourself.
        </p>
      )}
      <ol className="divide-y divide-line text-sm">
        {checklist.steps.map((item, index) => (
          <li key={index} className="gap-4 px-4 py-2.5 sm:flex">
            <p className="min-w-0 flex-1 break-words">
              {index + 1}. {item.text}
            </p>
            {linked && (
              <div className="mt-1 sm:mt-0 sm:w-72 sm:shrink-0">
                <Places item={item} onOpen={onOpen} />
              </div>
            )}
          </li>
        ))}
      </ol>
      {checklist.settings.length > 0 && (
        <ul className="divide-y divide-line border-t border-line text-sm">
          {checklist.settings.map((item) => (
            <li key={item.text} className="gap-4 px-4 py-2.5 sm:flex">
              <p className="min-w-0 flex-1 break-words">
                <span className="inline-block first-letter:uppercase">{item.text}</span>:{" "}
                {show(item.value)}
                {item.assumed && <span className="text-assume"> (assumed)</span>}
              </p>
              <div className="mt-1 sm:mt-0 sm:w-72 sm:shrink-0">
                <Places item={item} onOpen={onOpen} />
              </div>
            </li>
          ))}
        </ul>
      )}
    </Card>
  );
}
