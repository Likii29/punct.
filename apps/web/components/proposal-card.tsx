"use client";

import Link from "next/link";
import { useState } from "react";
import { Bell, CalendarDays, Check, ListChecks, Mail, MessageSquare, Phone, type LucideIcon } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Field, FormError, Input, Select, Textarea } from "@/components/ui/field";
import { api, message } from "@/lib/api";
import { useAction, useMembers } from "@/lib/queries";
import type { Proposal } from "@/lib/types";
import { cn, fromLocal, toLocal, when } from "@/lib/utils";
import { useWorkspace } from "@/lib/workspace";

const KIND: Record<string, { icon: LucideIcon; label: string; action: string; done: string; path: (id: string) => string }> = {
  commitment: { icon: ListChecks, label: "Commitment", action: "Add to ledger", done: "Added to the ledger", path: (id) => `/ledger/${id}` },
  appointment: { icon: CalendarDays, label: "Appointment", action: "Send invitations", done: "Invitations sent", path: () => "/calendar" },
  internal_message: { icon: MessageSquare, label: "Message to a teammate", action: "Send message", done: "Message sent", path: (id) => `/messages/${id}` },
  email: { icon: Mail, label: "Email", action: "Send email", done: "Email sent", path: () => "/integrations" },
  whatsapp: { icon: Phone, label: "WhatsApp message", action: "Send message", done: "Message sent", path: () => "/integrations" },
  reminder: { icon: Bell, label: "Reminder", action: "Set reminder", done: "Reminder set", path: () => "/inbox" },
};

type Payload = Record<string, unknown>;

/** Something an agent suggests. Nothing happens until the person presses the button, and they can correct it first. */
export function ProposalCard({ proposal: p, compact }: { proposal: Proposal; compact?: boolean }) {
  const { me, company, viewer } = useWorkspace();
  const members = useMembers();
  const tz = me.timezone;
  const kind = KIND[p.kind];
  const Icon = kind.icon;
  const [edits, setEdits] = useState<Payload>({});
  const [missing, setMissing] = useState("");
  const accept = useAction((base, body: Payload) => api<{ result_id: string | null }>("POST", `${base}/proposals/${p.id}/accept`, { edits: body }), { success: kind.done, quietError: true });
  const dismiss = useAction((base) => api("POST", `${base}/proposals/${p.id}/dismiss`));
  const v = { ...p.payload, ...edits } as Payload;
  const text = (k: string) => (v[k] as string | null) ?? "";
  const set = (k: string, value: unknown) => setEdits((e) => ({ ...e, [k]: value }));
  const nameOf = (id: string) => members.data?.find((m) => m.id === id)?.full_name ?? "A teammate";
  const status = accept.isSuccess ? "accepted" : dismiss.isSuccess ? "dismissed" : p.status;

  if (status === "accepted" || status === "dismissed" || status === "expired") {
    const id = accept.data?.result_id ?? p.result_id;
    return (
      <p className="flex flex-wrap items-center gap-2 rounded-lg bg-muted px-4 py-3 text-sm">
        {status === "accepted" ? <Check className="size-4 text-success" /> : null}
        <span className="font-semibold">{p.title}</span>
        <span className="text-muted-foreground">{status === "accepted" ? kind.done : status === "dismissed" ? "Dismissed" : "Expired"}</span>
        {status === "accepted" && id && <Link href={`/w/${company.slug}${kind.path(id)}`} className="font-semibold text-primary hover:underline">Open</Link>}
      </p>
    );
  }

  const submit = (e: React.FormEvent) => {
    e.preventDefault();
    if (p.kind === "appointment" && !v.starts_at) return setMissing("Choose a time.");
    setMissing("");
    accept.mutate(edits);
  };
  const people = (v.member_ids as string[] | undefined) ?? [];
  const guests = (v.guest_emails as string[] | undefined) ?? [];
  const slots = (v.slots as string[] | undefined) ?? [];

  return (
    <form onSubmit={submit} className={cn("rounded-lg border-2 border-primary-soft bg-card p-4", !compact && "sm:p-5")} aria-label={`Suggestion: ${p.title}`}>
      <p className="flex items-center gap-2 text-sm font-semibold text-primary"><Icon className="size-4" aria-hidden /> {kind.label}</p>
      {p.reason && <p className="mt-1 text-sm text-pretty text-muted-foreground">{p.reason}</p>}
      <div className="mt-3 space-y-3">
        {p.kind === "commitment" && (
          <>
            <Input aria-label="What was promised" maxLength={200} value={text("title")} onChange={(e) => set("title", e.target.value)} />
            <div className="grid gap-3 sm:grid-cols-2">
              <Field label="Who">
                {(f) => (
                  <Select {...f} value={text("responsible_id") || viewer.member_id} onChange={(e) => set("responsible_id", e.target.value)}>
                    {members.data?.filter((m) => m.status === "active").map((m) => <option key={m.id} value={m.id}>{m.id === viewer.member_id ? `${m.full_name} (you)` : m.full_name || m.email}</option>)}
                  </Select>
                )}
              </Field>
              <Field label={`Due${v.expected_by_name ? `, for ${v.expected_by_name}` : ""}`}>
                {(f) => <Input {...f} type="datetime-local" value={v.due_at ? toLocal(text("due_at"), tz) : ""} onChange={(e) => set("due_at", e.target.value ? fromLocal(e.target.value, tz).toISOString() : null)} />}
              </Field>
            </div>
          </>
        )}
        {p.kind === "appointment" && (
          <>
            <Input aria-label="Title" maxLength={160} value={text("title")} onChange={(e) => set("title", e.target.value)} />
            <p className="text-sm text-muted-foreground">
              {String(v.duration_minutes)} minutes{people.length + guests.length > 0 && ` with ${[...people.map(nameOf), ...guests].join(", ")}`}. Times when everyone here is free:
            </p>
            <fieldset className="flex flex-wrap gap-2">
              <legend className="sr-only">Choose a time</legend>
              {[...new Set([...(v.starts_at ? [text("starts_at")] : []), ...slots])].map((s) => (
                <label key={s} className="cursor-pointer rounded-full border border-input px-3.5 py-1.5 text-sm font-medium has-checked:border-primary has-checked:bg-primary has-checked:text-primary-foreground has-focus-visible:outline-2 has-focus-visible:outline-offset-2 has-focus-visible:outline-ring">
                  <input type="radio" className="sr-only" name={`slot-${p.id}`} checked={v.starts_at === s} onChange={() => set("starts_at", s)} />
                  {when(s, tz)}
                </label>
              ))}
            </fieldset>
          </>
        )}
        {(p.kind === "internal_message" || p.kind === "whatsapp" || p.kind === "email") && (
          <>
            <p className="text-sm">To <span className="font-semibold">{p.kind === "internal_message" ? nameOf(text("to_member_id")) : text("to")}</span></p>
            {p.kind === "email" && <Input aria-label="Subject" value={text("subject")} onChange={(e) => set("subject", e.target.value)} />}
            <Textarea aria-label="Message" className="field-sizing-content max-h-80" value={text("body")} onChange={(e) => set("body", e.target.value)} />
          </>
        )}
        {p.kind === "reminder" && (
          <div className="grid gap-3 sm:grid-cols-[1fr_14rem]">
            <Input aria-label="Remind me to" value={text("body")} onChange={(e) => set("body", e.target.value)} />
            <Input aria-label="When" type="datetime-local" value={toLocal(text("remind_at"), tz)} onChange={(e) => e.target.value && set("remind_at", fromLocal(e.target.value, tz).toISOString())} />
          </div>
        )}
        <FormError>{missing || (accept.error ? message(accept.error) : p.error)}</FormError>
        <div className="flex gap-2">
          <Button type="submit" loading={accept.isPending}>{p.kind === "appointment" && !people.length && !guests.length ? "Add to calendar" : kind.action}</Button>
          <Button variant="ghost" loading={dismiss.isPending} onClick={() => dismiss.mutate(undefined)}>Dismiss</Button>
        </div>
      </div>
    </form>
  );
}
