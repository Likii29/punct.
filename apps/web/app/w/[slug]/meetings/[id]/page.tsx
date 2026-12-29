"use client";

import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useState } from "react";
import { ArrowLeft, Copy, Video } from "lucide-react";
import { toast } from "sonner";
import { Page } from "@/components/app-shell";
import { StatusMark } from "@/components/brand";
import { ConfirmDialog } from "@/components/confirm-dialog";
import { PeoplePicker } from "@/components/people-picker";
import { ProposalCard } from "@/components/proposal-card";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent } from "@/components/ui/dialog";
import { Field, FormError, Input } from "@/components/ui/field";
import { Avatar, LoadError, LoadingRows, Tag } from "@/components/ui/misc";
import { api, message } from "@/lib/api";
import { useAction, useMeeting, useScoped } from "@/lib/queries";
import type { MeetingDetail, Proposal } from "@/lib/types";
import { fromLocal, toLocal, when } from "@/lib/utils";
import { useWorkspace } from "@/lib/workspace";

export default function MeetingPage() {
  const { id } = useParams<{ id: string }>();
  const { company } = useWorkspace();
  const { data, error, refetch } = useMeeting(id);
  return (
    <Page className="max-w-5xl">
      <Link href={`/w/${company.slug}/meetings`} className="mb-5 inline-flex items-center gap-2 text-sm font-semibold text-muted-foreground hover:text-foreground"><ArrowLeft className="size-4" /> Meetings</Link>
      {error ? <LoadError error={error} retry={() => refetch()} /> : !data ? <LoadingRows /> : <Detail m={data} />}
    </Page>
  );
}

const KINDS = [["decision", "Decisions"], ["question", "Unresolved questions"], ["follow_up", "Follow-ups"], ["note", "Notes"]] as const;
const RESPONSE: Record<string, string> = { accepted: "Coming", declined: "Not coming", tentative: "Maybe", pending: "No answer yet" };

function Detail({ m }: { m: MeetingDetail }) {
  const { me, company, viewer } = useWorkspace();
  const router = useRouter();
  const host = m.host_id === viewer.member_id;
  const open = m.status === "scheduled" || m.status === "live";
  const [changing, setChanging] = useState(false);
  const [cancelling, setCancelling] = useState(false);
  const respond = useAction((base, response: string) => api("POST", `${base}/meetings/${m.id}/respond`, { response }));
  const cancel = useAction((base) => api("POST", `${base}/meetings/${m.id}/cancel`), { success: "Meeting cancelled", onSuccess: () => router.push(`/w/${company.slug}/meetings`) });
  const summarize = useAction((base) => api("POST", `${base}/meetings/${m.id}/summarize`), { success: "Writing the summary" });
  const proposals = useScoped<Proposal[]>(["proposals", "meeting", m.id], `/proposals?meeting_id=${m.id}`);
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(m.guest_link!);
      toast.success("Guest link copied");
    } catch {
      toast.error("Your browser blocked copying. Allow clipboard access and try again.");
    }
  };
  return (
    <>
      <header>
        <p className="flex flex-wrap items-center gap-2 font-semibold">{m.status === "live" ? <span className="text-success">Happening now</span> : m.status === "cancelled" ? <span className="text-destructive">Cancelled</span> : when(m.started_at ?? m.starts_at, me.timezone)}{m.source === "zoom" && <Tag>Zoom</Tag>}{m.transcription_enabled && <Tag tone="primary">Transcribed</Tag>}</p>
        <h1 className="mt-2 text-4xl font-extrabold sm:text-5xl">{m.title}</h1>
        {m.agenda && <p className="mt-3 max-w-prose whitespace-pre-wrap text-muted-foreground">{m.agenda}</p>}
        {open && (
          <div className="mt-6 flex flex-wrap gap-2">
            <Button asChild size="lg"><Link href={`/w/${company.slug}/meetings/${m.id}/room`}><Video className="size-4" /> {m.status === "live" ? "Join" : "Open meeting room"}</Link></Button>
            {m.guest_link && <Button size="lg" variant="outline" onClick={copy}><Copy /> Copy guest link</Button>}
            {!host && m.my_response !== "accepted" && <Button size="lg" variant="outline" onClick={() => respond.mutate("accepted")}>I&apos;ll be there</Button>}
            {!host && m.my_response !== "declined" && <Button size="lg" variant="ghost" onClick={() => respond.mutate("declined")}>Can&apos;t make it</Button>}
            {host && <Button size="lg" variant="ghost" onClick={() => setChanging(true)}>Change</Button>}
            {host && m.status === "scheduled" && <Button size="lg" variant="ghost" onClick={() => setCancelling(true)}>Cancel meeting</Button>}
          </div>
        )}
      </header>
      <div className="mt-10 grid grid-cols-[minmax(0,1fr)] gap-10 @4xl:grid-cols-[minmax(0,1.8fr)_minmax(0,1fr)]">
        <div className="space-y-9">
          {m.status === "ended" && (m.overview ? (
            <section className="rounded-xl bg-primary-soft p-6"><h2 className="text-2xl font-bold">Summary</h2><p className="mt-2 text-lg leading-relaxed text-pretty">{m.overview}</p><p className="mt-3 text-sm text-muted-foreground">Written by AI from the transcript. Check anything important.</p></section>
          ) : m.analysis_pending ? <section role="status" className="rounded-xl bg-muted p-6"><p className="font-semibold">Writing the summary…</p><p className="text-sm text-muted-foreground">It appears here when it&apos;s ready.</p></section>
            : m.transcript.length > 0 && m.can_transcribe ? <Button variant="outline" loading={summarize.isPending} onClick={() => summarize.mutate(undefined)}>Write a summary</Button>
            : <p className="text-muted-foreground">There&apos;s no summary, because this meeting wasn&apos;t transcribed.</p>)}
          {!!proposals.data?.length && <section><h2 className="text-2xl font-bold">Confirm what you agreed to</h2><div className="mt-3 space-y-3">{proposals.data.map((p) => <ProposalCard key={p.id} proposal={p} />)}</div></section>}
          {m.commitments.length > 0 && (
            <section>
              <h2 className="text-2xl font-bold">Commitments</h2>
              <ul className="mt-2">{m.commitments.map((c) => <li key={c.id}><Link href={`/w/${company.slug}/ledger/${c.id}`} className="-mx-3 flex items-center gap-3 rounded-lg px-3 py-2.5 hover:bg-muted"><StatusMark status={c.status} /><span className="flex-1 font-semibold">{c.title}<span className="block text-sm font-normal text-muted-foreground">{c.responsible_name}</span></span><span className="text-sm text-muted-foreground">{c.due_at ? when(c.due_at, me.timezone) : ""}</span></Link></li>)}</ul>
            </section>
          )}
          {KINDS.map(([kind, title]) => {
            const items = m.notes.filter((n) => n.kind === kind);
            return items.length > 0 && <section key={kind}><h2 className="text-2xl font-bold">{title}</h2><ul className="mt-2 list-disc space-y-1.5 pl-5">{items.map((n) => <li key={n.id}>{n.content}{n.author && <span className="text-sm text-muted-foreground"> {n.author}</span>}</li>)}</ul></section>;
          })}
          {m.transcript.length > 0 && (
            <details className="rounded-xl bg-muted p-5">
              <summary className="cursor-pointer font-display text-xl font-bold">Transcript</summary>
              <dl className="mt-4 space-y-3">{m.transcript.map((t) => <div key={t.id} className="grid gap-x-4 sm:grid-cols-[9rem_1fr]"><dt className="font-semibold">{t.speaker_name} <span className="text-sm font-normal text-muted-foreground tabular-nums">{Math.floor(t.starts_ms / 60000)}:{String(Math.floor(t.starts_ms / 1000) % 60).padStart(2, "0")}</span></dt><dd>{t.content}</dd></div>)}</dl>
            </details>
          )}
        </div>
        <aside>
          <h2 className="text-lg font-bold">People</h2>
          <ul className="mt-2">{m.participants.map((p) => <li key={p.id} className="flex items-center gap-3 py-2"><Avatar name={p.name} /><span><span className="font-semibold">{p.name}</span><span className="block text-sm text-muted-foreground">{p.member_id === m.host_id ? "Host" : !p.member_id ? "Guest" : p.joined ? "In the meeting" : open ? RESPONSE[p.response] : ""}</span></span></li>)}</ul>
        </aside>
      </div>
      <Dialog open={changing} onOpenChange={setChanging}>{changing && <ChangeForm m={m} done={() => setChanging(false)} />}</Dialog>
      <ConfirmDialog open={cancelling} onOpenChange={setCancelling} title="Cancel this meeting?" action="Cancel meeting" pending={cancel.isPending} onConfirm={() => cancel.mutate(undefined)}>Everyone invited will be told.</ConfirmDialog>
    </>
  );
}

function ChangeForm({ m, done }: { m: MeetingDetail; done: () => void }) {
  const { me } = useWorkspace();
  const before = toLocal(m.starts_at, me.timezone);
  const [title, setTitle] = useState(m.title);
  const [start, setStart] = useState(before);
  const [people, setPeople] = useState<string[]>([]);
  const save = useAction((base) => api("PATCH", `${base}/meetings/${m.id}`, { title, add_member_ids: people, ...(start !== before ? { starts_at: fromLocal(start, me.timezone).toISOString() } : {}) }), { quietError: true, success: "Meeting updated", onSuccess: done });
  return (
    <DialogContent title="Change meeting">
      <form className="space-y-5" onSubmit={(e) => { e.preventDefault(); save.mutate(undefined); }}>
        <Field label="Title">{(p) => <Input {...p} required maxLength={160} value={title} onChange={(e) => setTitle(e.target.value)} />}</Field>
        {m.status === "scheduled" && <Field label="Starts" hint="A new time asks everyone to answer again.">{(p) => <Input {...p} type="datetime-local" required value={start} onChange={(e) => setStart(e.target.value)} />}</Field>}
        <PeoplePicker label="Invite more teammates" value={people} onChange={setPeople} exclude={m.participants.map((p) => p.member_id ?? "")} />
        <FormError>{save.error && message(save.error)}</FormError>
        <Button type="submit" loading={save.isPending}>Save changes</Button>
      </form>
    </DialogContent>
  );
}
