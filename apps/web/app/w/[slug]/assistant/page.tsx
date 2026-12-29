"use client";

import Link from "next/link";
import { useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import { MessageSquarePlus, SendHorizontal, Trash2 } from "lucide-react";
import { ProposalCard } from "@/components/proposal-card";
import { Button } from "@/components/ui/button";
import { FormError } from "@/components/ui/field";
import { LoadError, LoadingRows } from "@/components/ui/misc";
import { api, message } from "@/lib/api";
import { useAction, useScoped, useServer } from "@/lib/queries";
import type { AssistantMessage, AssistantThread } from "@/lib/types";
import { cn } from "@/lib/utils";
import { useWorkspace } from "@/lib/workspace";

const PROMPTS = ["What do I need to finish today?", "Which promises are overdue?", "Who am I waiting for a response from?", "What meetings do I have tomorrow?", "Schedule a follow-up with my team next week"];

export default function AssistantPage() {
  const { company, me } = useWorkspace();
  const queries = useQueryClient();
  const server = useServer();
  const threads = useScoped<AssistantThread[]>("assistant-threads", "/assistant/threads");
  const [thread, setThread] = useState<string | null>(null);
  const history = useScoped<AssistantMessage[]>(["assistant", thread], `/assistant/threads/${thread}`, !!thread);
  const [text, setText] = useState("");
  const [asked, setAsked] = useState("");
  const ask = useAction((base, question: string) => api<{ thread_id: string; message: AssistantMessage }>("POST", `${base}/assistant/ask`, { question, thread_id: thread }), {
    quietError: true,
    onSuccess: async (a) => {
      await queries.invalidateQueries({ queryKey: ["w", company.id, "assistant", a.thread_id] });
      setThread(a.thread_id);
      setAsked("");
    },
  });
  const remove = useAction((base, id: string) => api("DELETE", `${base}/assistant/threads/${id}`), { onSuccess: (_, id) => id === thread && setThread(null) });
  const end = useRef<HTMLDivElement>(null);
  const messages = thread ? history.data ?? [] : [];
  useEffect(() => { end.current?.scrollIntoView({ block: "end" }); }, [messages.length, asked]);
  const submit = (q: string) => {
    if (!q.trim() || ask.isPending) return;
    setAsked(q.trim());
    setText("");
    ask.mutate(q.trim(), { onError: () => { setText(q); setAsked(""); } });
  };
  const start = (id: string | null) => { ask.reset(); setAsked(""); setThread(id); };
  const off = server.data && !server.data.ai;
  return (
    <div className="flex h-full">
      <section aria-label="Past chats" className="hidden w-64 shrink-0 overflow-y-auto border-r p-3 @4xl:block">
        <Button variant="outline" className="mb-3 w-full" onClick={() => start(null)}><MessageSquarePlus /> New chat</Button>
        <ul>{threads.data?.map((t) => (
          <li key={t.id} className={cn("group flex items-center rounded-md", t.id === thread ? "bg-primary-soft" : "hover:bg-muted")}>
            <button type="button" className="min-w-0 flex-1 truncate px-3 py-2 text-left" onClick={() => start(t.id)}>{t.title}</button>
            <button type="button" aria-label={`Delete chat: ${t.title}`} className="p-2 opacity-0 group-hover:opacity-100 focus-visible:opacity-100" onClick={() => remove.mutate(t.id)}><Trash2 className="size-4" /></button>
          </li>
        ))}</ul>
      </section>
      <div className="flex min-w-0 flex-1 flex-col">
        <div className="min-h-0 flex-1 overflow-y-auto">
          <div className="mx-auto max-w-3xl px-5 py-10">
            {!thread && !asked && (
              <>
                <h1 className="text-5xl font-extrabold sm:text-6xl">What&apos;s on your mind, {me.full_name.split(" ")[0] || "there"}?</h1>
                <p className="mt-4 max-w-prose text-lg text-muted-foreground">Ask about anything you can already see: your commitments, meetings, messages and calendar. It can prepare things for you, and you approve them.</p>
                {off ? <p role="status" className="mt-7 rounded-lg bg-sun-soft p-5 text-sun-ink"><b>The assistant isn&apos;t available.</b> AI is turned off in Company settings, or this server has no AI key yet.</p> : (
                  <ul className="mt-8 flex flex-col items-start gap-2.5">{PROMPTS.map((p) => <li key={p}><button type="button" className="rounded-full bg-muted px-5 py-2.5 text-left font-medium hover:bg-primary-soft hover:text-primary" onClick={() => submit(p)}>{p}</button></li>)}</ul>
                )}
              </>
            )}
            {thread && history.error && <LoadError error={history.error} retry={() => history.refetch()} />}
            {thread && !history.data && !history.error && <LoadingRows rows={2} />}
            <ol className="space-y-7" aria-live="polite">
              {messages.map((m) => m.role === "user" ? <Asked key={m.id}>{m.content}</Asked> : (
                <li key={m.id}>
                  <div className="text-lg leading-relaxed whitespace-pre-wrap"><Answer m={m} base={`/w/${company.slug}`} /></div>
                  {m.proposals.map((p) => <div key={p.id} className="mt-4"><ProposalCard proposal={p} /></div>)}
                  {m.sources.length > 0 && <ul className="mt-3 flex flex-wrap gap-2">{m.sources.map((s) => <li key={String(s.n)}><Link href={`/w/${company.slug}${s.path}`} className="inline-flex max-w-72 gap-1.5 truncate rounded-full bg-muted px-3 py-1 text-sm hover:bg-primary-soft"><b>{String(s.n)}</b><span className="truncate">{String(s.title)}</span></Link></li>)}</ul>}
                </li>
              ))}
              {asked && <Asked>{asked}</Asked>}
              {ask.isPending && <li role="status" className="text-muted-foreground">Looking through your work…</li>}
            </ol>
            <div ref={end} />
          </div>
        </div>
        <form className="mx-auto w-full max-w-3xl px-5 pb-5" onSubmit={(e) => { e.preventDefault(); submit(text); }}>
          <FormError>{ask.error && message(ask.error)}</FormError>
          <div className="mt-2 flex items-end gap-2 rounded-xl border border-input p-2 focus-within:border-primary">
            <textarea rows={1} aria-label="Ask the assistant" placeholder="Ask, or tell it what to arrange" maxLength={4000} disabled={off} value={text} onChange={(e) => setText(e.target.value)}
              className="field-sizing-content max-h-44 min-h-10 flex-1 resize-none bg-transparent px-3 py-2 outline-none placeholder:text-muted-foreground"
              onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) { e.preventDefault(); submit(text); } }} />
            <Button type="submit" size="icon" aria-label="Ask" disabled={!text.trim() || off} loading={ask.isPending}>{!ask.isPending && <SendHorizontal />}</Button>
          </div>
        </form>
      </div>
    </div>
  );
}

const Asked = ({ children }: { children: React.ReactNode }) => <li className="ml-auto w-fit max-w-[85%] rounded-xl bg-primary px-5 py-3 whitespace-pre-wrap text-primary-foreground">{children}</li>;

/** Plain text with [n] markers turned into links. Only markers with a real source become links. */
function Answer({ m, base }: { m: AssistantMessage; base: string }) {
  return m.content.replaceAll("**", "").split(/(\[\d+\])/g).map((part, i) => {
    const s = m.sources.find((x) => `[${x.n}]` === part);
    return s ? <Link key={i} href={`${base}${s.path}`} aria-label={`Source: ${s.title}`} className="mx-0.5 rounded-md bg-primary-soft px-1.5 text-sm font-bold text-primary hover:underline">{String(s.n)}</Link> : part;
  });
}
