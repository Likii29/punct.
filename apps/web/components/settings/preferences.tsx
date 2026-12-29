"use client";

import { useState } from "react";
import { X } from "lucide-react";
import { Row } from "@/components/settings/policies";
import { Button } from "@/components/ui/button";
import { FormError, Select } from "@/components/ui/field";
import { LoadError, LoadingRows } from "@/components/ui/misc";
import { Switch } from "@/components/ui/switch";
import { api, message } from "@/lib/api";
import { useAction, useScoped } from "@/lib/queries";
import type { Preferences } from "@/lib/types";
import { when } from "@/lib/utils";
import { useWorkspace } from "@/lib/workspace";

export function PreferencesForm() {
  const { data, error, refetch } = useScoped<Preferences>("preferences", "/preferences");
  if (error) return <LoadError error={error} retry={() => refetch()} />;
  if (!data) return <LoadingRows />;
  return <><Form key={JSON.stringify(data)} saved={data} /><Extensions /></>;
}

function Form({ saved }: { saved: Preferences }) {
  const [p, setP] = useState(saved);
  const save = useAction((base, body: Preferences) => api("PUT", `${base}/preferences`, body), { success: "Preferences saved", quietError: true });
  const dirty = JSON.stringify(p) !== JSON.stringify(saved);
  return (
    <form className="max-w-3xl" onSubmit={(e) => { e.preventDefault(); save.mutate(p); }}>
      <p className="max-w-prose text-muted-foreground">These apply only to you, in this workspace.</p>
      <div className="mt-4 divide-y border-y">
        <Row label="Find commitments in what I write" hint="When off, your messages are never sent to the AI, whatever the company setting.">
          {(id) => <Switch id={id} checked={p.detect_commitments} onCheckedChange={(v) => setP({ ...p, detect_commitments: v })} />}
        </Row>
        <Row label="Morning briefing">
          {(id) => <Switch id={id} checked={p.daily_briefing} onCheckedChange={(v) => setP({ ...p, daily_briefing: v })} />}
        </Row>
        {p.daily_briefing && (
          <Row label="Briefing time" hint="In your own time zone.">
            {(id) => (
              <Select id={id} value={p.briefing_hour} onChange={(e) => setP({ ...p, briefing_hour: Number(e.target.value) })}>
                {Array.from({ length: 24 }, (_, h) => <option key={h} value={h}>{`${h % 12 || 12}:00 ${h < 12 ? "AM" : "PM"}`}</option>)}
              </Select>
            )}
          </Row>
        )}
        <Row label="Email me what I miss" hint="Only for things still unread after a minute.">
          {(id) => <Switch id={id} checked={p.email_notifications} onCheckedChange={(v) => setP({ ...p, email_notifications: v })} />}
        </Row>
      </div>
      <div className="mt-5 space-y-3">
        <FormError>{save.error && message(save.error)}</FormError>
        <Button type="submit" disabled={!dirty} loading={save.isPending}>Save preferences</Button>
      </div>
    </form>
  );
}

type Connection = { id: string; last_used_at: string | null; created_at: string };

function Extensions() {
  const { me } = useWorkspace();
  const { data } = useScoped<Connection[]>("extensions", "/extension/connections");
  const remove = useAction((base, id: string) => api("DELETE", `${base}/extension/connections/${id}`), { success: "Browser disconnected" });
  if (!data?.length) return null;
  return (
    <section className="mt-10 max-w-3xl">
      <h2 className="text-xl font-bold">Connected browsers</h2>
      <ul className="mt-3 divide-y border-y">
        {data.map((c) => (
          <li key={c.id} className="flex items-center justify-between gap-4 py-3">
            <span>Chrome extension<span className="block text-sm text-muted-foreground">{c.last_used_at ? `Last used ${when(c.last_used_at, me.timezone)}` : "Never used"}</span></span>
            <Button variant="ghost" onClick={() => remove.mutate(c.id)}><X /> Disconnect</Button>
          </li>
        ))}
      </ul>
    </section>
  );
}
