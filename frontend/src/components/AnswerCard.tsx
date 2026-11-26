import { useState } from "react";
import { api, errorText } from "../api";
import type { Answer } from "../types";
import DataTable from "./DataTable";
import ResultChart from "./ResultChart";

const PROBLEM_TITLES = {
  cannot_answer: "This data cannot answer that",
  blocked: "Blocked for safety",
  error: "No working query",
};

interface Props {
  answer: Answer;
  datasetId: string;
  busy: boolean;
  onRunSql: (sql: string, question: string) => void;
}

export default function AnswerCard({ answer, datasetId, busy, onRunSql }: Props) {
  const { result, chart } = answer;
  const hasChart = !!chart && chart.type !== "table" && !!result?.rows.length;
  const [view, setView] = useState<"chart" | "table">(hasChart ? "chart" : "table");
  const [showSql, setShowSql] = useState(false);
  const [sql, setSql] = useState(answer.sql);
  const [pinned, setPinned] = useState(false);
  const [problem, setProblem] = useState("");

  async function pin() {
    try {
      await api.pin(answer.message_id);
      setPinned(true);
      setProblem("");
    } catch (error) {
      setProblem(errorText(error));
    }
  }

  async function download() {
    try {
      const url = URL.createObjectURL(await api.exportCsv(datasetId, answer.sql));
      const link = document.createElement("a");
      link.href = url;
      link.download = "result.csv";
      link.click();
      URL.revokeObjectURL(url);
      setProblem("");
    } catch (error) {
      setProblem(errorText(error));
    }
  }

  return (
    <article className="card space-y-3">
      <h2 className="font-semibold">{answer.question}</h2>

      {answer.status !== "ok" && (
        <div
          role="alert"
          className={`rounded-lg border-l-4 bg-hover px-3 py-2 text-sm ${answer.status === "cannot_answer" ? "border-warning" : "border-critical"}`}
        >
          <strong>⚠ {PROBLEM_TITLES[answer.status]}.</strong> {answer.message}
        </div>
      )}

      {answer.status === "ok" && result && (
        <>
          <div>
            <p>{answer.insight}</p>
            <p className="mt-0.5 text-xs text-muted">
              {answer.insight_source === "model"
                ? "AI-written observation from these rows. Check it against the data."
                : "Summary calculated directly from these rows."}
            </p>
          </div>

          {hasChart && (
            <div className="no-print flex gap-1" role="group" aria-label="View">
              {(["chart", "table"] as const).map((option) => (
                <button
                  key={option}
                  className={`btn capitalize ${view === option ? "bg-hover" : "text-muted"}`}
                  aria-pressed={view === option}
                  onClick={() => setView(option)}
                >
                  {option}
                </button>
              ))}
            </div>
          )}
          {view === "chart" && hasChart ? (
            <ResultChart chart={chart} result={result} />
          ) : (
            <>
              {chart?.note && <p className="text-sm text-muted">{chart.note}</p>}
              <DataTable columns={result.columns} types={result.types} rows={result.rows} truncated={result.truncated} />
            </>
          )}
        </>
      )}

      <div className="no-print flex flex-wrap items-center gap-2">
        {answer.sql && (
          <button className="btn" aria-expanded={showSql} onClick={() => setShowSql(!showSql)}>
            {showSql ? "Hide SQL" : "Show SQL"}
          </button>
        )}
        {answer.status === "ok" && (
          <>
            <button className="btn" onClick={pin} disabled={pinned}>
              {pinned ? "✓ Pinned" : "Pin to dashboard"}
            </button>
            <button className="btn" onClick={download}>
              Download CSV
            </button>
          </>
        )}
        <span className="ml-auto text-xs text-muted">
          {[
            answer.model,
            `${(answer.duration_ms / 1000).toFixed(1)} s`,
            answer.cached && "from cache",
            answer.attempts > 1 && `${answer.attempts} attempts`,
          ]
            .filter(Boolean)
            .join(" · ")}
        </span>
      </div>
      {problem && (
        <p role="alert" className="text-sm text-critical">
          {problem}
        </p>
      )}

      {showSql && (
        <div className="no-print space-y-2">
          <label className="block text-sm text-muted" htmlFor={`sql-${answer.message_id}`}>
            You can edit this query and run it again. Only read-only SELECT queries are accepted.
          </label>
          <textarea
            id={`sql-${answer.message_id}`}
            className="w-full rounded-lg border border-line bg-page p-3 font-mono text-sm"
            rows={Math.min(12, sql.split("\n").length + 2)}
            spellCheck={false}
            value={sql}
            onChange={(e) => setSql(e.target.value)}
          />
          <button className="btn" disabled={busy || !sql.trim()} onClick={() => onRunSql(sql, answer.question)}>
            Run edited SQL
          </button>
        </div>
      )}
    </article>
  );
}
