"use client";

import { useState } from "react";
import { z } from "zod";
import { Button } from "@/components/ui/button";
import { Dialog, DialogClose, DialogContent } from "@/components/ui/dialog";
import { Field, FormError, Select, Textarea } from "@/components/ui/field";
import { api, message } from "@/lib/api";
import { useAction, useDepartments } from "@/lib/queries";
import { ROLE_LABEL, rolesBelow, type EditableRole, type InviteResult } from "@/lib/types";
import { plural } from "@/lib/utils";
import { useWorkspace } from "@/lib/workspace";
import { InviteLinks } from "./invite-links";

export function InviteDialog({ open, onOpenChange }: { open: boolean; onOpenChange: (open: boolean) => void }) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      {open && <InviteForm />}
    </Dialog>
  );
}

const ROLE_HINT: Record<EditableRole, string> = {
  admin: "Runs the workspace: people, departments and policies.",
  manager: "Sees their department's commitments and can invite employees.",
  employee: "Sees their own work and the conversations they're in.",
};

function InviteForm() {
  const { viewer } = useWorkspace();
  const departments = useDepartments();
  const roles = rolesBelow(viewer.role);
  const [emails, setEmails] = useState("");
  const [role, setRole] = useState<EditableRole>("employee");
  const [department, setDepartment] = useState("");
  const [invalid, setInvalid] = useState("");
  const invite = useAction(
    (base, body: { emails: string[]; role: EditableRole; department_id: string | null }) =>
      api<InviteResult[]>("POST", `${base}/invitations`, body),
    { quietError: true },
  );

  if (invite.data) {
    const made = invite.data.filter((r) => r.ok).length;
    return (
      <DialogContent title={made ? `${plural(made, "invitation")} created` : "No invitations created"} className="max-w-lg">
        <InviteLinks results={invite.data} />
        <div className="mt-5 flex justify-end gap-2">
          <Button variant="ghost" onClick={() => { setEmails(""); invite.reset(); }}>Invite more</Button>
          <DialogClose asChild><Button>Done</Button></DialogClose>
        </div>
      </DialogContent>
    );
  }

  const submit = (e: React.FormEvent) => {
    e.preventDefault();
    const list = [...new Set(emails.split(/[\s,;]+/).filter(Boolean))];
    const bad = list.filter((x) => !z.email().safeParse(x).success);
    if (!list.length) return setInvalid("Enter at least one email address.");
    if (list.length > 20) return setInvalid("Invite up to 20 people at a time.");
    if (bad.length) return setInvalid(`Check ${bad.join(", ")}.`);
    setInvalid("");
    invite.mutate({ emails: list, role, department_id: department || null });
  };

  return (
    <DialogContent title="Invite people" className="max-w-lg">
      <form onSubmit={submit} noValidate className="space-y-5">
        <Field label="Email addresses" hint="Separate several with commas or new lines." error={invalid}>
          {(p) => <Textarea {...p} value={emails} onChange={(e) => setEmails(e.target.value)} />}
        </Field>
        <div className="grid gap-5 sm:grid-cols-2">
          <Field label="Role" hint={ROLE_HINT[role]}>
            {(p) => (
              <Select {...p} value={role} onChange={(e) => setRole(e.target.value as EditableRole)}>
                {roles.map((r) => <option key={r} value={r}>{ROLE_LABEL[r]}</option>)}
              </Select>
            )}
          </Field>
          <Field label="Department" optional>
            {(p) => (
              <Select {...p} value={department} onChange={(e) => setDepartment(e.target.value)}>
                <option value="">None</option>
                {departments.data?.map((d) => <option key={d.id} value={d.id}>{d.name}</option>)}
              </Select>
            )}
          </Field>
        </div>
        <FormError>{invite.error && message(invite.error)}</FormError>
        <div className="flex justify-end gap-2">
          <DialogClose asChild><Button variant="ghost">Cancel</Button></DialogClose>
          <Button type="submit" loading={invite.isPending}>Create invitations</Button>
        </div>
      </form>
    </DialogContent>
  );
}
