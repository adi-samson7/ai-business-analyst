import type { ReactNode } from "react";
import {
  Bar,
  BarChart,
  CartesianGrid,
  Line,
  LineChart,
  Pie,
  PieChart,
  ResponsiveContainer,
  Scatter,
  ScatterChart,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { axisLabels, formatCell, formatTick, labelFor } from "../format";
import type { Cell, ChartSpec, Result } from "../types";

const COLORS = [1, 2, 3, 4, 5, 6].map((n) => `var(--series-${n})`);
const AXIS = { stroke: "var(--axis)" };

interface Series {
  key: string;
  name: string;
  column: string;
  color: string;
}

type Point = Record<string, Cell>;

/** Turn the result into chart rows, pivoting "x, series, value" results into one column per series. */
function shape(chart: ChartSpec, result: Result): { data: Point[]; series: Series[] } {
  const at = (name: string) => result.columns.indexOf(name);
  const x = at(chart.x!);
  if (chart.series) {
    const s = at(chart.series);
    const value = at(chart.y[0]);
    // Sorted, so a given entity keeps its colour however the rows are ordered.
    const names = [...new Set(result.rows.map((r) => formatCell(r[s], chart.series!)))].sort();
    const groups = new Map<Cell, Point>();
    for (const row of result.rows) {
      const point = groups.get(row[x]) ?? { x: row[x] };
      point[`s${names.indexOf(formatCell(row[s], chart.series))}`] = row[value];
      groups.set(row[x], point);
    }
    return {
      data: [...groups.values()],
      series: names.map((name, i) => ({ key: `s${i}`, name, column: chart.y[0], color: COLORS[i] })),
    };
  }
  return {
    data: result.rows.map((row) => {
      const point: Point = { x: row[x] };
      chart.y.forEach((name, i) => (point[`s${i}`] = row[at(name)]));
      return point;
    }),
    series: chart.y.map((name, i) => ({ key: `s${i}`, name: labelFor(name), column: name, color: COLORS[i] })),
  };
}

function Legend({ items }: { items: { name: string; color: string; detail?: string }[] }) {
  return (
    <ul className="mb-2 flex flex-wrap gap-x-4 gap-y-1 text-sm">
      {items.map((item) => (
        <li key={item.name} className="flex items-center gap-1.5">
          <span className="inline-block size-2.5 rounded-sm" style={{ background: item.color }} />
          <span>{item.name}</span>
          {item.detail && <span className="text-muted">{item.detail}</span>}
        </li>
      ))}
    </ul>
  );
}

function TooltipBox({ title, rows }: { title: ReactNode; rows: { name: string; value: string; color: string }[] }) {
  return (
    <div className="rounded-lg border border-line bg-surface px-3 py-2 text-sm shadow-lg">
      <div className="text-muted">{title}</div>
      {rows.map((row) => (
        <div key={row.name} className="flex items-center gap-2">
          <span className="inline-block h-0.5 w-3" style={{ background: row.color }} />
          <strong>{row.value}</strong>
          <span className="text-muted">{row.name}</span>
        </div>
      ))}
    </div>
  );
}

interface TooltipState {
  active?: boolean;
  payload?: ReadonlyArray<{ payload?: unknown }>;
}

const hovered = ({ active, payload }: TooltipState) => (active ? (payload?.[0]?.payload as Point | undefined) : undefined);

export default function ResultChart({ chart, result }: { chart: ChartSpec; result: Result }) {
  if (chart.type === "table" || result.rows.length === 0) return null;

  if (chart.type === "kpi") {
    const row = result.rows[0];
    const shown = chart.y.length ? chart.y : result.columns;
    const subject = chart.x && chart.y.length ? formatCell(row[result.columns.indexOf(chart.x)], chart.x) : null;
    return (
      <div>
        {subject && <div className="mb-2 text-lg font-semibold">{subject}</div>}
        <div className="flex flex-wrap gap-3">
          {shown.map((name) => (
            <div key={name} className="min-w-40 rounded-lg border border-line px-4 py-3">
              <div className="text-sm text-muted">{labelFor(name)}</div>
              <div className="text-3xl font-semibold break-words">
                {formatCell(row[result.columns.indexOf(name)], name)}
              </div>
            </div>
          ))}
        </div>
      </div>
    );
  }

  if (chart.type === "scatter") {
    const [x, y] = [result.columns.indexOf(chart.x!), result.columns.indexOf(chart.y[0])];
    const label = result.columns.findIndex((_, i) => i !== x && i !== y);
    const data = result.rows
      .filter((r) => typeof r[x] === "number" && typeof r[y] === "number")
      .map((r) => ({ x: r[x], y: r[y], label: label >= 0 ? r[label] : null }));
    return (
      <div role="img" aria-label={`Scatter chart: ${chart.title}`}>
        <div className="text-xs text-muted">{labelFor(chart.y[0])}</div>
        <ResponsiveContainer width="100%" height={320}>
          <ScatterChart margin={{ top: 8, right: 16, bottom: 20, left: 0 }}>
            <CartesianGrid stroke="var(--grid)" />
            <XAxis
              type="number"
              dataKey="x"
              axisLine={AXIS}
              tickLine={false}
              tickFormatter={(v) => formatTick(v, chart.x!)}
              label={{ value: labelFor(chart.x!), position: "bottom", fill: "var(--ink-2)", fontSize: 12 }}
            />
            <YAxis type="number" dataKey="y" axisLine={false} tickLine={false} tickFormatter={(v) => formatTick(v, chart.y[0])} />
            <Tooltip
              cursor={false}
              content={(state) => {
                const point = hovered(state);
                if (!point) return null;
                return (
                  <TooltipBox
                    title={label >= 0 ? formatCell(point.label, result.columns[label]) : ""}
                    rows={[
                      { name: labelFor(chart.x!), value: formatCell(point.x, chart.x!), color: COLORS[0] },
                      { name: labelFor(chart.y[0]), value: formatCell(point.y, chart.y[0]), color: COLORS[0] },
                    ]}
                  />
                );
              }}
            />
            <Scatter data={data} fill={COLORS[0]} stroke="var(--surface)" strokeWidth={2} isAnimationActive={false} />
          </ScatterChart>
        </ResponsiveContainer>
      </div>
    );
  }

  if (chart.type === "pie") {
    const x = result.columns.indexOf(chart.x!);
    const y = result.columns.indexOf(chart.y[0]);
    const total = result.rows.reduce((sum, r) => sum + Number(r[y] ?? 0), 0);
    // Colours follow the sorted names, so a category keeps its colour when rankings change.
    const names = result.rows.map((r) => formatCell(r[x], chart.x!)).sort();
    const slices = result.rows.map((r) => {
      const name = formatCell(r[x], chart.x!);
      return { name, value: Number(r[y] ?? 0), fill: COLORS[names.indexOf(name)] };
    });
    const share = (value: number) => (total ? `${((100 * value) / total).toFixed(1)}%` : "");
    return (
      <div role="img" aria-label={`Pie chart: ${chart.title}`}>
        <Legend
          items={slices.map((s) => ({
            name: s.name,
            color: s.fill,
            detail: `${formatCell(s.value, chart.y[0])} · ${share(s.value)}`,
          }))}
        />
        <ResponsiveContainer width="100%" height={280}>
          <PieChart>
            <Pie
              data={slices}
              dataKey="value"
              nameKey="name"
              innerRadius="55%"
              outerRadius="90%"
              stroke="var(--surface)"
              strokeWidth={2}
              isAnimationActive={false}
            />
            <Tooltip
              content={(state) => {
                const slice = hovered(state);
                if (!slice) return null;
                return (
                  <TooltipBox
                    title={String(slice.name)}
                    rows={[
                      {
                        name: labelFor(chart.y[0]),
                        value: `${formatCell(slice.value, chart.y[0])} (${share(Number(slice.value))})`,
                        color: String(slice.fill),
                      },
                    ]}
                  />
                );
              }}
            />
          </PieChart>
        </ResponsiveContainer>
      </div>
    );
  }

  const { data, series } = shape(chart, result);
  const labels = axisLabels(data.map((d) => d.x), chart.x!);
  const rows: Point[] = data.map((d, i) => ({ ...d, label: labels[i] }));
  const longest = Math.max(...labels.map((l) => l.length));
  const horizontal = chart.type === "bar" && (longest > 10 || rows.length > 8);
  const tooltip = (
    <Tooltip
      cursor={chart.type === "bar" ? { fill: "var(--hover)" } : { stroke: "var(--axis)" }}
      content={(state) => {
        const point = hovered(state);
        if (!point) return null;
        return (
          <TooltipBox
            title={String(point.label)}
            rows={series
              .filter((s) => point[s.key] !== undefined)
              .map((s) => ({ name: s.name, value: formatCell(point[s.key], s.column), color: s.color }))}
          />
        );
      }}
    />
  );
  const valueTick = (v: number) => formatTick(v, chart.y[0]);

  return (
    <div role="img" aria-label={`${chart.type === "line" ? "Line" : "Bar"} chart: ${chart.title}`}>
      {series.length > 1 ? (
        <Legend items={series} />
      ) : (
        <div className="text-xs text-muted">{series[0].name === chart.y[0] ? labelFor(chart.y[0]) : series[0].name}</div>
      )}
      <ResponsiveContainer
        width="100%"
        height={horizontal ? Math.max(180, rows.length * Math.max(30, series.length * 20) + 40) : 300}
      >
        {chart.type === "line" ? (
          <LineChart data={rows} margin={{ top: 8, right: 24, bottom: 4, left: 0 }}>
            <CartesianGrid stroke="var(--grid)" vertical={false} />
            <XAxis dataKey="label" axisLine={AXIS} tickLine={false} minTickGap={16} />
            <YAxis axisLine={false} tickLine={false} tickFormatter={valueTick} />
            {tooltip}
            {series.map((s) => (
              <Line
                key={s.key}
                dataKey={s.key}
                stroke={s.color}
                strokeWidth={2}
                dot={rows.length <= 24 ? { r: 4, fill: s.color, stroke: "var(--surface)", strokeWidth: 2 } : false}
                activeDot={{ r: 5, fill: s.color, stroke: "var(--surface)", strokeWidth: 2 }}
                connectNulls
                isAnimationActive={false}
              />
            ))}
          </LineChart>
        ) : (
          <BarChart
            data={rows}
            layout={horizontal ? "vertical" : "horizontal"}
            margin={{ top: 8, right: 24, bottom: 4, left: 0 }}
            barGap={2}
          >
            <CartesianGrid stroke="var(--grid)" vertical={horizontal} horizontal={!horizontal} />
            {horizontal ? (
              <>
                <XAxis type="number" axisLine={false} tickLine={false} tickFormatter={valueTick} />
                <YAxis
                  type="category"
                  dataKey="label"
                  axisLine={AXIS}
                  tickLine={false}
                  interval={0}
                  width={Math.min(200, longest * 8 + 16)}
                />
              </>
            ) : (
              <>
                <XAxis dataKey="label" axisLine={AXIS} tickLine={false} interval={0} />
                <YAxis axisLine={false} tickLine={false} tickFormatter={valueTick} />
              </>
            )}
            {tooltip}
            {series.map((s) => (
              <Bar
                key={s.key}
                dataKey={s.key}
                fill={s.color}
                maxBarSize={24}
                radius={horizontal ? [0, 4, 4, 0] : [4, 4, 0, 0]}
                isAnimationActive={false}
              />
            ))}
          </BarChart>
        )}
      </ResponsiveContainer>
    </div>
  );
}
