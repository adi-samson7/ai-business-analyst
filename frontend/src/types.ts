export type Cell = string | number | boolean | null;

export interface Column {
  name: string;
  original_name: string;
  type: string;
  null_count: number;
  distinct_count: number;
  min: Cell;
  max: Cell;
  sample_values: Cell[];
  all_values_listed: boolean;
  invalid_values: number;
  description: string;
}

export interface DatasetSummary {
  id: string;
  name: string;
  table_name: string;
  source_filename: string;
  sample_name: string | null;
  row_count: number;
  column_count: number;
  created_at: string;
}

export interface Dataset extends DatasetSummary {
  columns: Column[];
  cleaning: {
    rows_in_file: number;
    rows_loaded: number;
    duplicates_removed: number;
    actions: string[];
  };
}

export interface Result {
  columns: string[];
  types: string[];
  rows: Cell[][];
  truncated: boolean;
}

export interface ChartSpec {
  type: "bar" | "line" | "pie" | "scatter" | "kpi" | "table";
  x: string | null;
  y: string[];
  series: string | null;
  title: string;
  note: string;
}

export interface Answer {
  chat_id: string;
  message_id: number;
  question: string;
  status: "ok" | "cannot_answer" | "blocked" | "error";
  sql: string;
  message: string;
  result: Result | null;
  chart: ChartSpec | null;
  insight: string;
  insight_source: "model" | "summary" | null;
  attempts: number;
  cached: boolean;
  model: string;
  duration_ms: number;
}

export interface ChatSummary {
  id: string;
  title: string;
  created_at: string;
}

export interface Pin {
  id: string;
  title: string;
  sql: string;
  chart: ChartSpec;
  insight: string;
  result: Result | null;
  error: string;
}

export interface Health {
  status: string;
  max_upload_mb: number;
  llm: { provider: string; model: string }[];
  send_sample_data: boolean;
}
