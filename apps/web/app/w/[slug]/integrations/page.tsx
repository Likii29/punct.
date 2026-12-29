"use client";

import { useState } from "react";
import { CalendarDays, Mail, MessageCircle, Puzzle, Video, type LucideIcon } from "lucide-react";
import { Page } from "@/components/app-shell";
import { ConfirmDialog } from "@/components/confirm-dialog";
import { Button } from "@/components/ui/button";
import { Dialog, DialogClose, DialogContent } from "@/components/ui/dialog";
import { Field, FormError, Input } from "@/components/ui/field";
import { LoadError, LoadingRows, Tag } from "@/components/ui/misc";
import { api, message } from "@/lib/api";
import { useAction, useServer } from "@/lib/queries";
import type { ServerStatus } from "@/lib/types";
import { when } from "@/lib/utils";
import { useWorkspace } from "@/lib/workspace";

type Item = ServerStatus["integrations"][number];
const ABOUT: Record<Item["provider"], { name: string; icon: LucideIcon; text: string }> = {
  gmail: { name: "Gmail", icon: Mail, text: "Finds commitments and deadlines in your email, and sends replies you approve. Only you can see your mail." },
  google_calendar: { name: "Google Calendar", icon: CalendarDays, text: "Shows your events, avoids clashes when finding times, and adds confirmed appointments. Teammates see only that you're busy." },
  zoom: { name: "Zoom", icon: Video, text: "Brings in transcripts of cloud-recorded meetings, then summarizes them and finds commitments." },
  whatsapp: { name: "WhatsApp Business", icon: MessageCircle, text: "Reads messages sent to your company's business number. Personal WhatsApp chats are never read." },
};

export default function IntegrationsPage() {
  const { me } = useWorkspace();
  const { data, error, refetch } = useServer();
  const [removing, setRemoving] = useState<Item | null>(null);
  const [whatsapp, setWhatsapp] = useState(false);
  const connect = useAction((base, p: string) => api<{ url: string }>("POST", `${base}/integrations/${p}/connect`), { onSuccess: (r) => window.location.assign(r.url) });
  const remove = useAction((base, id: string) => api("DELETE", `${base}/integrations/${id}`), { success: "Disconnected", onSuccess: () => setRemoving(null) });
  return (
    <Page title="Integrations">
      {error ? <LoadError error={error} retry={() => refetch()} /> : !data ? <LoadingRows /> : (
        <>
          <ul className="grid gap-3 @4xl:grid-cols-2">
            {data.integrations.map((i) => {
              const a = ABOUT[i.provider];
              const start = () => (i.provider === "whatsapp" ? setWhatsapp(true) : connect.mutate(i.provider));
              return (
                <li key={i.provider} className="flex flex-col rounded-xl bg-muted p-6">
                  <div className="flex items-center gap-3"><span className="grid size-11 place-items-center rounded-[38%] bg-background text-primary"><a.icon className="size-5" aria-hidden /></span><h2 className="text-2xl font-bold">{a.name}</h2>
                    {i.status === "connected" && <Tag tone="success">Connected</Tag>}{i.status === "needs_attention" && <Tag tone="danger">Connect again</Tag>}</div>
                  <p className="mt-3 flex-1 text-pretty text-muted-foreground">{a.text}</p>
                  {i.id && <p className="mt-3 text-sm"><b>{i.account_label}</b><span className="block text-muted-foreground">{i.last_error ?? (i.last_synced_at ? `Last checked ${when(i.last_synced_at, me.timezone)}` : "Waiting for the first check")}</span></p>}
                  <div className="mt-4 flex gap-2">
                    {!i.can_manage ? <p className="text-sm text-muted-foreground">An administrator connects this for the whole company.</p>
                      : !i.available ? <p className="text-sm text-muted-foreground">Not set up on this server yet. Whoever runs Punct. adds the credentials described in the setup guide.</p>
                      : <>{i.status !== "connected" && <Button loading={connect.isPending && connect.variables === i.provider} onClick={start}>{i.id ? "Connect again" : `Connect ${a.name}`}</Button>}{i.id && <Button variant="outline" onClick={() => setRemoving(i)}>Disconnect</Button>}</>}
                  </div>
                </li>
              );
            })}
            <li className="flex flex-col rounded-xl bg-primary-soft p-6 @4xl:col-span-2">
              <div className="flex items-center gap-3"><span className="grid size-11 place-items-center rounded-[38%] bg-background text-primary"><Puzzle className="size-5" aria-hidden /></span><h2 className="text-2xl font-bold">Chrome extension</h2></div>
              <p className="mt-3 max-w-prose text-pretty text-muted-foreground">Capture a commitment from any page, set reminders and get notified while you work elsewhere. Install it in Chrome, then press Connect in the extension.</p>
            </li>
          </ul>
          <section className="mt-10">
            <h2 className="text-2xl font-bold">This server</h2>
            <dl className="mt-3 grid gap-x-10 gap-y-2 sm:grid-cols-2">
              {([["AI", data.ai, "On", "Off, or no AI key"], ["Video meetings", data.video, "Ready", "Not set up"], ["Recording", data.recording, "Ready", "Not set up"], ["Outgoing email", data.email, "Ready", "Not set up, so links are shared by hand"]] as const).map(([k, on, yes, no]) => <div key={k} className="flex justify-between gap-4 border-b py-2"><dt className="font-semibold">{k}</dt><dd className={on ? "text-success" : "text-muted-foreground"}>{on ? yes : no}</dd></div>)}
            </dl>
          </section>
        </>
      )}
      <ConfirmDialog open={!!removing} onOpenChange={(o) => !o && setRemoving(null)} title={`Disconnect ${removing ? ABOUT[removing.provider].name : ""}?`} action="Disconnect" pending={remove.isPending} onConfirm={() => removing?.id && remove.mutate(removing.id)}>
        Punct. forgets the account and deletes the messages it copied from it. Commitments you already made stay.
      </ConfirmDialog>
      <Dialog open={whatsapp} onOpenChange={setWhatsapp}>{whatsapp && <WhatsAppForm done={() => setWhatsapp(false)} />}</Dialog>
    </Page>
  );
}

function WhatsAppForm({ done }: { done: () => void }) {
  const [f, setF] = useState({ phone_number_id: "", access_token: "" });
  const save = useAction((base, body: typeof f) => api("POST", `${base}/integrations/whatsapp`, body), { success: "WhatsApp connected", quietError: true, onSuccess: done });
  return (
    <DialogContent title="Connect WhatsApp Business" description="Both values are in Meta's developer console, under WhatsApp, API setup. Use a permanent system user token.">
      <form className="space-y-5" onSubmit={(e) => { e.preventDefault(); save.mutate(f); }}>
        <Field label="Phone number ID" hint="Digits only. This isn't the phone number itself.">{(p) => <Input {...p} required inputMode="numeric" pattern="\d{5,30}" value={f.phone_number_id} onChange={(e) => setF({ ...f, phone_number_id: e.target.value.trim() })} />}</Field>
        <Field label="Access token" hint="Stored encrypted. It can't be viewed again here.">{(p) => <Input {...p} required type="password" autoComplete="off" value={f.access_token} onChange={(e) => setF({ ...f, access_token: e.target.value.trim() })} />}</Field>
        <FormError>{save.error && message(save.error)}</FormError>
        <div className="flex justify-end gap-2"><DialogClose asChild><Button variant="ghost">Cancel</Button></DialogClose><Button type="submit" loading={save.isPending}>Connect</Button></div>
      </form>
    </DialogContent>
  );
}
