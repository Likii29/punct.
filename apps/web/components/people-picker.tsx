"use client";

import { useState } from "react";
import { X } from "lucide-react";
import { Input } from "@/components/ui/field";
import { Avatar } from "@/components/ui/misc";
import { useMembers } from "@/lib/queries";
import { useWorkspace } from "@/lib/workspace";

/** Search and tick teammates. With `single`, choosing one replaces the last. */
export function PeoplePicker({ label, value, onChange, single, exclude = [] }: {
  label: string; value: string[]; onChange: (ids: string[]) => void; single?: boolean; exclude?: string[];
}) {
  const { viewer } = useWorkspace();
  const { data } = useMembers();
  const [q, setQ] = useState("");
  const all = (data ?? []).filter((m) => m.status === "active" && m.id !== viewer.member_id && !exclude.includes(m.id));
  const shown = all.filter((m) => `${m.full_name} ${m.email} ${m.department_name ?? ""}`.toLowerCase().includes(q.trim().toLowerCase()));
  const toggle = (id: string) => onChange(value.includes(id) ? value.filter((v) => v !== id) : single ? [id] : [...value, id]);
  return (
    <fieldset>
      <legend className="mb-1.5 text-sm font-semibold">{label}</legend>
      {!single && value.length > 0 && (
        <ul className="mb-2 flex flex-wrap gap-1.5">
          {value.map((id) => {
            const m = all.find((x) => x.id === id);
            return m && (
              <li key={id}><button type="button" onClick={() => toggle(id)} aria-label={`Remove ${m.full_name || m.email}`} className="inline-flex items-center gap-1.5 rounded-full bg-primary-soft px-3 py-1 text-sm font-medium text-primary">{m.full_name || m.email}<X className="size-3.5" /></button></li>
            );
          })}
        </ul>
      )}
      <Input type="search" aria-label="Search teammates" placeholder="Search teammates" value={q} onChange={(e) => setQ(e.target.value)} />
      <div className="mt-2 max-h-52 overflow-y-auto">
        {!all.length && data && <p className="py-2 text-sm text-muted-foreground">There&apos;s nobody else here yet. Invite people from Team.</p>}
        {all.length > 0 && !shown.length && <p className="py-2 text-sm text-muted-foreground">No one matches.</p>}
        {shown.map((m) => (
          <label key={m.id} className="flex cursor-pointer items-center gap-3 rounded-md px-2 py-1.5 hover:bg-muted">
            <input type={single ? "radio" : "checkbox"} name={single ? label : undefined} className="size-4 accent-primary" checked={value.includes(m.id)} onChange={() => toggle(m.id)} />
            <Avatar name={m.full_name || m.email} />
            <span className="min-w-0"><span className="block truncate font-medium">{m.full_name || m.email}</span><span className="block truncate text-sm text-muted-foreground">{m.job_title || m.department_name}</span></span>
          </label>
        ))}
      </div>
    </fieldset>
  );
}
