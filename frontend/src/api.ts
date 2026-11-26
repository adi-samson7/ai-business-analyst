import type { Answer, ChatSummary, Dataset, DatasetSummary, Health, Pin, Result } from "./types";

// Empty in development and Docker (same origin, proxied). Set VITE_API_URL on Vercel.
const BASE = (import.meta.env.VITE_API_URL ?? "").replace(/\/$/, "");

async function send(path: string, init?: RequestInit): Promise<Response> {
  let response: Response;
  try {
    response = await fetch(`${BASE}/api${path}`, init);
  } catch {
    throw new Error("Cannot reach the server. It may be starting up; try again in a moment.");
  }
  if (!response.ok) {
    const body = await response.json().catch(() => null);
    const detail = typeof body?.detail === "string" ? body.detail : null;
    throw new Error(detail ?? `The request failed (${response.status}).`);
  }
  return response;
}

async function get<T>(path: string): Promise<T> {
  return (await send(path)).json();
}

function json(body: unknown): RequestInit {
  return { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) };
}

export const api = {
  health: () => get<Health>("/health"),
  datasets: () => get<DatasetSummary[]>("/datasets"),
  dataset: (id: string) => get<Dataset>(`/datasets/${id}`),
  preview: (id: string) => get<Pick<Result, "columns" | "rows">>(`/datasets/${id}/preview?limit=20`),
  samples: () => get<string[]>("/samples"),
  loadSample: async (name: string): Promise<Dataset> => (await send(`/samples/${name}`, { method: "POST" })).json(),
  upload: async (file: File): Promise<Dataset> => {
    const form = new FormData();
    form.append("file", file);
    return (await send("/datasets", { method: "POST", body: form })).json();
  },
  deleteDataset: async (id: string) => void (await send(`/datasets/${id}`, { method: "DELETE" })),
  ask: async (dataset_id: string, question: string, chat_id: string | null): Promise<Answer> =>
    (await send("/ask", json({ dataset_id, question, chat_id }))).json(),
  run: async (dataset_id: string, sql: string, question: string, chat_id: string | null): Promise<Answer> =>
    (await send("/run", json({ dataset_id, sql, question, chat_id }))).json(),
  exportCsv: async (dataset_id: string, sql: string): Promise<Blob> =>
    (await send("/export/csv", json({ dataset_id, sql }))).blob(),
  chats: (datasetId: string) => get<ChatSummary[]>(`/chats?dataset_id=${datasetId}`),
  chat: (id: string) => get<{ messages: Answer[] }>(`/chats/${id}`),
  deleteChat: async (id: string) => void (await send(`/chats/${id}`, { method: "DELETE" })),
  dashboard: (datasetId: string) => get<Pin[]>(`/dashboard/${datasetId}`),
  pin: async (message_id: number) => void (await send("/dashboard", json({ message_id }))),
  unpin: async (id: string) => void (await send(`/dashboard/${id}`, { method: "DELETE" })),
};

export function errorText(error: unknown): string {
  return error instanceof Error ? error.message : "Something went wrong.";
}
