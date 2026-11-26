import type { Cell, Column } from "./types";

const full = new Intl.NumberFormat("en-US", { maximumFractionDigits: 2 });
const compact = new Intl.NumberFormat("en-US", { notation: "compact", maximumFractionDigits: 1 });
const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

export const isNumericType = (type: string) =>
  /^(U?(TINY|SMALL|BIG|HUGE)INT|U?INTEGER|DOUBLE|FLOAT|DECIMAL)/.test(type);

/** Years and codes are numbers that must not get thousands separators. */
const isPlain = (column: string) => /(^|_)(id|year|zip|code|pin)$/i.test(column);

export function labelFor(name: string): string {
  const text = name.replace(/_pct$/i, " (%)").replace(/_/g, " ").trim();
  return text.charAt(0).toUpperCase() + text.slice(1);
}

export function formatCell(value: Cell, column = ""): string {
  if (value === null) return "—";
  if (typeof value === "boolean") return value ? "Yes" : "No";
  if (typeof value === "number") return isPlain(column) ? String(value) : full.format(value);
  return value;
}

export function formatTick(value: Cell, column = ""): string {
  if (typeof value === "number" && !isPlain(column) && Math.abs(value) >= 10_000) return compact.format(value);
  return formatCell(value, column);
}

/** When every date is the first of a month, show "Jan 2025". */
export function axisLabels(values: Cell[], column: string): string[] {
  const monthly = values.every((v) => typeof v === "string" && /^\d{4}-\d{2}-01$/.test(v));
  return values.map((v) => {
    if (monthly) {
      const [year, month] = (v as string).split("-");
      return `${MONTHS[Number(month) - 1]} ${year}`;
    }
    return formatCell(v, column);
  });
}

const SAMPLE_QUESTIONS: Record<string, string[]> = {
  ecommerce_orders: [
    "Show total revenue for each month in date order",
    "Which product category generated the most revenue?",
    "What are the top 5 products by quantity sold?",
    "Show the distribution of orders by payment method",
  ],
  telecom_churn: [
    "What is the churn rate percentage for each contract type?",
    "How many customers use each type of internet service?",
    "How many customers signed up in each year?",
    "Compare the average monthly charge of churned and retained customers",
  ],
};

export function suggestQuestions(sampleName: string | null, columns: Column[]): string[] {
  if (sampleName && SAMPLE_QUESTIONS[sampleName]) return SAMPLE_QUESTIONS[sampleName];
  const measures = columns.filter((c) => isNumericType(c.type) && !isPlain(c.name));
  const measure =
    measures.find((c) => /revenue|sales|amount|total|profit|charge|cost|price|quantity/i.test(c.name)) ?? measures[0];
  const category = columns.find((c) => c.type === "VARCHAR" && c.distinct_count > 1 && c.distinct_count <= 30);
  const date = columns.find((c) => c.type === "DATE" || c.type === "TIMESTAMP");
  const name = (c: Column) => c.name.replace(/_/g, " ");

  const questions = ["How many rows are there?"];
  if (category) questions.push(`How many rows are there for each ${name(category)}?`);
  if (category && measure) questions.push(`Show total ${name(measure)} by ${name(category)}, highest first`);
  if (date && measure) questions.push(`Show total ${name(measure)} for each month`);
  else if (measure) questions.push(`What is the average ${name(measure)}?`);
  return questions.slice(0, 4);
}
