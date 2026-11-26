import { useEffect, useState } from "react";
import { api, errorText } from "../api";
import { formatCell } from "../format";
import type { Column, Dataset, Result } from "../types";
import DataTable from "./DataTable";

function describeValues(column: Column): string {
  if (column.min !== null) return `${formatCell(column.min, column.name)} to ${formatCell(column.max, column.name)}`;
  const values = column.sample_values.slice(0, column.all_values_listed ? 6 : 3).map((v) => formatCell(v));
  const more = column.distinct_count > values.length ? ", …" : "";
  return values.join(", ") + more;
}

export default function DataView({ dataset }: { dataset: Dataset }) {
  // Column descriptions are written in the background after upload, so fetch a fresh copy.
  const [current, setCurrent] = useState(dataset);
  const [preview, setPreview] = useState<Pick<Result, "columns" | "rows"> | null>(null);
  const [problem, setProblem] = useState("");

  useEffect(() => {
    api.dataset(dataset.id).then(setCurrent).catch(() => {});
    api.preview(dataset.id).then(setPreview).catch((error) => setProblem(errorText(error)));
  }, [dataset.id]);

  const { cleaning } = current;
  return (
    <div className="space-y-4">
      <section className="card">
        <h2 className="font-semibold">Cleaning report</h2>
        <p className="mt-1 text-sm text-muted">
          {cleaning.rows_in_file.toLocaleString("en-US")} rows in the file,{" "}
          {cleaning.rows_loaded.toLocaleString("en-US")} loaded into the table <code>{current.table_name}</code>.
          Missing values are left empty, never filled in.
        </p>
        <ul className="mt-2 list-inside list-disc text-sm">
          {cleaning.actions.length === 0 && <li>No changes were needed.</li>}
          {cleaning.actions.map((action) => (
            <li key={action}>{action}</li>
          ))}
        </ul>
      </section>

      <section className="card">
        <h2 className="mb-2 font-semibold">Columns</h2>
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead>
              <tr className="border-b border-line text-left">
                {["Column", "Type", "Empty", "Unique", "Values", "Description"].map((h) => (
                  <th key={h} className="px-2 py-1.5 font-semibold">
                    {h}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {current.columns.map((column) => (
                <tr key={column.name} className="border-b border-line align-top">
                  <td className="px-2 py-1.5">
                    <code>{column.name}</code>
                    {column.original_name !== column.name && (
                      <div className="text-xs text-muted">was “{column.original_name}”</div>
                    )}
                  </td>
                  <td className="px-2 py-1.5">{column.type}</td>
                  <td className="px-2 py-1.5 tabular-nums">{column.null_count.toLocaleString("en-US")}</td>
                  <td className="px-2 py-1.5 tabular-nums">{column.distinct_count.toLocaleString("en-US")}</td>
                  <td className="max-w-64 px-2 py-1.5">{describeValues(column)}</td>
                  <td className="min-w-40 px-2 py-1.5 text-muted">{column.description || "—"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>

      <section className="card">
        <h2 className="mb-2 font-semibold">First 20 rows</h2>
        {problem && <p className="text-sm text-critical">{problem}</p>}
        {preview && <DataTable columns={preview.columns} rows={preview.rows} />}
      </section>
    </div>
  );
}
