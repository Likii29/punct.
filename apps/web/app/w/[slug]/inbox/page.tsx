"use client";

import Link from "next/link";
import { useState } from "react";
import { Bell, Plus, X } from "lucide-react";
import { Page } from "@/components/app-shell";
import { ProposalCard } from "@/components/proposal-card";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent } from "@/components/ui/dialog";
import { Field, FormError, Input } from "@/components/ui/field";
import { LoadError, LoadingRows } from "@/components/ui/misc";
import { api, message } from "@/lib/api";
import { useAction, useNotifications, useProposals, useScoped } from "@/lib/queries";
import type { NotificationList, Reminder } from "@/lib/types";
import { cn, fromLocal, when } from "@/lib/utils";
import { useWorkspace } from "@/lib/workspace";

const pathOf = (n: NotificationList["items"][number]) =>
  ({ commitment: `/ledger/${n.entity_id}`, meeting: `/meetings/${n.entity_id}`, conversation: `/messages/${n.entity_id}`, appointment: "/calendar", integration: "/integrations" })[n.entity_type ?? ""] ?? "/inbox";

export default function InboxPage() {
  const { me, company } = useWorkspace();
  const proposals = useProposals();
  const { data, error, refetch } = useNotifications();
  const reminders = useScoped<Reminder[]>("reminders", "/reminders");
  const [adding, setAdding] = useState(false);
  const read = useAction((base, ids: string[] | null) => api("POST", `${base}/notifications/read`, { ids }));
  const cancel = useAction((base, id: string) => api("DELETE", `${base}/reminders/${id}`), { success: "Reminder removed" });
  const items = data?.items.filter((n) => n.kind !== "proposal") ?? [];
  return (
    <Page title="Inbox" actions={<Button variant="outline" onClick={() => setAdding(true)}><Plus /> New reminder</Button>}>
      <div className="grid grid-cols-[minmax(0,1fr)] gap-11 @5xl:grid-cols-[minmax(0,1.5fr)_minmax(0,1fr)]">
        <section>
          <h2 className="text-2xl font-bold">Suggestions to approve</h2>
          <div className="mt-3 space-y-3">
            {proposals.error ? <LoadError error={proposals.error} retry={() => proposals.refetch()} /> : !proposals.data ? <LoadingRows rows={2} /> : !proposals.data.length
              ? <p className="text-muted-foreground">Nothing to approve. When Punct. spots a commitment, a meeting to arrange or something worth following up, it waits here for you.</p>
              : proposals.data.map((p) => <ProposalCard key={p.id} proposal={p} />)}
          </div>
          {!!reminders.data?.length && (
            <>
              <h2 className="mt-10 text-2xl font-bold">Your reminders</h2>
              <ul className="mt-2 divide-y border-y">{reminders.data.map((r) => <li key={r.id} className="flex items-center gap-3 py-2.5"><Bell className="size-4 text-primary" aria-hidden /><span className="flex-1">{r.body}<span className="block text-sm text-muted-foreground">{when(r.remind_at, me.timezone)}</span></span><Button variant="ghost" size="icon" aria-label={`Remove reminder: ${r.body}`} onClick={() => cancel.mutate(r.id)}><X /></Button></li>)}</ul>
            </>
          )}
        </section>
        <section>
          <div className="flex items-baseline justify-between"><h2 className="text-2xl font-bold">Notifications</h2>{!!data?.unread && <Button variant="link" size="inline" onClick={() => read.mutate(null)}>Mark all as read</Button>}</div>
          {error ? <LoadError error={error} retry={() => refetch()} /> : !data ? <LoadingRows /> : !items.length ? <p className="mt-3 text-muted-foreground">No notifications yet.</p> : (
            <ul className="mt-2">{items.map((n) => (
              <li key={n.id}>
                <Link href={`/w/${company.slug}${pathOf(n)}`} onClick={() => !n.read_at && read.mutate([n.id])} className="-mx-3 flex gap-3 rounded-lg px-3 py-2.5 hover:bg-muted">
                  <span className={cn("mt-2 size-2.5 shrink-0 rounded-[38%]", n.read_at ? "bg-transparent" : "bg-primary")} aria-label={n.read_at ? undefined : "Unread"} role={n.read_at ? undefined : "img"} />
                  <span className="min-w-0"><span className={cn("block text-pretty", !n.read_at && "font-semibold")}>{n.title}</span>{n.body && <span className="line-clamp-2 text-sm text-muted-foreground">{n.body}</span>}<span className="text-sm text-muted-foreground">{when(n.created_at, me.timezone)}</span></span>
                </Link>
              </li>
            ))}</ul>
          )}
        </section>
      </div>
      <Dialog open={adding} onOpenChange={setAdding}>{adding && <ReminderForm done={() => setAdding(false)} />}</Dialog>
    </Page>
  );
}

function ReminderForm({ done }: { done: () => void }) {
  const { me } = useWorkspace();
  const [f, setF] = useState({ body: "", at: "" });
  const save = useAction((base) => api("POST", `${base}/reminders`, { body: f.body, remind_at: fromLocal(f.at, me.timezone).toISOString() }), { success: "Reminder set", quietError: true, onSuccess: done });
  return (
    <DialogContent title="New reminder" description="Only you will see it.">
      <form className="space-y-5" onSubmit={(e) => { e.preventDefault(); save.mutate(undefined); }}>
        <Field label="Remind me to">{(p) => <Input {...p} required maxLength={500} value={f.body} onChange={(e) => setF({ ...f, body: e.target.value })} />}</Field>
        <Field label="When">{(p) => <Input {...p} type="datetime-local" required value={f.at} onChange={(e) => setF({ ...f, at: e.target.value })} />}</Field>
        <FormError>{save.error && message(save.error)}</FormError>
        <Button type="submit" loading={save.isPending}>Set reminder</Button>
      </form>
    </DialogContent>
  );
}
