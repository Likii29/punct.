"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";
import { Button } from "@/components/ui/button";
import { Dialog, DialogClose, DialogContent } from "@/components/ui/dialog";
import { Field, FormError, Input, Select, Textarea } from "@/components/ui/field";
import { api, message } from "@/lib/api";
import { useAction, useMembers, useProjects } from "@/lib/queries";
import type { CommitmentDetail } from "@/lib/types";
import { fromLocal, toLocal } from "@/lib/utils";
import { useWorkspace } from "@/lib/workspace";

type Defaults = { title?: string; message_id?: string; responsible_id?: string };
export const REMINDERS: [number, string][] = [[30, "30 minutes before"], [120, "2 hours before"], [1440, "1 day before"], [2880, "2 days before"], [10080, "1 week before"]];

/** Create a commitment, or edit one when `existing` is given. */
export function CommitmentDialog({ open, onOpenChange, defaults, existing }: { open: boolean; onOpenChange: (o: boolean) => void; defaults?: Defaults; existing?: CommitmentDetail }) {
  return <Dialog open={open} onOpenChange={onOpenChange}>{open && <Form defaults={defaults ?? {}} existing={existing} done={() => onOpenChange(false)} />}</Dialog>;
}

function Form({ defaults, existing: c, done }: { defaults: Defaults; existing?: CommitmentDetail; done: () => void }) {
  const { viewer, me, company } = useWorkspace();
  const router = useRouter();
  const members = useMembers();
  const projects = useProjects();
  const [f, setF] = useState({
    title: c?.title ?? defaults.title ?? "", description: c?.description ?? "", responsible_id: c?.responsible_id ?? defaults.responsible_id ?? viewer.member_id,
    expected_by_name: c?.expected_by_name ?? "", due: c?.due_at ? toLocal(c.due_at, me.timezone) : "", priority: c?.priority ?? "normal", project_id: "",
  });
  const [reminders, setReminders] = useState<number[]>(c?.reminder_offsets_minutes ?? [1440, 120]);
  const set = (k: keyof typeof f) => (e: { target: { value: string } }) => setF((x) => ({ ...x, [k]: e.target.value }));
  const save = useAction((base) => {
    const body = {
      title: f.title, description: f.description, responsible_id: f.responsible_id, expected_by_name: f.expected_by_name || null, priority: f.priority,
      due_at: f.due ? fromLocal(f.due, me.timezone).toISOString() : null, reminder_offsets_minutes: reminders,
    };
    return c ? api<CommitmentDetail>("PATCH", `${base}/commitments/${c.id}`, body) : api<CommitmentDetail>("POST", `${base}/commitments`, { ...body, project_id: f.project_id || null, message_id: defaults.message_id ?? null });
  }, {
    quietError: true, success: c ? "Changes saved" : f.responsible_id === viewer.member_id ? "Added to the ledger" : "Sent to them to confirm",
    onSuccess: (x) => { done(); if (!c && !defaults.message_id) router.push(`/w/${company.slug}/ledger/${x.id}`); },
  });
  const other = f.responsible_id !== viewer.member_id;
  return (
    <DialogContent title={c ? "Edit commitment" : "Add a commitment"} className="max-w-xl">
      <form className="space-y-5" onSubmit={(e) => { e.preventDefault(); save.mutate(undefined); }}>
        <Field label="What was promised">{(p) => <Input {...p} autoFocus required minLength={2} maxLength={200} placeholder="Send the revised proposal" value={f.title} onChange={set("title")} />}</Field>
        <div className="grid gap-5 sm:grid-cols-2">
          <Field label="Who will do it" hint={other && f.responsible_id !== c?.responsible_id ? "They'll be asked to confirm." : undefined}>
            {(p) => (
              <Select {...p} value={f.responsible_id} onChange={set("responsible_id")}>
                {members.data?.filter((m) => m.status === "active" || m.id === f.responsible_id).map((m) => <option key={m.id} value={m.id}>{m.full_name || m.email}{m.id === viewer.member_id ? " (you)" : ""}</option>)}
              </Select>
            )}
          </Field>
          <Field label="Due" optional>{(p) => <Input {...p} type="datetime-local" value={f.due} onChange={set("due")} />}</Field>
          <Field label="For" optional hint="A client or anyone outside the company.">{(p) => <Input {...p} maxLength={120} value={f.expected_by_name} onChange={set("expected_by_name")} />}</Field>
          <Field label="Priority">{(p) => <Select {...p} value={f.priority} onChange={set("priority")}><option value="low">Low</option><option value="normal">Normal</option><option value="high">High</option><option value="urgent">Urgent</option></Select>}</Field>
        </div>
        {!c && !!projects.data?.length && <Field label="Project" optional>{(p) => <Select {...p} value={f.project_id} onChange={set("project_id")}><option value="">None</option>{projects.data.map((x) => <option key={x.id} value={x.id}>{x.name}</option>)}</Select>}</Field>}
        <Field label="Details" optional>{(p) => <Textarea {...p} maxLength={5000} value={f.description} onChange={set("description")} />}</Field>
        {f.due && (
          <fieldset>
            <legend className="mb-1.5 text-sm font-semibold">Remind them</legend>
            <div className="flex flex-wrap gap-x-5 gap-y-1.5">
              {REMINDERS.map(([m, label]) => (
                <label key={m} className="flex items-center gap-2 text-sm"><input type="checkbox" className="size-4 accent-primary" checked={reminders.includes(m)} onChange={(e) => setReminders((r) => (e.target.checked ? [...r, m] : r.filter((x) => x !== m)))} />{label}</label>
              ))}
            </div>
          </fieldset>
        )}
        <FormError>{save.error && message(save.error)}</FormError>
        <div className="flex justify-end gap-2">
          <DialogClose asChild><Button variant="ghost">Cancel</Button></DialogClose>
          <Button type="submit" loading={save.isPending}>{c ? "Save changes" : other ? "Ask them to confirm" : "Add commitment"}</Button>
        </div>
      </form>
    </DialogContent>
  );
}
