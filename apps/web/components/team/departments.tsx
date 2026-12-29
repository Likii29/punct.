"use client";

import { useState } from "react";
import { ConfirmDialog } from "@/components/confirm-dialog";
import { Button } from "@/components/ui/button";
import { Dialog, DialogClose, DialogContent } from "@/components/ui/dialog";
import { Field, FormError, Input } from "@/components/ui/field";
import { Empty, LoadError, LoadingRows } from "@/components/ui/misc";
import { api, message } from "@/lib/api";
import { useAction, useDepartments } from "@/lib/queries";
import type { Department } from "@/lib/types";
import { plural } from "@/lib/utils";
import { useWorkspace } from "@/lib/workspace";

export function Departments() {
  const manage = useWorkspace().can("departments.manage");
  const { data, error, refetch } = useDepartments();
  const [editing, setEditing] = useState<Department | "new" | null>(null);
  const [deleting, setDeleting] = useState<Department | null>(null);
  const remove = useAction((base, d: Department) => api("DELETE", `${base}/departments/${d.id}`), {
    success: (_, d) => `${d.name} was deleted`, onSuccess: () => setDeleting(null),
  });
  if (error) return <LoadError error={error} retry={() => refetch()} />;
  if (!data) return <LoadingRows rows={3} />;
  const create = manage && <Button variant="outline" onClick={() => setEditing("new")}>Create department</Button>;
  return (
    <>
      {!data.length ? (
        <Empty title="No departments yet" action={create}>
          Departments group people. By default, managers can see the commitments of their own department.
        </Empty>
      ) : (
        <div className="max-w-2xl space-y-4">
          <ul className="divide-y rounded-lg border bg-card">
            {data.map((d) => (
              <li key={d.id} className="flex items-center gap-2 px-4 py-2.5">
                <span className="flex-1 font-medium">{d.name}</span>
                <span className="mr-2 text-sm text-muted-foreground">{plural(d.member_count, "person", "people")}</span>
                {manage && (
                  <>
                    <Button variant="ghost" onClick={() => setEditing(d)} aria-label={`Rename ${d.name}`}>Rename</Button>
                    <Button variant="ghost" className="text-destructive" onClick={() => setDeleting(d)} aria-label={`Delete ${d.name}`}>Delete</Button>
                  </>
                )}
              </li>
            ))}
          </ul>
          {create}
        </div>
      )}
      <Dialog open={!!editing} onOpenChange={(o) => !o && setEditing(null)}>
        {editing && <DepartmentForm department={editing === "new" ? null : editing} onDone={() => setEditing(null)} />}
      </Dialog>
      <ConfirmDialog open={!!deleting} onOpenChange={(o) => !o && setDeleting(null)} title={`Delete ${deleting?.name}?`}
        action="Delete department" pending={remove.isPending} onConfirm={() => deleting && remove.mutate(deleting)}>
        {deleting?.member_count ? `${plural(deleting.member_count, "person", "people")} will stay in the workspace without a department.` : "No one is in this department."}{" "}
        This can&apos;t be undone.
      </ConfirmDialog>
    </>
  );
}

function DepartmentForm({ department, onDone }: { department: Department | null; onDone: () => void }) {
  const [name, setName] = useState(department?.name ?? "");
  const [invalid, setInvalid] = useState("");
  const save = useAction(
    (base, name: string) =>
      department ? api("PATCH", `${base}/departments/${department.id}`, { name }) : api("POST", `${base}/departments`, { name }),
    { success: department ? "Department renamed" : "Department created", quietError: true, onSuccess: onDone },
  );
  return (
    <DialogContent title={department ? "Rename department" : "Create department"}>
      <form className="space-y-5" onSubmit={(e) => {
        e.preventDefault();
        if (name.trim().length < 2) return setInvalid("Use at least 2 characters.");
        setInvalid("");
        save.mutate(name.trim());
      }}>
        <Field label="Name" error={invalid}>
          {(p) => <Input {...p} maxLength={60} value={name} onChange={(e) => setName(e.target.value)} />}
        </Field>
        <FormError>{save.error && message(save.error)}</FormError>
        <div className="flex justify-end gap-2">
          <DialogClose asChild><Button variant="ghost">Cancel</Button></DialogClose>
          <Button type="submit" loading={save.isPending}>{department ? "Rename" : "Create"}</Button>
        </div>
      </form>
    </DialogContent>
  );
}
