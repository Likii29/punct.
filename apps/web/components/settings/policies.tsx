"use client";

import { useId, useState } from "react";
import { Button } from "@/components/ui/button";
import { FormError, Input, Select } from "@/components/ui/field";
import { LoadError, LoadingRows } from "@/components/ui/misc";
import { Switch } from "@/components/ui/switch";
import { api, message } from "@/lib/api";
import { useAction, usePolicies } from "@/lib/queries";
import type { Policies } from "@/lib/types";
import { plural } from "@/lib/utils";
import { useWorkspace } from "@/lib/workspace";

export function PoliciesForm() {
  const { data, error, refetch } = usePolicies();
  if (error) return <LoadError error={error} retry={() => refetch()} />;
  if (!data) return <LoadingRows />;
  return <Form key={JSON.stringify(data)} saved={data} />;
}

const RETENTION = [90, 180, 365, 730, 1095];

function Form({ saved }: { saved: Policies }) {
  const manage = useWorkspace().can("workspace.manage");
  const [p, setP] = useState(saved);
  const set = <K extends keyof Policies>(k: K, v: Policies[K]) => setP((old) => ({ ...old, [k]: v }));
  const save = useAction((base, body: Policies) => api("PUT", `${base}/policies`, body), { success: "Policies saved", quietError: true });
  const dirty = JSON.stringify(p) !== JSON.stringify(saved);
  const hoursValid = Number.isInteger(p.escalation_after_hours) && p.escalation_after_hours >= 1 && p.escalation_after_hours <= 720;

  return (
    <form onSubmit={(e) => { e.preventDefault(); save.mutate(p); }} className="max-w-3xl">
      <fieldset disabled={!manage} className="space-y-10">
        <Section title="Privacy">
          <Row label="Who employees can see" hint="Department only still shows the owner and administrators.">
            {(id) => (
              <Select id={id} value={p.directory_visibility} onChange={(e) => set("directory_visibility", e.target.value as Policies["directory_visibility"])}>
                <option value="company">Everyone in the company</option>
                <option value="department">Their own department</option>
              </Select>
            )}
          </Row>
        </Section>
        <Section title="AI and automation">
          <Row label="Allow AI features" hint="Turn off to stop all AI processing of company conversations.">
            {(id) => <Switch id={id} checked={p.ai_enabled} onCheckedChange={(v) => set("ai_enabled", v)} disabled={!manage} />}
          </Row>
          <Row label="When a commitment is detected" hint="Commitments are found in conversations and meetings.">
            {(id) => (
              <Select id={id} disabled={!p.ai_enabled || !manage} value={p.commitment_detection} onChange={(e) => set("commitment_detection", e.target.value as Policies["commitment_detection"])}>
                <option value="suggest">Ask before saving it</option>
                <option value="auto">Save it, then ask the person to confirm</option>
                <option value="off">Do nothing</option>
              </Select>
            )}
          </Row>
          <Row label="Automated messages to teammates">
            {(id) => (
              <Select id={id} value={p.internal_messages} onChange={(e) => set("internal_messages", e.target.value as Policies["internal_messages"])}>
                <option value="ask">Ask for approval each time</option>
                <option value="auto">Send automatically</option>
                <option value="off">Never send</option>
              </Select>
            )}
          </Row>
          <Row label="Automated messages to clients" hint="Messages outside the company always need a person's approval.">
            {(id) => (
              <Select id={id} value={p.external_messages} onChange={(e) => set("external_messages", e.target.value as Policies["external_messages"])}>
                <option value="ask">Ask for approval each time</option>
                <option value="off">Never send</option>
              </Select>
            )}
          </Row>
          <Row label="Escalate overdue commitments">
            {(id) => <Switch id={id} checked={p.escalation_enabled} onCheckedChange={(v) => set("escalation_enabled", v)} disabled={!manage} />}
          </Row>
          {p.escalation_enabled && (
            <>
              <Row label="Hours overdue before escalating" error={hoursValid ? undefined : "Enter 1 to 720 hours."}>
                {(id) => (
                  <Input id={id} type="number" min={1} max={720} aria-invalid={!hoursValid || undefined}
                    value={Number.isNaN(p.escalation_after_hours) ? "" : p.escalation_after_hours}
                    onChange={(e) => set("escalation_after_hours", e.target.valueAsNumber)} />
                )}
              </Row>
              <Row label="Escalate to">
                {(id) => (
                  <Select id={id} value={p.escalation_target} onChange={(e) => set("escalation_target", e.target.value as Policies["escalation_target"])}>
                    <option value="manager">The person&apos;s manager</option>
                    <option value="admins">Administrators</option>
                  </Select>
                )}
              </Row>
            </>
          )}
        </Section>
        <Section title="Data retention" note="Older items are deleted for good, including attached files. This can't be undone.">
          <Row label="Messages">
            {(id) => <Retention id={id} value={p.message_retention_days} onChange={(v) => set("message_retention_days", v)} />}
          </Row>
          <Row label="Meeting transcripts">
            {(id) => <Retention id={id} value={p.transcript_retention_days} onChange={(v) => set("transcript_retention_days", v)} />}
          </Row>
        </Section>
        <FormError>{save.error && message(save.error)}</FormError>
        {manage ? (
          <div className="flex gap-3">
            <Button type="submit" disabled={!dirty || !hoursValid} loading={save.isPending}>Save policies</Button>
            {dirty && <Button variant="ghost" onClick={() => setP(saved)}>Discard changes</Button>}
          </div>
        ) : (
          <p className="text-sm text-muted-foreground">Only people who manage the workspace can change this.</p>
        )}
      </fieldset>
    </form>
  );
}

function Retention({ id, value, onChange }: { id: string; value: number | null; onChange: (days: number | null) => void }) {
  const choices = [...new Set([...RETENTION, ...(value ? [value] : [])])].sort((a, b) => a - b);
  return (
    <Select id={id} value={value ?? ""} onChange={(e) => onChange(e.target.value ? Number(e.target.value) : null)}>
      <option value="">Keep forever</option>
      {choices.map((d) => <option key={d} value={d}>{d % 365 === 0 ? plural(d / 365, "year") : `${d} days`}</option>)}
    </Select>
  );
}

function Section({ title, note, children }: { title: string; note?: string; children: React.ReactNode }) {
  return (
    <section>
      <h2 className="text-xl font-bold">{title}</h2>
      {note && <p className="text-sm text-muted-foreground">{note}</p>}
      <div className="mt-3 divide-y border-y">{children}</div>
    </section>
  );
}

export function Row({ label, hint, error, children }: { label: string; hint?: string; error?: string; children: (id: string) => React.ReactNode }) {
  const id = useId();
  return (
    <div className="grid items-center gap-x-8 gap-y-2 py-4 sm:grid-cols-[1fr_17rem]">
      <div>
        <label htmlFor={id} className="font-medium">{label}</label>
        {error ? <p role="alert" className="text-sm text-destructive">{error}</p> : hint && <p className="text-sm text-muted-foreground">{hint}</p>}
      </div>
      <div>{children(id)}</div>
    </div>
  );
}
