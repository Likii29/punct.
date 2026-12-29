"use client";

import { useState } from "react";
import { z } from "zod";
import { InviteLinks } from "@/components/team/invite-links";
import { LENGTHS } from "@/components/meetings/meeting-dialog";
import { PeoplePicker } from "@/components/people-picker";
import { Button } from "@/components/ui/button";
import { Dialog, DialogClose, DialogContent } from "@/components/ui/dialog";
import { Field, FormError, Input, Select, Textarea } from "@/components/ui/field";
import { LoadError, LoadingRows } from "@/components/ui/misc";
import { api, message } from "@/lib/api";
import { useAction, useScoped } from "@/lib/queries";
import type { Appointment, AppointmentCreated, InviteResult } from "@/lib/types";
import { fromLocal, toLocal, when } from "@/lib/utils";
import { useWorkspace } from "@/lib/workspace";

export function AppointmentDialog({ open, onOpenChange }: { open: boolean; onOpenChange: (o: boolean) => void }) {
  return <Dialog open={open} onOpenChange={onOpenChange}>{open && <Form />}</Dialog>;
}

function Form() {
  const { me } = useWorkspace();
  const tz = me.timezone;
  const [f, setF] = useState({ title: "", start: "", minutes: 30, location: "", description: "", guests: "" });
  const [people, setPeople] = useState<string[]>([]);
  const [invalid, setInvalid] = useState("");
  const set = (k: keyof typeof f) => (e: { target: { value: string } }) => setF((x) => ({ ...x, [k]: k === "minutes" ? Number(e.target.value) : e.target.value }));
  const suggest = useAction((base) => {
    const from = new Date();
    return api<string[]>("POST", `${base}/calendar/slots`, { member_ids: people, start: from.toISOString(), end: new Date(from.getTime() + 7 * 86_400_000).toISOString(), duration_minutes: f.minutes });
  });
  const create = useAction((base, guest_emails: string[]) => api<AppointmentCreated>("POST", `${base}/appointments`, {
    title: f.title, starts_at: fromLocal(f.start, tz).toISOString(), duration_minutes: f.minutes, location: f.location || null, description: f.description, member_ids: people, guest_emails,
  }), { quietError: true });
  if (create.data) {
    const invites = create.data.guest_invites.map((g) => ({ ...g, ok: true, error: null })) as InviteResult[];
    return (
      <DialogContent title="Appointment created" className="max-w-lg">
        <p>{create.data.appointment.title}, {when(create.data.appointment.starts_at, tz)}.{create.data.conflict && <span className="font-semibold text-destructive"> Someone is already busy then.</span>}</p>
        {invites.length > 0 && <div className="mt-4"><InviteLinks results={invites} lasting="Each link is for one guest, and works until the appointment." /></div>}
        <div className="mt-5 flex justify-end"><DialogClose asChild><Button>Done</Button></DialogClose></div>
      </DialogContent>
    );
  }
  return (
    <DialogContent title="New appointment" className="max-w-lg">
      <form className="space-y-5" onSubmit={(e) => {
        e.preventDefault();
        const guests = [...new Set(f.guests.split(/[\s,;]+/).filter(Boolean))];
        const bad = guests.filter((g) => !z.email().safeParse(g).success);
        if (bad.length) return setInvalid(`Check ${bad.join(", ")}.`);
        setInvalid("");
        create.mutate(guests);
      }}>
        <Field label="Title">{(p) => <Input {...p} required minLength={2} maxLength={160} value={f.title} onChange={set("title")} />}</Field>
        <PeoplePicker label="Teammates" value={people} onChange={setPeople} />
        <Field label="Guests outside the company" optional hint="Email addresses. Each guest gets a link to accept or decline." error={invalid}>{(p) => <Input {...p} value={f.guests} onChange={set("guests")} />}</Field>
        <div className="grid gap-5 sm:grid-cols-2">
          <Field label="Starts">{(p) => <Input {...p} type="datetime-local" required value={f.start} onChange={set("start")} />}</Field>
          <Field label="Length">{(p) => <Select {...p} value={f.minutes} onChange={set("minutes")}>{LENGTHS.map((m) => <option key={m} value={m}>{m} minutes</option>)}</Select>}</Field>
        </div>
        <div>
          <Button variant="outline" size="sm" loading={suggest.isPending} onClick={() => suggest.mutate(undefined)}>Find times when everyone is free</Button>
          {suggest.data && (suggest.data.length ? (
            <div className="mt-3 flex flex-wrap gap-2">{suggest.data.map((s) => <button key={s} type="button" aria-pressed={f.start === toLocal(s, tz)} onClick={() => setF((x) => ({ ...x, start: toLocal(s, tz) }))} className="rounded-full border border-input px-3.5 py-1.5 text-sm font-medium hover:bg-muted aria-pressed:border-primary aria-pressed:bg-primary aria-pressed:text-primary-foreground">{when(s, tz)}</button>)}</div>
          ) : <p className="mt-2 text-sm text-muted-foreground">No shared free time in working hours over the next 7 days.</p>)}
        </div>
        <Field label="Where" optional>{(p) => <Input {...p} maxLength={300} value={f.location} onChange={set("location")} />}</Field>
        <Field label="Details" optional>{(p) => <Textarea {...p} maxLength={2000} value={f.description} onChange={set("description")} />}</Field>
        <FormError>{create.error && message(create.error)}</FormError>
        <div className="flex justify-end gap-2"><DialogClose asChild><Button variant="ghost">Cancel</Button></DialogClose><Button type="submit" loading={create.isPending}>{people.length || f.guests ? "Create and invite" : "Create"}</Button></div>
      </form>
    </DialogContent>
  );
}

const STATUS: Record<string, string> = { proposed: "Proposed", awaiting_confirmation: "Waiting for answers", confirmed: "Confirmed", declined: "Everyone declined", cancelled: "Cancelled" };
const ANSWER: Record<string, string> = { pending: "No answer yet", accepted: "Accepted", declined: "Declined", tentative: "Maybe" };

export function AppointmentDetails({ id }: { id: string }) {
  const { me, viewer } = useWorkspace();
  const { data: a, error, refetch } = useScoped<Appointment>(["appointment", id], `/appointments/${id}`);
  const [start, setStart] = useState<string | null>(null);
  const respond = useAction((base, response: string) => api("POST", `${base}/appointments/${id}/respond`, { response }));
  const cancel = useAction((base) => api("POST", `${base}/appointments/${id}/cancel`), { success: "Appointment cancelled" });
  const move = useAction((base, at: string) => api("POST", `${base}/appointments/${id}/reschedule`, { starts_at: at }), { success: "New time sent to everyone", onSuccess: () => setStart(null) });
  const [open] = useState(() => Date.now());
  const future = !!a && Date.parse(a.starts_at) > open && a.status !== "cancelled";
  return (
    <DialogContent title={a?.title ?? "Appointment"}>
      {error ? <LoadError error={error} retry={() => refetch()} /> : !a ? <LoadingRows rows={2} /> : (
        <div className="space-y-5">
          <p><b>{when(a.starts_at, me.timezone)}</b> for {Math.round((Date.parse(a.ends_at) - Date.parse(a.starts_at)) / 60000)} minutes<span className="block text-muted-foreground">{STATUS[a.status]}{a.organizer_name && `, organized by ${a.organizer_name}`}</span></p>
          {a.location && <p>{a.location}</p>}
          {a.description && <p className="whitespace-pre-wrap">{a.description}</p>}
          {a.participants.length > 0 && <ul className="divide-y border-y">{a.participants.map((p) => <li key={p.id} className="flex justify-between gap-4 py-2"><span>{p.name}{p.guest && <span className="text-muted-foreground"> (guest)</span>}</span><span className="text-sm text-muted-foreground">{ANSWER[p.response]}</span></li>)}</ul>}
          {future && a.my_response && <div className="flex gap-2"><Button variant={a.my_response === "accepted" ? "default" : "outline"} onClick={() => respond.mutate("accepted")}>{a.my_response === "accepted" ? "You're going" : "Accept"}</Button><Button variant="ghost" onClick={() => respond.mutate("declined")}>{a.my_response === "declined" ? "You declined" : "Decline"}</Button></div>}
          {future && a.organizer_id === viewer.member_id && (start === null ? (
            <div className="flex gap-2"><Button variant="outline" onClick={() => setStart(toLocal(a.starts_at, me.timezone))}>Reschedule</Button><Button variant="ghost" className="text-destructive" loading={cancel.isPending} onClick={() => cancel.mutate(undefined)}>Cancel appointment</Button></div>
          ) : (
            <form className="space-y-3" onSubmit={(e) => { e.preventDefault(); move.mutate(fromLocal(start, me.timezone).toISOString()); }}>
              <Field label="New time" hint="Everyone is asked to answer again.">{(p) => <Input {...p} type="datetime-local" required value={start} onChange={(e) => setStart(e.target.value)} />}</Field>
              <div className="flex gap-2"><Button type="submit" loading={move.isPending}>Send new time</Button><Button variant="ghost" onClick={() => setStart(null)}>Keep the old one</Button></div>
            </form>
          ))}
        </div>
      )}
    </DialogContent>
  );
}
