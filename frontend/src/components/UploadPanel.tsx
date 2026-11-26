import { useState } from "react";
import { api, errorText } from "../api";
import { labelFor } from "../format";
import type { Dataset, Health } from "../types";

interface Props {
  health: Health;
  samples: string[];
  onLoaded: (dataset: Dataset) => void;
}

function privacyNote(health: Health): string {
  const providers = health.llm.map((l) => l.provider);
  if (providers.length === 0) return "No language model is configured on the server, so questions will fail until one is added.";
  if (providers.every((p) => p === "ollama")) return "Questions are answered by a model running on the server (Ollama).";
  const sent = health.send_sample_data
    ? "Column names, example values and query results"
    : "Column names and types (no data values)";
  return `${sent} are sent to a third-party AI service (${providers.filter((p) => p !== "ollama").join(", ")}).`;
}

export default function UploadPanel({ health, samples, onLoaded }: Props) {
  const [busy, setBusy] = useState("");
  const [problem, setProblem] = useState("");
  const [dragging, setDragging] = useState(false);

  async function load(label: string, request: () => Promise<Dataset>) {
    setBusy(label);
    setProblem("");
    try {
      onLoaded(await request());
    } catch (error) {
      setProblem(errorText(error));
    } finally {
      setBusy("");
    }
  }

  function upload(file: File | undefined) {
    if (!file || busy) return;
    if (file.size > health.max_upload_mb * 1024 * 1024) {
      setProblem(`That file is larger than the ${health.max_upload_mb} MB limit.`);
      return;
    }
    load(file.name, () => api.upload(file));
  }

  return (
    <div className="mx-auto max-w-2xl space-y-4">
      <div>
        <h1 className="text-2xl font-semibold">Chat with your data</h1>
        <p className="mt-1 text-muted">
          Upload a spreadsheet, ask a question in plain English, and get an answer with a chart and the SQL behind it.
        </p>
      </div>

      <label
        className={`card flex cursor-pointer flex-col items-center gap-2 border-2 border-dashed py-12 text-center focus-within:border-accent ${dragging ? "border-accent bg-hover" : ""}`}
        onDragOver={(e) => {
          e.preventDefault();
          setDragging(true);
        }}
        onDragLeave={() => setDragging(false)}
        onDrop={(e) => {
          e.preventDefault();
          setDragging(false);
          upload(e.dataTransfer.files[0]);
        }}
      >
        <span className="btn-primary">{busy ? "Uploading and cleaning…" : "Choose a file"}</span>
        <span className="text-sm text-muted">
          {busy ? busy : `or drop it here · CSV, TSV or XLSX · up to ${health.max_upload_mb} MB`}
        </span>
        <input
          type="file"
          className="sr-only"
          accept=".csv,.tsv,.txt,.xlsx"
          disabled={!!busy}
          onChange={(e) => {
            upload(e.target.files?.[0]);
            e.target.value = "";
          }}
        />
      </label>

      {problem && (
        <p role="alert" className="text-sm text-critical">
          ⚠ {problem}
        </p>
      )}

      {samples.length > 0 && (
        <div>
          <h2 className="mb-2 text-sm font-semibold">No file handy? Try sample data</h2>
          <div className="flex flex-wrap gap-2">
            {samples.map((name) => (
              <button
                key={name}
                className="btn"
                disabled={!!busy}
                onClick={() => load(labelFor(name), () => api.loadSample(name))}
              >
                {labelFor(name)}
              </button>
            ))}
          </div>
        </div>
      )}

      <div role="note" className="rounded-lg border-l-4 border-warning bg-hover px-3 py-2 text-sm">
        <strong>⚠ Do not upload sensitive data.</strong> This demo has no login, so anyone who can open it can see
        uploaded datasets. {privacyNote(health)}
      </div>
    </div>
  );
}
