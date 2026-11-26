import { useEffect, useState } from "react";
import { api, errorText } from "../api";
import type { Pin } from "../types";
import DataTable from "./DataTable";
import ResultChart from "./ResultChart";

function PinCard({ pin, onRemove }: { pin: Pin; onRemove: () => void }) {
  const [showSql, setShowSql] = useState(false);
  const wide = pin.chart.type !== "kpi";
  return (
    <article className={`card flex min-w-0 flex-col gap-2 ${wide ? "" : "self-start"}`}>
      <h3 className="font-semibold">{pin.title}</h3>
      {pin.error && <p className="text-sm text-critical">⚠ This chart can no longer be refreshed: {pin.error}</p>}
      {pin.result &&
        (pin.chart.type === "table" || pin.result.rows.length === 0 ? (
          <DataTable columns={pin.result.columns} types={pin.result.types} rows={pin.result.rows} />
        ) : (
          <>
            <ResultChart chart={pin.chart} result={pin.result} />
            <details className="text-sm">
              <summary className="no-print cursor-pointer text-muted">View as table</summary>
              <div className="mt-2">
                <DataTable columns={pin.result.columns} types={pin.result.types} rows={pin.result.rows} />
              </div>
            </details>
          </>
        ))}
      {pin.insight && <p className="text-sm text-muted">When pinned: {pin.insight}</p>}
      <div className="no-print mt-auto flex gap-2">
        <button className="btn" aria-expanded={showSql} onClick={() => setShowSql(!showSql)}>
          {showSql ? "Hide SQL" : "Show SQL"}
        </button>
        <button className="btn" onClick={onRemove}>
          Remove
        </button>
      </div>
      {showSql && <pre className="overflow-x-auto rounded-lg bg-page p-3 text-xs whitespace-pre-wrap">{pin.sql}</pre>}
    </article>
  );
}

export default function DashboardView({ datasetId }: { datasetId: string }) {
  const [pins, setPins] = useState<Pin[] | null>(null);
  const [problem, setProblem] = useState("");

  useEffect(() => {
    api.dashboard(datasetId).then(setPins).catch((error) => setProblem(errorText(error)));
  }, [datasetId]);

  async function remove(id: string) {
    try {
      await api.unpin(id);
      setPins((previous) => previous?.filter((p) => p.id !== id) ?? null);
    } catch (error) {
      setProblem(errorText(error));
    }
  }

  return (
    <div className="space-y-3">
      {problem && (
        <p role="alert" className="text-sm text-critical">
          {problem}
        </p>
      )}
      {!pins && !problem && <p className="text-muted">Refreshing the dashboard…</p>}
      {pins?.length === 0 && (
        <div className="card text-muted">Nothing pinned yet. Ask a question, then choose “Pin to dashboard”.</div>
      )}
      {!!pins?.length && (
        <>
          <div className="no-print flex justify-end">
            <button className="btn" onClick={() => window.print()}>
              Print or save as PDF
            </button>
          </div>
          <div className="grid gap-4 xl:grid-cols-2">
            {pins.map((pin) => (
              <PinCard key={pin.id} pin={pin} onRemove={() => remove(pin.id)} />
            ))}
          </div>
        </>
      )}
    </div>
  );
}
