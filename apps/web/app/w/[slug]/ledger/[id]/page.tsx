"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { useRef, useState } from "react";
import { ArrowLeft, ExternalLink, FileText, Link2, MessageSquare, Paperclip } from "lucide-react";
import { toast } from "sonner";
import { Page } from "@/components/app-shell";
import { MARKS, StatusTag } from "@/components/brand";
import { CommitmentDialog } from "@/components/ledger/commitment-dialog";
import { useUpload } from "@/components/messages/composer";
import { Button } from "@/components/ui/button";
import { Dialog, DialogClose, DialogContent } from "@/components/ui/dialog";
import { Field, FormError, Input, Textarea } from "@/components/ui/field";
import { LoadError, LoadingRows, Tag } from "@/components/ui/misc";
import { api, message } from "@/lib/api";
import { useAction, useScoped } from "@/lib/queries";
import type { CommitmentDetail } from "@/lib/types";
import { fromLocal, overdueBy, toLocal, when } from "@/lib/utils";
import { useWorkspace } from "@/lib/workspace";

const ACTION: Record<string, { label: string; variant?: "outline" | "ghost" }> = {
  confirm: { label: "Confirm" }, complete: { label: "Mark as done" }, start: { label: "Start", variant: "outline" }, reschedule: { label: "Reschedule", variant: "outline" },
  reopen: { label: "Reopen", variant: "outline" }, dispute: { label: "This isn't right", variant: "ghost" }, cancel: { label: "Cancel it", variant: "ghost" },
};
const SOURCE: Record<string, string> = { manual: "Added by hand", meeting: "A meeting", message: "A message", assistant: "The AI assistant", gmail: "An email", whatsapp: "WhatsApp", zoom: "A Zoom meeting", extension: "The Chrome extension" };

export default function CommitmentPage() {
  const { id } = useParams<{ id: string }>();
  const { company } = useWorkspace();
  const { data: c, error, refetch } = useScoped<CommitmentDetail>(["commitment", id], `/commitments/${id}`);
  return (
    <Page className="max-w-5xl">
      <Link href={`/w/${company.slug}/ledger`} className="mb-5 inline-flex items-center gap-2 text-sm font-semibold text-muted-foreground hover:text-foreground"><ArrowLeft className="size-4" /> Promise Ledger</Link>
      {error ? <LoadError error={error} retry={() => refetch()} /> : !c ? <LoadingRows /> : <Detail c={c} />}
    </Page>
  );
}

function Detail({ c }: { c: CommitmentDetail }) {
  const { me, company } = useWorkspace();
  const [asking, setAsking] = useState<"complete" | "reschedule" | "dispute" | "cancel" | null>(null);
  const [editing, setEditing] = useState(false);
  const [note, setNote] = useState("");
  const act = useAction((base, action: string) => api("POST", `${base}/commitments/${c.id}/actions`, { action }));
  const addNote = useAction((base, body: string) => api("POST", `${base}/commitments/${c.id}/notes`, { note: body }), { onSuccess: () => setNote("") });
  const order = ["confirm", "complete", "reopen", "start", "reschedule", "dispute", "cancel"].filter((a) => c.actions.includes(a));
  const facts: [string, React.ReactNode][] = [
    ["Responsible", c.responsible_name ?? "No one yet"],
    ["Asked for by", c.requested_by_name ?? "Nobody else"],
    ...(c.expected_by_name ? [["Expected by", c.expected_by_name] as [string, string]] : []),
    ["Due", c.due_at ? <span key="d">{when(c.due_at, me.timezone)}{c.status === "overdue" && <span className="font-semibold text-destructive"> ({overdueBy(c.due_at)})</span>}</span> : "No deadline"],
    ["Made", when(c.created_at, me.timezone)],
    ["Came from", SOURCE[c.source] ?? c.source],
    ...(c.project_name ? [["Project", c.project_name] as [string, string]] : []),
    ...(c.ai_confidence ? [["AI confidence", `${Math.round(c.ai_confidence * 100)}%`] as [string, string]] : []),
  ];
  return (
    <>
      <header>
        <div className="flex flex-wrap items-center gap-3"><StatusTag status={c.status} />{c.priority !== "normal" && c.priority !== "low" && <Tag tone={c.priority === "urgent" ? "danger" : "warning"}>{c.priority === "urgent" ? "Urgent" : "High priority"}</Tag>}<span className="text-sm text-muted-foreground">No. {c.ref_number}</span></div>
        <h1 className="mt-3 text-4xl font-extrabold sm:text-5xl">{c.title}</h1>
        {c.description && <p className="mt-3 max-w-prose whitespace-pre-wrap text-muted-foreground">{c.description}</p>}
        <div className="mt-6 flex flex-wrap gap-2">
          {order.map((a) => (
            <Button key={a} variant={ACTION[a].variant} loading={act.isPending && act.variables === a} disabled={act.isPending}
              onClick={() => (a === "complete" || a === "reschedule" || a === "dispute" || a === "cancel" ? setAsking(a) : act.mutate(a))}>{ACTION[a].label}</Button>
          ))}
          {c.can_edit && <Button variant="ghost" onClick={() => setEditing(true)}>Edit</Button>}
        </div>
      </header>
      <div className="mt-10 grid grid-cols-[minmax(0,1fr)] gap-10 @4xl:grid-cols-[minmax(0,1.6fr)_minmax(0,1fr)]">
        <div className="space-y-10">
          {(c.source_quote || c.source_link) && (
            <section className="rounded-xl bg-primary-soft p-5">
              <h2 className="text-xl font-bold">Where it was said</h2>
              {c.source_quote && <blockquote className="mt-2 text-lg text-pretty whitespace-pre-wrap">“{c.source_quote}”</blockquote>}
              {c.source_link && (c.source_link.path
                ? <Link href={`/w/${company.slug}${c.source_link.path}`} className="mt-3 inline-flex items-center gap-2 font-semibold text-primary hover:underline">{c.source_link.label}</Link>
                : c.source_link.url ? <a href={c.source_link.url} target="_blank" rel="noopener noreferrer" className="mt-3 inline-flex items-center gap-2 font-semibold text-primary hover:underline">{c.source_link.label} <ExternalLink className="size-4" /></a>
                : <p className="mt-3 text-sm text-muted-foreground">{c.source_link.label}</p>)}
            </section>
          )}
          <EvidenceList c={c} />
          <section>
            <h2 className="text-xl font-bold">History</h2>
            <ol className="mt-3 space-y-4 border-l-2 pl-5">
              {c.events.map((e) => (
                <li key={e.id} className="relative before:absolute before:top-2 before:-left-[1.6rem] before:size-2.5 before:rounded-[38%] before:bg-input">
                  <p>{describe(e, me.timezone)}</p>
                  {e.note && !["reminder", "escalation"].includes(e.kind) && <p className="mt-1 w-fit max-w-prose rounded-md bg-muted px-3 py-1.5 whitespace-pre-wrap">{e.note}</p>}
                  <time dateTime={e.created_at} className="text-sm text-muted-foreground">{when(e.created_at, me.timezone)}</time>
                </li>
              ))}
            </ol>
            <form className="mt-5 flex gap-2" onSubmit={(e) => { e.preventDefault(); if (note.trim()) addNote.mutate(note.trim()); }}>
              <Input aria-label="Add a note" placeholder="Add a note for everyone involved" maxLength={2000} value={note} onChange={(e) => setNote(e.target.value)} />
              <Button type="submit" variant="outline" disabled={!note.trim()} loading={addNote.isPending}>Add note</Button>
            </form>
          </section>
        </div>
        <aside className="space-y-8">
          <dl className="space-y-3">{facts.map(([k, v]) => <div key={k}><dt className="text-sm text-muted-foreground">{k}</dt><dd className="font-semibold">{v}</dd></div>)}</dl>
          <section>
            <h2 className="text-lg font-bold">Reminders</h2>
            {!c.reminders.length ? <p className="mt-1 text-sm text-muted-foreground">None set.</p> : (
              <ul className="mt-1 text-sm">{c.reminders.map((r) => <li key={r.remind_at} className="py-1">{r.sent_at ? `Sent ${when(r.sent_at, me.timezone)}` : when(r.remind_at, me.timezone)}</li>)}</ul>
            )}
          </section>
        </aside>
      </div>
      <Dialog open={!!asking} onOpenChange={(o) => !o && setAsking(null)}>{asking && <ActionForm c={c} action={asking} done={() => setAsking(null)} />}</Dialog>
      <CommitmentDialog open={editing} onOpenChange={setEditing} existing={c} />
    </>
  );
}

function describe(e: CommitmentDetail["events"][number], tz: string) {
  const who = e.actor_name ?? "Punct.";
  const label = (s: string | null) => (s && MARKS[s] ? MARKS[s].label.toLowerCase() : s);
  const date = (s: string | null) => (s ? when(new Date(s.replace(" ", "T").replace(/([+-]\d\d)$/, "$1:00")).toISOString(), tz) : "no deadline");
  switch (e.kind) {
    case "created": return `${who} recorded this`;
    case "status": return `${who} changed it to ${label(e.to_value)}`;
    case "due_date": return `${who} moved the deadline from ${date(e.from_value)} to ${date(e.to_value)}`;
    case "reassigned": return `${who} moved it from ${e.from_value ?? "no one"} to ${e.to_value ?? "no one"}`;
    case "evidence": return `${who} added evidence`;
    case "reminder": return e.note ?? "Reminder sent";
    case "escalation": return "Raised with their manager or administrators";
    default: return `${who} wrote`;
  }
}

function EvidenceList({ c }: { c: CommitmentDetail }) {
  const { company } = useWorkspace();
  const icon = { link: Link2, file: FileText, message: MessageSquare, note: FileText };
  if (!c.evidence.length) return null;
  return (
    <section>
      <h2 className="text-xl font-bold">Evidence</h2>
      <ul className="mt-2">
        {c.evidence.map((e) => {
          const Icon = icon[e.kind];
          const text = e.file_name ?? (e.kind === "message" ? "A message" : e.url) ?? e.note;
          return (
            <li key={e.id} className="flex items-start gap-3 py-2">
              <Icon className="mt-1 size-4 text-primary" aria-hidden />
              <span className="min-w-0">
                {e.url ? (e.url.startsWith("/") ? <Link className="font-semibold text-primary hover:underline" href={`/w/${company.slug}${e.url}`}>{text}</Link> : <a className="font-semibold break-all text-primary hover:underline" href={e.url} target="_blank" rel="noopener noreferrer">{text}</a>) : <span>{text}</span>}
                <span className="block text-sm text-muted-foreground">{e.added_by_name}{e.note && e.kind !== "note" && `: ${e.note}`}</span>
              </span>
            </li>
          );
        })}
      </ul>
    </section>
  );
}

const COPY = {
  complete: { title: "Mark as done", action: "Mark as done", note: "Note" },
  reschedule: { title: "Choose a new deadline", action: "Reschedule", note: "What changed" },
  dispute: { title: "What isn't right?", action: "Send", note: "Tell them what's wrong" },
  cancel: { title: "Cancel this commitment?", action: "Cancel commitment", note: "Reason" },
};

function ActionForm({ c, action, done }: { c: CommitmentDetail; action: keyof typeof COPY; done: () => void }) {
  const { me } = useWorkspace();
  const upload = useUpload();
  const picker = useRef<HTMLInputElement>(null);
  const [note, setNote] = useState("");
  const [link, setLink] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const [due, setDue] = useState(() => (c.due_at && Date.parse(c.due_at) > Date.now() ? toLocal(c.due_at, me.timezone) : ""));
  const run = useAction(async (base) => {
    const path = `${base}/commitments/${c.id}`;
    if (link) await api("POST", `${path}/evidence`, { kind: "link", url: /^https?:\/\//.test(link) ? link : `https://${link}` });
    if (file) await api("POST", `${path}/evidence`, { kind: "file", attachment_id: (await upload(file)).id });
    await api("POST", `${path}/actions`, { action, note: note || null, due_at: action === "reschedule" ? fromLocal(due, me.timezone).toISOString() : null });
  }, { quietError: true, onSuccess: () => { done(); if (action === "complete") toast.success("Done. Full stop."); } });
  const required = action === "dispute" || action === "cancel";
  return (
    <DialogContent title={COPY[action].title}>
      <form className="space-y-5" onSubmit={(e) => { e.preventDefault(); run.mutate(undefined); }}>
        {action === "reschedule" && <Field label="New deadline">{(p) => <Input {...p} type="datetime-local" required value={due} onChange={(e) => setDue(e.target.value)} />}</Field>}
        <Field label={COPY[action].note} optional={!required}>{(p) => <Textarea {...p} required={required} maxLength={2000} value={note} onChange={(e) => setNote(e.target.value)} />}</Field>
        {action === "complete" && (
          <>
            <Field label="Link to the finished work" optional>{(p) => <Input {...p} inputMode="url" placeholder="docs.example.com/proposal" value={link} onChange={(e) => setLink(e.target.value)} />}</Field>
            <input ref={picker} type="file" hidden onChange={(e) => setFile(e.target.files?.[0] ?? null)} />
            <Button variant="outline" onClick={() => picker.current?.click()}><Paperclip /> {file ? file.name : "Attach a file"}</Button>
          </>
        )}
        <FormError>{run.error && message(run.error)}</FormError>
        <div className="flex justify-end gap-2">
          <DialogClose asChild><Button variant="ghost">Go back</Button></DialogClose>
          <Button type="submit" variant={action === "cancel" ? "destructive" : "default"} loading={run.isPending}>{COPY[action].action}</Button>
        </div>
      </form>
    </DialogContent>
  );
}
