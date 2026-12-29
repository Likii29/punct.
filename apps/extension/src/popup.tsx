import { useEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import { api, connection, SignedOut, WEB, type Draft } from "./api";

type Me = { company_name: string; slug: string; name: string; member_id: string; web_url: string };
type Commitment = { id: string; title: string; status: string; due_at: string | null; expected_by_name: string | null };
type Member = { id: string; full_name: string; email: string; status: string };
type Reminder = { id: string; body: string; remind_at: string };
type Server = { integrations: { provider: string; status: string | null; account_label: string | null }[]; ai: boolean };

const MARK: Record<string, string> = { pending_confirmation: "?", confirmed: ",", in_progress: "…", overdue: "!", rescheduled: ";" };
const when = (iso: string) => new Date(iso).toLocaleString(undefined, { weekday: "short", day: "numeric", month: "short", hour: "numeric", minute: "2-digit" });
const text = (e: unknown) => (e instanceof Error ? e.message : "Something went wrong.");
const TABS = ["Commitments", "Add", "Remind", "Ask", "Connections"] as const;
type Tab = (typeof TABS)[number];

function App() {
  const [me, setMe] = useState<Me | null>(null);
  const [state, setState] = useState<"loading" | "out" | "ready">("loading");
  const [error, setError] = useState("");
  const [tab, setTab] = useState<Tab>("Commitments");
  const [draft, setDraft] = useState<Draft | null>(null);
  const load = async () => {
    setError("");
    if (!(await connection())) return setState("out");
    try {
      setMe(await api<Me>("GET", "/extension/me"));
      const { draft } = await chrome.storage.session.get("draft");
      if (draft) { setDraft(draft as Draft); setTab("Add"); await chrome.storage.session.remove("draft"); }
      setState("ready");
    } catch (e) {
      if (e instanceof SignedOut) setState("out"); else setError(text(e));
    }
  };
  useEffect(() => { void load(); }, []);
  if (error) return <main><p role="alert" className="error">{error}</p><button onClick={load}>Try again</button></main>;
  if (state === "loading") return <main><p>Loading…</p></main>;
  if (state === "out") return (
    <main><h1>Punct<b>.</b></h1><p>Connect this browser to your workspace to capture commitments and get reminders.</p>
      <button className="primary" onClick={() => { void chrome.tabs.create({ url: `${WEB}/extension?id=${chrome.runtime.id}` }); window.close(); }}>Connect</button></main>
  );
  const base = `${me!.web_url}/w/${me!.slug}`;
  return (
    <>
      <header><h1>Punct<b>.</b></h1><a href={base} target="_blank" rel="noreferrer">Open {me!.company_name}</a></header>
      <nav>{TABS.map((t) => <button key={t} aria-pressed={tab === t} onClick={() => setTab(t)}>{t}</button>)}</nav>
      <main>
        {tab === "Commitments" && <Commitments base={base} />}
        {tab === "Add" && <Add me={me!} draft={draft} base={base} />}
        {tab === "Remind" && <Remind />}
        {tab === "Ask" && <Ask base={base} draft={draft} />}
        {tab === "Connections" && <Connections base={base} onOut={() => setState("out")} />}
      </main>
    </>
  );
}

function useLoad<T>(path: string): [T | null, string, () => void] {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState("");
  const load = () => { setError(""); api<T>("GET", path).then(setData, (e) => setError(text(e))); };
  useEffect(load, [path]);
  return [data, error, load];
}

function Commitments({ base }: { base: string }) {
  const [data, error, reload] = useLoad<Commitment[]>("/commitments?scope=mine&status=overdue&status=pending_confirmation&status=confirmed&status=in_progress&status=rescheduled&limit=20");
  const [problem, setProblem] = useState("");
  const act = (id: string, action: string) => api("POST", `/commitments/${id}/actions`, { action }).then(reload, (e) => setProblem(text(e)));
  if (error) return <p role="alert" className="error">{error}</p>;
  if (!data) return <p>Loading…</p>;
  if (!data.length) return <p>Nothing open. Everything you promised is done.</p>;
  return (
    <>
      {problem && <p role="alert" className="error">{problem}</p>}
      <ul>{data.map((c) => (
        <li key={c.id}><span aria-hidden className={`mark ${c.status}`}>{MARK[c.status] ?? ","}</span>
          <div><a href={`${base}/ledger/${c.id}`} target="_blank" rel="noreferrer">{c.title}</a><small>{c.status === "overdue" ? "Overdue, was due " : c.due_at ? "Due " : ""}{c.due_at ? when(c.due_at) : "No deadline"}</small></div>
          <button onClick={() => act(c.id, c.status === "pending_confirmation" ? "confirm" : "complete")}>{c.status === "pending_confirmation" ? "Confirm" : "Done"}</button></li>
      ))}</ul>
    </>
  );
}

function Add({ me, draft, base }: { me: Me; draft: Draft | null; base: string }) {
  const [members] = useLoad<Member[]>("/members");
  const [page, setPage] = useState<Draft | null>(draft);
  const [f, setF] = useState({ title: draft?.text.split("\n")[0].slice(0, 200) ?? "", who: me.member_id, due: "" });
  const [state, setState] = useState<{ busy?: boolean; error?: string; id?: string }>({});
  const usePage = async () => {
    const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
    if (!tab?.id || !/^https?:/.test(tab.url ?? "")) return setState({ error: "This page can't be linked." });
    const [res] = await chrome.scripting.executeScript({ target: { tabId: tab.id }, func: () => getSelection()?.toString() ?? "" }).catch(() => [{ result: "" }]);
    setPage({ text: res?.result ?? "", url: tab.url!, title: tab.title ?? "" });
    if (res?.result && !f.title) setF((x) => ({ ...x, title: res.result!.split("\n")[0].slice(0, 200) }));
  };
  const save = async (e: React.FormEvent) => {
    e.preventDefault();
    setState({ busy: true });
    try {
      const c = await api<Commitment>("POST", "/commitments", { title: f.title, responsible_id: f.who, due_at: f.due ? new Date(f.due).toISOString() : null, source_url: /^https?:/.test(page?.url ?? "") ? page!.url : null, source_quote: page?.text.slice(0, 2000) || null, from_extension: true });
      setState({ id: c.id });
    } catch (e) { setState({ error: text(e) }); }
  };
  if (state.id) return <><p role="status"><b>Added to the ledger.</b></p><p><a href={`${base}/ledger/${state.id}`} target="_blank" rel="noreferrer">Open it</a></p><button onClick={() => { setState({}); setF({ ...f, title: "", due: "" }); setPage(null); }}>Add another</button></>;
  return (
    <form onSubmit={save}>
      <label>What was promised<input required minLength={2} maxLength={200} value={f.title} onChange={(e) => setF({ ...f, title: e.target.value })} /></label>
      <label>Who<select value={f.who} onChange={(e) => setF({ ...f, who: e.target.value })}>{(members ?? []).filter((m) => m.status === "active").map((m) => <option key={m.id} value={m.id}>{m.full_name || m.email}{m.id === me.member_id ? " (you)" : ""}</option>)}</select></label>
      <label>Due (optional)<input type="datetime-local" value={f.due} onChange={(e) => setF({ ...f, due: e.target.value })} /></label>
      {page ? <p className="quote">Linked to {page.title || page.url} <button type="button" onClick={() => setPage(null)}>Remove link</button></p> : <button type="button" onClick={usePage}>Link this page and any selected text</button>}
      {state.error && <p role="alert" className="error">{state.error}</p>}
      <button className="primary" disabled={state.busy}>Add commitment</button>
    </form>
  );
}

function Remind() {
  const [data, error, reload] = useLoad<Reminder[]>("/reminders");
  const [f, setF] = useState({ body: "", at: "" });
  const [problem, setProblem] = useState("");
  const save = (e: React.FormEvent) => { e.preventDefault(); setProblem(""); api("POST", "/reminders", { body: f.body, remind_at: new Date(f.at).toISOString() }).then(() => { setF({ body: "", at: "" }); reload(); }, (x) => setProblem(text(x))); };
  return (
    <>
      <form onSubmit={save}>
        <label>Remind me to<input required maxLength={500} value={f.body} onChange={(e) => setF({ ...f, body: e.target.value })} /></label>
        <label>When<input type="datetime-local" required value={f.at} onChange={(e) => setF({ ...f, at: e.target.value })} /></label>
        {(problem || error) && <p role="alert" className="error">{problem || error}</p>}
        <button className="primary">Set reminder</button>
      </form>
      <ul>{data?.map((r) => <li key={r.id}><div>{r.body}<small>{when(r.remind_at)}</small></div><button onClick={() => api("DELETE", `/reminders/${r.id}`).then(reload, (e) => setProblem(text(e)))}>Remove</button></li>)}</ul>
    </>
  );
}

function Ask({ base, draft }: { base: string; draft: Draft | null }) {
  const [q, setQ] = useState(draft?.text ? `About “${draft.text.slice(0, 500)}”: ` : "");
  const [state, setState] = useState<{ busy?: boolean; error?: string; answer?: string; pending?: number }>({});
  const ask = async (e: React.FormEvent) => {
    e.preventDefault();
    setState({ busy: true });
    try {
      const a = await api<{ message: { content: string; proposals: unknown[] } }>("POST", "/assistant/ask", { question: q });
      setState({ answer: a.message.content.replace(/ ?\[\d+\]/g, ""), pending: a.message.proposals.length });
    } catch (e) { setState({ error: text(e) }); }
  };
  return (
    <form onSubmit={ask}>
      <label>Ask your assistant<textarea required rows={3} maxLength={4000} value={q} onChange={(e) => setQ(e.target.value)} /></label>
      <button className="primary" disabled={state.busy}>{state.busy ? "Looking…" : "Ask"}</button>
      {state.error && <p role="alert" className="error">{state.error}</p>}
      {state.answer && <p role="status" className="quote">{state.answer}</p>}
      {!!state.pending && <p>Something is ready for you to approve. <a href={`${base}/inbox`} target="_blank" rel="noreferrer">Open your inbox</a></p>}
    </form>
  );
}

const NAMES: Record<string, string> = { gmail: "Gmail", google_calendar: "Google Calendar", zoom: "Zoom", whatsapp: "WhatsApp Business" };

function Connections({ base, onOut }: { base: string; onOut: () => void }) {
  const [data, error] = useLoad<Server>("/integrations");
  return (
    <>
      {error && <p role="alert" className="error">{error}</p>}
      <ul>{data?.integrations.map((i) => <li key={i.provider}><div>{NAMES[i.provider]}<small>{i.status === "connected" ? i.account_label : i.status === "needs_attention" ? "Needs to be connected again" : "Not connected"}</small></div></li>)}</ul>
      <p><a href={`${base}/integrations`} target="_blank" rel="noreferrer">Manage integrations</a></p>
      <button onClick={async () => { await chrome.storage.local.clear(); await chrome.action.setBadgeText({ text: "" }); onOut(); }}>Disconnect this browser</button>
    </>
  );
}

createRoot(document.getElementById("root")!).render(<App />);
