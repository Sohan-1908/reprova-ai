import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useRef, useState, type FormEvent } from "react";
import { Link, useNavigate } from "react-router";

import {
  deleteDataset,
  downloadDataset,
  generateProject,
  getChatSettings,
  isBuilding,
  listCatalog,
  listDatasets,
  listProjects,
  uploadDataset,
  type Dataset,
} from "./api";
import { smallButton } from "./PlanField";
import { Card, fileSize, input, primary, StatusBadge, when } from "./ui";

const total = (files: { size: number }[]) => files.reduce((sum, file) => sum + file.size, 0);

function describe(dataset: Dataset) {
  if (dataset.status === "downloading") return "Downloading…";
  if (dataset.status === "failed") return dataset.error;
  return dataset.files
    .map((file) => `${file.name}: ${file.rows.toLocaleString()} rows`)
    .join(" · ");
}

function UploadForm({ onUploaded }: { onUploaded: (dataset: Dataset) => void }) {
  const [name, setName] = useState("");
  const [files, setFiles] = useState<File[]>([]);
  const picker = useRef<HTMLInputElement>(null);
  const upload = useMutation({
    mutationFn: () => uploadDataset(name, files),
    onSuccess: (dataset) => {
      setName("");
      setFiles([]);
      if (picker.current) picker.current.value = "";
      onUploaded(dataset);
    },
  });
  function submit(event: FormEvent) {
    event.preventDefault();
    upload.mutate();
  }
  return (
    <details className="p-4 text-sm">
      <summary className="cursor-pointer font-medium">Use your own files</summary>
      <form onSubmit={submit} className="mt-3 flex flex-wrap items-end gap-3">
        <label>
          Name
          <input
            value={name}
            maxLength={200}
            onChange={(event) => setName(event.target.value)}
            className={`mt-1 block ${input}`}
          />
        </label>
        <label>
          Training and test files (.csv, .tsv, .txt or .jsonl)
          <input
            ref={picker}
            type="file"
            multiple
            accept=".csv,.tsv,.txt,.jsonl"
            onChange={(event) => setFiles([...(event.target.files ?? [])])}
            className="mt-1 block py-1.5"
          />
        </label>
        <button
          type="submit"
          disabled={!name.trim() || !files.length || upload.isPending}
          className={`${smallButton} py-1.5`}
        >
          {upload.isPending ? "Adding…" : "Add dataset"}
        </button>
      </form>
      {upload.isError && (
        <p role="alert" className="mt-2 text-red-700">
          {upload.error.message}
        </p>
      )}
    </details>
  );
}

/** Choose the data for an approved plan, start writing code, and list earlier code. */
export function Code({ planId, approved }: { planId: string; approved: boolean }) {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const [picked, setPicked] = useState<string | null>(null);
  const settings = useQuery({ queryKey: ["chat-settings"], queryFn: getChatSettings });
  const catalog = useQuery({ queryKey: ["catalog"], queryFn: listCatalog });
  const datasets = useQuery({
    queryKey: ["datasets"],
    queryFn: listDatasets,
    refetchInterval: (query) =>
      query.state.data?.some((item) => item.status === "downloading") ? 1500 : false,
  });
  const projects = useQuery({
    queryKey: ["projects", planId],
    queryFn: () => listProjects(planId),
    refetchInterval: (query) => (query.state.data?.some(isBuilding) ? 2000 : false),
  });
  const refresh = () => queryClient.invalidateQueries({ queryKey: ["datasets"] });
  const download = useMutation({ mutationFn: downloadDataset, onSettled: refresh });
  const remove = useMutation({ mutationFn: deleteDataset, onSettled: refresh });
  const generate = useMutation({
    mutationFn: (datasetId: string) => generateProject(planId, datasetId),
    onSuccess: (project) => navigate(`/projects/${project.id}`),
  });

  const all = datasets.data ?? [];
  const ready = all.filter((item) => item.status === "ready");
  const chosen = ready.find((item) => item.id === picked) ?? (ready.length === 1 ? ready[0] : null);
  const offered = (catalog.data ?? []).filter(
    (entry) => !all.some((item) => item.catalog_key === entry.key && item.status !== "failed"),
  );
  const error =
    datasets.error ??
    catalog.error ??
    projects.error ??
    download.error ??
    remove.error ??
    generate.error;

  return (
    <>
      {!!projects.data?.length && (
        <Card title="Code written for this plan">
          <ul className="divide-y divide-slate-200">
            {projects.data.map((project) => (
              <li key={project.id} className="flex items-center justify-between gap-3 px-4 py-2">
                <span>
                  <Link
                    to={`/projects/${project.id}`}
                    className="text-indigo-700 hover:underline"
                  >
                    {when(project.created_at)}
                  </Link>
                  {project.outdated && (
                    <span className="ml-2 text-sm text-slate-600">for an earlier plan</span>
                  )}
                </span>
                <StatusBadge status={project.status} />
              </li>
            ))}
          </ul>
        </Card>
      )}
      {approved && (
        <Card
          title="Data for the experiment"
          note="Code runs without internet access, so the data has to be here first. Check that it is the data the plan names."
        >
          <ul className="divide-y divide-slate-200">
            {all.map((dataset) => (
              <li key={dataset.id} className="flex items-start gap-3 p-4">
                <input
                  type="radio"
                  name="dataset"
                  id={dataset.id}
                  disabled={dataset.status !== "ready"}
                  checked={chosen?.id === dataset.id}
                  onChange={() => setPicked(dataset.id)}
                  className="mt-1.5"
                />
                <label htmlFor={dataset.id} className="min-w-0 flex-1">
                  <span className="font-medium">{dataset.name}</span>
                  <span
                    className={`block break-words text-sm ${dataset.status === "failed" ? "text-red-700" : "text-slate-600"}`}
                  >
                    {describe(dataset)}
                  </span>
                </label>
                {dataset.status !== "downloading" && (
                  <button
                    type="button"
                    onClick={() => {
                      if (window.confirm(`Delete the data "${dataset.name}"?`))
                        remove.mutate(dataset.id);
                    }}
                    aria-label={`Delete ${dataset.name}`}
                    className="text-sm text-slate-600 hover:text-red-700 hover:underline"
                  >
                    Delete
                  </button>
                )}
              </li>
            ))}
            {offered.map((entry) => (
              <li key={entry.key} className="flex flex-wrap items-start justify-between gap-3 p-4">
                <div className="min-w-0 flex-1 basis-72">
                  <span className="font-medium">{entry.name}</span>
                  <p className="text-sm text-slate-600">
                    {entry.description} {entry.terms}
                  </p>
                  <p className="break-all text-sm text-slate-600">From {entry.source}</p>
                </div>
                <button
                  type="button"
                  disabled={download.isPending}
                  onClick={() => download.mutate(entry.key)}
                  className={`${smallButton} py-1.5`}
                >
                  Download {entry.name} ({fileSize(total(entry.files))})
                </button>
              </li>
            ))}
            <li>
              <UploadForm
                onUploaded={(dataset) => {
                  setPicked(dataset.id);
                  refresh();
                }}
              />
            </li>
          </ul>
          <div className="border-t border-slate-200 p-4">
            <button
              type="button"
              disabled={!chosen || generate.isPending || settings.data?.ready === false}
              onClick={() => generate.mutate(chosen!.id)}
              className={primary}
            >
              Write the code
            </button>
            <p className="mt-2 text-sm text-slate-600">
              {settings.data?.ready === false
                ? "Add REPROVA_GROQ_API_KEY to .env and restart to write code."
                : `The plan and the first two rows of each file are sent to ${settings.data?.provider ?? "the AI"}. If the code fails its check, the end of its log is sent too. The code is only tested in the sandbox, on a small part of the data.`}
            </p>
          </div>
        </Card>
      )}
      {error && (
        <p role="alert" className="mt-2 text-red-700">
          {error.message}
        </p>
      )}
    </>
  );
}
