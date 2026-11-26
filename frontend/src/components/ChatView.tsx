import { useEffect, useRef, useState } from "react";
import { api, errorText } from "../api";
import { suggestQuestions } from "../format";
import type { Answer, Dataset } from "../types";
import AnswerCard from "./AnswerCard";

interface Props {
  dataset: Dataset;
  chatId: string | null;
  /** Called after every saved answer so the history list stays current. */
  onAnswered: (chatId: string) => void;
}

/** One conversation. The parent remounts it (via `key`) to switch chats or datasets. */
export default function ChatView({ dataset, chatId, onAnswered }: Props) {
  const [answers, setAnswers] = useState<Answer[]>([]);
  const [loading, setLoading] = useState(!!chatId);
  const [pending, setPending] = useState("");
  const [question, setQuestion] = useState("");
  const [problem, setProblem] = useState("");
  const activeChat = useRef(chatId);
  const alive = useRef(true);
  const end = useRef<HTMLDivElement>(null);

  useEffect(() => {
    alive.current = true;
    if (activeChat.current) {
      api
        .chat(activeChat.current)
        .then((chat) => alive.current && setAnswers(chat.messages))
        .catch((error) => alive.current && setProblem(errorText(error)))
        .finally(() => alive.current && setLoading(false));
    }
    return () => {
      alive.current = false;
    };
  }, []);

  useEffect(() => {
    end.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  }, [answers.length, pending]);

  async function submit(label: string, request: () => Promise<Answer>, isQuestion = false) {
    if (pending) return;
    setPending(label);
    setProblem("");
    try {
      const answer = await request();
      if (!alive.current) return;
      activeChat.current = answer.chat_id;
      setAnswers((previous) => [...previous, answer]);
      onAnswered(answer.chat_id);
    } catch (error) {
      if (!alive.current) return;
      setProblem(errorText(error));
      if (isQuestion) setQuestion((current) => current || label);
    } finally {
      if (alive.current) setPending("");
    }
  }

  function ask(text: string) {
    const trimmed = text.trim();
    if (trimmed.length < 2) return;
    setQuestion("");
    submit(trimmed, () => api.ask(dataset.id, trimmed, activeChat.current), true);
  }

  function runSql(sql: string, original: string) {
    // The result may no longer match the question, so the title says it was edited.
    const title = `Edited SQL: ${original.replace(/^Edited SQL: /, "")}`.slice(0, 500);
    submit(title, () => api.run(dataset.id, sql, title, activeChat.current));
  }

  return (
    <div className="flex min-h-full flex-col gap-4">
      {loading && <p className="text-muted">Loading the conversation…</p>}
      {!loading && answers.length === 0 && !pending && (
        <div className="card">
          <h2 className="font-semibold">Ask anything about “{dataset.name}”</h2>
          <p className="mt-1 text-sm text-muted">
            {dataset.row_count.toLocaleString("en-US")} rows and {dataset.column_count} columns are ready. Try one of these:
          </p>
          <div className="mt-3 flex flex-wrap gap-2">
            {suggestQuestions(dataset.sample_name, dataset.columns).map((suggestion) => (
              <button key={suggestion} className="btn text-left" onClick={() => ask(suggestion)}>
                {suggestion}
              </button>
            ))}
          </div>
        </div>
      )}

      {answers.map((answer) => (
        <AnswerCard key={answer.message_id} answer={answer} datasetId={dataset.id} busy={!!pending} onRunSql={runSql} />
      ))}

      {pending && (
        <div className="card" role="status">
          <h2 className="font-semibold">{pending}</h2>
          <p className="mt-1 animate-pulse text-sm text-muted">Writing the query and reading your data…</p>
        </div>
      )}
      <div ref={end} />

      <form
        className="no-print sticky bottom-0 mt-auto space-y-2 bg-page pt-2 pb-3"
        onSubmit={(event) => {
          event.preventDefault();
          ask(question);
        }}
      >
        {problem && (
          <p role="alert" className="text-sm text-critical">
            {problem}
          </p>
        )}
        <div className="flex gap-2">
          <input
            className="min-w-0 flex-1 rounded-lg border border-line bg-surface px-4 py-2.5"
            placeholder={answers.length ? "Ask a follow-up question…" : "Ask a question in plain English…"}
            aria-label="Your question"
            maxLength={500}
            value={question}
            onChange={(e) => setQuestion(e.target.value)}
          />
          <button className="btn-primary" disabled={!!pending || loading || question.trim().length < 2}>
            Ask
          </button>
        </div>
        <p className="text-xs text-muted">AI can write a wrong query. Check the SQL before acting on an answer.</p>
      </form>
    </div>
  );
}
