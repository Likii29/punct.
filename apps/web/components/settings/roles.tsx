"use client";

import { Fragment } from "react";
import { Check, Minus } from "lucide-react";
import { LoadError, LoadingRows } from "@/components/ui/misc";
import { Switch } from "@/components/ui/switch";
import { api } from "@/lib/api";
import { useAction, useRoles } from "@/lib/queries";
import { ROLE_LABEL, type EditableRole } from "@/lib/types";

const ROLES: EditableRole[] = ["admin", "manager", "employee"];

export function RolePermissions() {
  const { data, error, refetch } = useRoles();
  const save = useAction(
    (base, v: { role: EditableRole; permissions: string[] }) => api("PUT", `${base}/roles/${v.role}`, { permissions: v.permissions }),
    { success: (_, v) => `${ROLE_LABEL[v.role]} permissions saved` },
  );
  if (error) return <LoadError error={error} retry={() => refetch()} />;
  if (!data) return <LoadingRows />;
  const areas = [...new Set(data.permissions.map((p) => p.area))];
  const granted = (role: EditableRole, key: string) =>
    (save.isPending && save.variables.role === role ? save.variables.permissions : (data.grants[role] ?? [])).includes(key);
  return (
    <div className="max-w-4xl">
      <p className="max-w-prose text-muted-foreground">
        The owner can always do everything. Changes here save immediately and apply on people&apos;s next action.
      </p>
      <div className="mt-6 overflow-x-auto">
        <table className="w-full min-w-[40rem] text-left">
          <thead>
            <tr className="border-b text-sm">
              <th className="py-2 font-medium">Permission</th>
              {ROLES.map((r) => <th key={r} className="w-32 py-2 text-center font-medium">{ROLE_LABEL[r]}</th>)}
            </tr>
          </thead>
          <tbody>
            {areas.map((area) => (
              <Fragment key={area}>
                <tr><th colSpan={4} className="pt-6 pb-1 text-sm font-medium text-muted-foreground">{area}</th></tr>
                {data.permissions.filter((p) => p.area === area).map((p) => (
                  <tr key={p.key} className="border-b">
                    <td className="py-3 pr-6">
                      <span className="font-medium">{p.label}</span>
                      <span className="block text-sm text-muted-foreground">{p.description}</span>
                    </td>
                    {ROLES.map((role) => {
                      const on = granted(role, p.key);
                      const label = `${ROLE_LABEL[role]}: ${p.label}`;
                      const editable = data.editable_roles.includes(role) && data.grantable.includes(p.key);
                      return (
                        <td key={role} className="py-3 text-center align-middle">
                          {editable ? (
                            <Switch aria-label={label} checked={on} disabled={save.isPending} onCheckedChange={(v) =>
                              save.mutate({ role, permissions: v ? [...data.grants[role]!, p.key] : data.grants[role]!.filter((k) => k !== p.key) })} />
                          ) : on ? (
                            <Check className="mx-auto size-4" aria-label={`${label}: allowed`} />
                          ) : (
                            <Minus className="mx-auto size-4 text-input" aria-label={`${label}: not allowed`} />
                          )}
                        </td>
                      );
                    })}
                  </tr>
                ))}
              </Fragment>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
