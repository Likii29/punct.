"use client";

import { useState } from "react";
import { MoreHorizontal } from "lucide-react";
import { ConfirmDialog } from "@/components/confirm-dialog";
import { Button } from "@/components/ui/button";
import { Dialog, DialogClose, DialogContent } from "@/components/ui/dialog";
import {
  DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuSeparator, DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { Field, FormError, Input, Select } from "@/components/ui/field";
import { Avatar, Empty, LoadError, LoadingRows, Tag } from "@/components/ui/misc";
import { api, message } from "@/lib/api";
import { useAction, useDepartments, useMembers } from "@/lib/queries";
import { ROLE_LABEL, rolesBelow, type Member } from "@/lib/types";
import { plural } from "@/lib/utils";
import { useWorkspace } from "@/lib/workspace";

const nameOf = (m: Member) => m.full_name || m.email;
type Pending = { kind: "edit" | "suspend" | "remove" | "owner"; member: Member };

export function People() {
  const { viewer } = useWorkspace();
  const { data, error, refetch } = useMembers();
  const departments = useDepartments();
  const [search, setSearch] = useState("");
  const [department, setDepartment] = useState("");
  const [pending, setPending] = useState<Pending | null>(null);
  const close = () => setPending(null);
  const setStatus = useAction(
    (base, v: { member: Member; status: "active" | "suspended" }) => api("PATCH", `${base}/members/${v.member.id}`, { status: v.status }),
    { success: (_, v) => `${nameOf(v.member)} ${v.status === "active" ? "has access again" : "is suspended"}`, onSuccess: close },
  );
  const remove = useAction((base, m: Member) => api("DELETE", `${base}/members/${m.id}`), {
    success: (_, m) => `${nameOf(m)} was removed`, onSuccess: close,
  });
  const makeOwner = useAction((base, m: Member) => api("POST", `${base}/members/${m.id}/make-owner`), {
    success: (_, m) => `${nameOf(m)} now owns this workspace`, onSuccess: close,
  });

  if (error) return <LoadError error={error} retry={() => refetch()} />;
  if (!data) return <LoadingRows />;
  const q = search.trim().toLowerCase();
  const shown = data.filter(
    (m) => (!department || m.department_id === department) &&
      (!q || [m.full_name, m.email, m.job_title].some((v) => v?.toLowerCase().includes(q))),
  );
  const target = pending?.member;
  const open = target?.open_commitments ?? 0;

  return (
    <>
      <div className="mb-4 flex flex-wrap gap-3">
        <Input type="search" aria-label="Search people" placeholder="Search by name, email or title" className="max-w-xs"
          value={search} onChange={(e) => setSearch(e.target.value)} />
        {!!departments.data?.length && (
          <Select aria-label="Filter by department" className="w-auto" value={department} onChange={(e) => setDepartment(e.target.value)}>
            <option value="">All departments</option>
            {departments.data.map((d) => <option key={d.id} value={d.id}>{d.name}</option>)}
          </Select>
        )}
      </div>
      {!shown.length ? (
        <Empty title="No one matches" action={<Button variant="outline" onClick={() => { setSearch(""); setDepartment(""); }}>Clear filters</Button>} />
      ) : (
        <ul className="divide-y rounded-lg border bg-card">
          {shown.map((m) => {
            const self = m.id === viewer.member_id;
            return (
              <li key={m.id} className="flex items-center gap-3.5 px-4 py-3">
                <Avatar name={nameOf(m)} className="size-9" />
                <div className="min-w-0 flex-1 md:grid md:grid-cols-[1.6fr_1fr_1fr] md:items-center md:gap-4">
                  <div className="min-w-0">
                    <p className="truncate font-medium">
                      {nameOf(m)}{self && <span className="font-normal text-muted-foreground"> (you)</span>}
                    </p>
                    <p className="truncate text-sm text-muted-foreground">{m.email}</p>
                  </div>
                  <p className="truncate text-sm">
                    {m.job_title}
                    {m.department_name && <span className="text-muted-foreground md:block">{m.job_title && <span className="md:hidden">, </span>}{m.department_name}</span>}
                  </p>
                  <div className="flex flex-wrap items-center gap-2 text-sm">
                    <Tag tone={m.role === "owner" ? "primary" : undefined}>{ROLE_LABEL[m.role]}</Tag>
                    {m.status === "suspended" && <Tag tone="danger">Suspended</Tag>}
                  </div>
                </div>
                {m.can_edit ? (
                  <DropdownMenu>
                    <DropdownMenuTrigger asChild>
                      <Button variant="ghost" size="icon" aria-label={`Manage ${nameOf(m)}`}><MoreHorizontal /></Button>
                    </DropdownMenuTrigger>
                    <DropdownMenuContent align="end">
                      <DropdownMenuItem onSelect={() => setPending({ kind: "edit", member: m })}>Edit details</DropdownMenuItem>
                      {!self && viewer.role === "owner" && m.status === "active" && (
                        <DropdownMenuItem onSelect={() => setPending({ kind: "owner", member: m })}>Make owner</DropdownMenuItem>
                      )}
                      {!self && (
                        <>
                          <DropdownMenuSeparator />
                          {m.status === "suspended"
                            ? <DropdownMenuItem onSelect={() => setStatus.mutate({ member: m, status: "active" })}>Restore access</DropdownMenuItem>
                            : <DropdownMenuItem onSelect={() => setPending({ kind: "suspend", member: m })}>Suspend access</DropdownMenuItem>}
                          <DropdownMenuItem destructive onSelect={() => setPending({ kind: "remove", member: m })}>Remove from workspace</DropdownMenuItem>
                        </>
                      )}
                    </DropdownMenuContent>
                  </DropdownMenu>
                ) : <span className="w-9 shrink-0 max-md:hidden" />}
              </li>
            );
          })}
        </ul>
      )}

      <Dialog open={pending?.kind === "edit"} onOpenChange={(o) => !o && close()}>
        {pending?.kind === "edit" && <EditMember member={pending.member} people={data} onDone={close} />}
      </Dialog>
      <ConfirmDialog open={pending?.kind === "suspend"} onOpenChange={(o) => !o && close()} title={`Suspend ${target ? nameOf(target) : ""}?`}
        action="Suspend access" pending={setStatus.isPending} onConfirm={() => target && setStatus.mutate({ member: target, status: "suspended" })}>
        They lose access right away. Their role and history stay, and you can restore them at any time.
      </ConfirmDialog>
      <ConfirmDialog open={pending?.kind === "remove"} onOpenChange={(o) => !o && close()} title={`Remove ${target ? nameOf(target) : ""}?`}
        action="Remove" pending={remove.isPending} onConfirm={() => target && remove.mutate(target)}>
        They lose access right away. Their history stays for the record.
        {open > 0 && ` ${plural(open, "open commitment")} will still be in their name and ${open === 1 ? "needs" : "need"} a new person.`}
      </ConfirmDialog>
      <ConfirmDialog open={pending?.kind === "owner"} onOpenChange={(o) => !o && close()} title={`Make ${target ? nameOf(target) : ""} the owner?`}
        action="Transfer ownership" pending={makeOwner.isPending} onConfirm={() => target && makeOwner.mutate(target)}>
        They get full control of this workspace and you become an administrator. Only they can reverse it.
      </ConfirmDialog>
    </>
  );
}

function EditMember({ member, people, onDone }: { member: Member; people: Member[]; onDone: () => void }) {
  const { viewer } = useWorkspace();
  const departments = useDepartments();
  const self = member.id === viewer.member_id;
  const [form, setForm] = useState({
    role: member.role, job_title: member.job_title ?? "", department_id: member.department_id ?? "", manager_id: member.manager_id ?? "",
  });
  const set = (k: keyof typeof form) => (e: { target: { value: string } }) => setForm((f) => ({ ...f, [k]: e.target.value }));
  const save = useAction(
    (base, f: typeof form) =>
      api("PATCH", `${base}/members/${member.id}`, {
        ...(self ? {} : { role: f.role }),
        job_title: f.job_title || null, department_id: f.department_id || null, manager_id: f.manager_id || null,
      }),
    { success: "Changes saved", quietError: true, onSuccess: onDone },
  );
  return (
    <DialogContent title={nameOf(member)} description={member.email}>
      <form className="space-y-5" onSubmit={(e) => { e.preventDefault(); save.mutate(form); }}>
        {!self && (
          <Field label="Role">
            {(p) => (
              <Select {...p} value={form.role} onChange={set("role")}>
                {rolesBelow(viewer.role).map((r) => <option key={r} value={r}>{ROLE_LABEL[r]}</option>)}
              </Select>
            )}
          </Field>
        )}
        <Field label="Job title" optional>{(p) => <Input {...p} maxLength={80} value={form.job_title} onChange={set("job_title")} />}</Field>
        <Field label="Department" optional>
          {(p) => (
            <Select {...p} value={form.department_id} onChange={set("department_id")}>
              <option value="">None</option>
              {departments.data?.map((d) => <option key={d.id} value={d.id}>{d.name}</option>)}
            </Select>
          )}
        </Field>
        <Field label="Reports to" optional hint="Overdue commitments can be escalated to this person.">
          {(p) => (
            <Select {...p} value={form.manager_id} onChange={set("manager_id")}>
              <option value="">No one</option>
              {people.filter((x) => x.id !== member.id && (x.status === "active" || x.id === member.manager_id))
                .map((x) => <option key={x.id} value={x.id}>{nameOf(x)}</option>)}
            </Select>
          )}
        </Field>
        <FormError>{save.error && message(save.error)}</FormError>
        <div className="flex justify-end gap-2">
          <DialogClose asChild><Button variant="ghost">Cancel</Button></DialogClose>
          <Button type="submit" loading={save.isPending}>Save changes</Button>
        </div>
      </form>
    </DialogContent>
  );
}
