import { formatCell, isNumericType, labelFor } from "../format";
import type { Cell } from "../types";

const SHOWN = 200;

interface Props {
  columns: string[];
  types?: string[];
  rows: Cell[][];
  truncated?: boolean;
}

export default function DataTable({ columns, types, rows, truncated }: Props) {
  const numeric = columns.map((_, i) =>
    types ? isNumericType(types[i]) : rows.some((r) => typeof r[i] === "number"),
  );
  return (
    <div>
      <div className="max-h-96 overflow-auto rounded-lg border border-line">
        <table className="w-full border-collapse text-sm">
          <thead className="sticky top-0 bg-surface">
            <tr>
              {columns.map((name, i) => (
                <th
                  key={i}
                  className={`border-b border-line px-3 py-2 font-semibold whitespace-nowrap ${numeric[i] ? "text-right" : "text-left"}`}
                >
                  {labelFor(name)}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {rows.slice(0, SHOWN).map((row, r) => (
              <tr key={r} className="hover:bg-hover">
                {row.map((value, i) => (
                  <td
                    key={i}
                    className={`border-b border-line px-3 py-1.5 whitespace-nowrap ${numeric[i] ? "text-right tabular-nums" : ""}`}
                  >
                    {formatCell(value, columns[i])}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="mt-1 text-xs text-muted">
        {rows.length === 0 && "No rows matched."}
        {rows.length > SHOWN && `Showing the first ${SHOWN} of ${rows.length} rows. Download the CSV for all of them.`}
        {truncated && rows.length <= SHOWN && "The result was cut off at the row limit."}
      </p>
    </div>
  );
}
