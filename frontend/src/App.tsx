import { useCallback, useEffect, useState } from "react";
import { api, errorText } from "./api";
import ChatView from "./components/ChatView";
import DashboardView from "./components/DashboardView";
import DataView from "./components/DataView";
import UploadPanel from "./components/UploadPanel";
import type { ChatSummary, Dataset, DatasetSummary, Health } from "./types";

type View = "chat" | "data" | "dashboard";
const VIEWS: { id: View; label: string }[] = [
  { id: "chat", label: "Chat" },
  { id: "dashboard", label: "Dashboard" },
  { id: "data", label: "Data" },
];
const REMEMBERED = "aiba.dataset";
const WAKE_ATTEMPTS = 30;

export default function App() {
  const [health, setHealth] = useState<Health | null>(null);
  const [slow, setSlow] = useState(false);
  const [offline, setOffline] = useState(false);
  const [datasets, setDatasets] = useState<DatasetSummary[]>([]);
  const [samples, setSamples] = useState<string[]>([]);
  const [dataset, setDataset] = useState<Dataset | null>(null);
  const [view, setView] = useState<View>("chat");
  const [chats, setChats] = useState<ChatSummary[]>([]);
  const [chatId, setChatId] = useState<string | null>(null);
  // Changing the session number remounts the chat, which starts a fresh conversation view.
  const [session, setSession] = useState(0);
  const [problem, setProblem] = useState("");

  const refreshDatasets = useCallback(() => api.datasets().then(setDatasets), []);

  const refreshChats = useCallback((datasetId: string) => {
    api.chats(datasetId).then(setChats).catch(() => setChats([]));
  }, []);

  const show = useCallback(
    (next: Dataset | null) => {
      setDataset(next);
      setChatId(null);
      setChats([]);
      setView("chat");
      setSession((n) => n + 1);
      setProblem("");
      if (next) {
        localStorage.setItem(REMEMBERED, next.id);
        refreshChats(next.id);
      } else {
        localStorage.removeItem(REMEMBERED);
      }
    },
    [refreshChats],
  );

  // Free hosting sleeps when idle, so keep trying while the server wakes up.
  useEffect(() => {
    let cancelled = false;
    const slowTimer = setTimeout(() => setSlow(true), 2500);
    (async () => {
      for (let attempt = 0; attempt < WAKE_ATTEMPTS && !cancelled; attempt++) {
        try {
          const status = await api.health();
          const [list, names] = await Promise.all([api.datasets(), api.samples()]);
          if (cancelled) return;
          setDatasets(list);
          setSamples(names);
          setHealth(status);
          const remembered = list.find((d) => d.id === localStorage.getItem(REMEMBERED));
          if (remembered) show(await api.dataset(remembered.id));
          return;
        } catch {
          setSlow(true);
          await new Promise((resolve) => setTimeout(resolve, 3000));
        }
      }
      if (!cancelled) setOffline(true);
    })();
    return () => {
      cancelled = true;
      clearTimeout(slowTimer);
    };
  }, [show]);

  async function select(id: string) {
    try {
      show(await api.dataset(id));
    } catch (error) {
      setProblem(errorText(error));
    }
  }

  async function removeDataset(item: DatasetSummary) {
    if (!window.confirm(`Delete “${item.name}” with its chats and dashboard?`)) return;
    try {
      await api.deleteDataset(item.id);
      if (dataset?.id === item.id) show(null);
      await refreshDatasets();
    } catch (error) {
      setProblem(errorText(error));
    }
  }

  function openChat(id: string | null) {
    setChatId(id);
    setView("chat");
    setSession((n) => n + 1);
  }

  async function removeChat(id: string) {
    if (!dataset || !window.confirm("Delete this chat?")) return;
    try {
      await api.deleteChat(id);
      if (chatId === id) openChat(null);
      refreshChats(dataset.id);
    } catch (error) {
      setProblem(errorText(error));
    }
  }

  if (!health) {
    return (
      <main className="mx-auto mt-24 max-w-md p-4 text-center" role="status">
        <h1 className="text-xl font-semibold">AI Business Analyst</h1>
        <p className="mt-2 text-muted">
          {offline
            ? "The server did not respond. Check that it is running, then reload the page."
            : slow
              ? "Waking up the server. Free hosting sleeps when idle, so this can take up to a minute…"
              : "Loading…"}
        </p>
      </main>
    );
  }

  const item = "min-w-0 flex-1 cursor-pointer truncate rounded-lg px-2 py-1.5 text-left text-sm hover:bg-hover";
  const remove = "cursor-pointer rounded px-1.5 text-muted hover:bg-hover hover:text-critical";

  return (
    <div className="flex h-screen flex-col md:flex-row print:h-auto print:block">
      <aside className="no-print max-h-64 shrink-0 overflow-y-auto border-b border-line bg-surface p-3 md:max-h-none md:w-64 md:border-r md:border-b-0">
        <div className="mb-3 font-semibold">AI Business Analyst</div>
        <button className="btn-primary w-full" onClick={() => show(null)}>
          + New dataset
        </button>

        <h2 className="mt-4 mb-1 text-xs font-semibold text-muted uppercase">Datasets</h2>
        {datasets.length === 0 && <p className="text-sm text-muted">None yet.</p>}
        <ul>
          {datasets.map((d) => (
            <li key={d.id} className="flex items-center gap-1">
              <button
                className={`${item} ${dataset?.id === d.id ? "bg-hover font-semibold" : ""}`}
                aria-current={dataset?.id === d.id}
                onClick={() => select(d.id)}
              >
                {d.name}
              </button>
              <button className={remove} aria-label={`Delete dataset ${d.name}`} onClick={() => removeDataset(d)}>
                ×
              </button>
            </li>
          ))}
        </ul>

        {dataset && (
          <>
            <h2 className="mt-4 mb-1 text-xs font-semibold text-muted uppercase">Chat history</h2>
            <button className="btn w-full" onClick={() => openChat(null)}>
              New chat
            </button>
            <ul className="mt-1">
              {chats.map((chat) => (
                <li key={chat.id} className="flex items-center gap-1">
                  <button
                    className={`${item} ${chatId === chat.id ? "bg-hover font-semibold" : ""}`}
                    title={chat.title}
                    onClick={() => openChat(chat.id)}
                  >
                    {chat.title}
                  </button>
                  <button className={remove} aria-label={`Delete chat ${chat.title}`} onClick={() => removeChat(chat.id)}>
                    ×
                  </button>
                </li>
              ))}
            </ul>
          </>
        )}
      </aside>

      <main className="flex min-h-0 min-w-0 flex-1 flex-col print:block">
        {dataset && (
          <header className="flex flex-wrap items-center gap-3 border-b border-line bg-surface px-4 py-2">
            <h1 className="min-w-0 truncate font-semibold">{dataset.name}</h1>
            <nav className="no-print ml-auto flex gap-1">
              {VIEWS.map((v) => (
                <button
                  key={v.id}
                  className={`btn ${view === v.id ? "bg-hover" : "border-transparent text-muted"}`}
                  aria-current={view === v.id ? "page" : undefined}
                  // The chat stays mounted, so returning to it keeps the conversation.
                  onClick={() => setView(v.id)}
                >
                  {v.label}
                </button>
              ))}
            </nav>
          </header>
        )}
        <div className="min-h-0 flex-1 overflow-y-auto p-4 print:overflow-visible">
          {problem && (
            <p role="alert" className="mb-3 text-sm text-critical">
              {problem}
            </p>
          )}
          {!dataset && (
            <UploadPanel
              health={health}
              samples={samples}
              onLoaded={(next) => {
                show(next);
                refreshDatasets().catch((error) => setProblem(errorText(error)));
              }}
            />
          )}
          {dataset && (
            <div className="mx-auto h-full max-w-5xl">
              <div className={view === "chat" ? "h-full" : "hidden"}>
                <ChatView
                  key={`${dataset.id}-${session}`}
                  dataset={dataset}
                  chatId={chatId}
                  onAnswered={(id) => {
                    // Highlights the chat in the sidebar without remounting the view.
                    setChatId(id);
                    refreshChats(dataset.id);
                  }}
                />
              </div>
              {view === "data" && <DataView key={dataset.id} dataset={dataset} />}
              {view === "dashboard" && <DashboardView key={dataset.id} datasetId={dataset.id} />}
            </div>
          )}
        </div>
      </main>
    </div>
  );
}
