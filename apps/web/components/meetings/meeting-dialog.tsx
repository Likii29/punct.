"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";
import { PeoplePicker } from "@/components/people-picker";
import { Button } from "@/components/ui/button";
import { Dialog, DialogClose, DialogContent } from "@/components/ui/dialog";
import { Field, FormError, Input, Select, Textarea } from "@/components/ui/field";
import { Switch } from "@/components/ui/switch";
import { api, message } from "@/lib/api";
import { useAction, useServer } from "@/lib/queries";
import type { Meeting } from "@/lib/types";
import { fromLocal } from "@/lib/utils";
import { useWorkspace } from "@/lib/workspace";

export const LENGTHS = [15, 30, 45, 60, 90, 120];

export function MeetingDialog({ open, onOpenChange, now }: { open: boolean; onOpenChange: (o: boolean) => void; now?: boolean }) {
  return <Dialog open={open} onOpenChange={onOpenChange}>{open && <Form now={now} />}</Dialog>;
}

function Form({ now }: { now?: boolean }) {
  const { company, me } = useWorkspace();
  const router = useRouter();
  const server = useServer();
  const [f, setF] = useState({ title: "", agenda: "", start: "", minutes: 30 });
  const [people, setPeople] = useState<string[]>([]);
  const [transcribe, setTranscribe] = useState(false);
  const create = useAction((base) => api<Meeting>("POST", `${base}/meetings`, {
    title: f.title, agenda: f.agenda || null, member_ids: people, duration_minutes: f.minutes, transcription: transcribe,
    starts_at: now ? null : fromLocal(f.start, me.timezone).toISOString(),
  }), { quietError: true, onSuccess: (m) => router.push(`/w/${company.slug}/meetings/${m.id}`) });
  return (
    <DialogContent title={now ? "Start a meeting" : "Schedule a meeting"} className="max-w-lg">
      <form className="space-y-5" onSubmit={(e) => { e.preventDefault(); create.mutate(undefined); }}>
        <Field label="Title">{(p) => <Input {...p} required maxLength={160} value={f.title} onChange={(e) => setF({ ...f, title: e.target.value })} />}</Field>
        <div className="grid gap-5 sm:grid-cols-2">
          {!now && <Field label="Starts">{(p) => <Input {...p} type="datetime-local" required value={f.start} onChange={(e) => setF({ ...f, start: e.target.value })} />}</Field>}
          <Field label="Length">{(p) => <Select {...p} value={f.minutes} onChange={(e) => setF({ ...f, minutes: Number(e.target.value) })}>{LENGTHS.map((m) => <option key={m} value={m}>{m} minutes</option>)}</Select>}</Field>
        </div>
        <Field label="Agenda" optional>{(p) => <Textarea {...p} maxLength={2000} value={f.agenda} onChange={(e) => setF({ ...f, agenda: e.target.value })} />}</Field>
        <PeoplePicker label="Invite teammates" value={people} onChange={setPeople} />
        <label className="flex items-center justify-between gap-6 rounded-lg bg-muted p-4">
          <span><span className="font-semibold">Transcribe and summarize</span><span className="block text-sm text-muted-foreground">{server.data && !server.data.ai ? "Needs AI, which isn't connected or is turned off." : "Everyone is told and has to agree before joining."}</span></span>
          <Switch checked={transcribe} onCheckedChange={setTranscribe} disabled={!server.data?.ai} />
        </label>
        <FormError>{create.error && message(create.error)}</FormError>
        <div className="flex justify-end gap-2">
          <DialogClose asChild><Button variant="ghost">Cancel</Button></DialogClose>
          <Button type="submit" loading={create.isPending || create.isSuccess}>{now ? "Start meeting" : "Schedule meeting"}</Button>
        </div>
      </form>
    </DialogContent>
  );
}
