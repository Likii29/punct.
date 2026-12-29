"use client";

import { useSearchParams } from "next/navigation";
import { Suspense, useState } from "react";
import { SinglePage } from "@/components/single-page";
import { Button } from "@/components/ui/button";
import { Field, FormError, Select } from "@/components/ui/field";
import { LoadError, LoadingRows } from "@/components/ui/misc";
import { api, message } from "@/lib/api";
import { env } from "@/lib/env";
import { useMe } from "@/lib/queries";

type ChromeRuntime = { runtime?: { sendMessage?: (id: string, message: unknown, reply: (r?: { ok: boolean }) => void) => void; lastError?: unknown } };

/** Opened by the extension's Connect button. Hands it a token limited to one workspace. */
function Connect() {
  const id = useSearchParams().get("id") ?? "";
  const me = useMe();
  const [company, setCompany] = useState("");
  const [state, setState] = useState<"idle" | "busy" | "done">("idle");
  const [error, setError] = useState("");
  if (me.error) return <LoadError error={me.error} retry={() => me.refetch()} />;
  if (!me.data) return <LoadingRows rows={2} />;
  const chosen = company || me.data.memberships[0]?.company_id || "";
  if (!/^[a-p]{32}$/.test(id)) return <><h1 className="text-4xl font-extrabold">Open this from the extension</h1><p className="mt-2 text-muted-foreground">Press Connect in the Punct. Chrome extension to get here.</p></>;
  if (state === "done") return <><h1 className="text-4xl font-extrabold">Connected</h1><p role="status" className="mt-2 text-muted-foreground">You can close this tab. Punct. is in your Chrome toolbar.</p></>;
  const connect = async () => {
    setState("busy");
    setError("");
    try {
      const chrome = (window as unknown as { chrome?: ChromeRuntime }).chrome;
      const send = chrome?.runtime?.sendMessage;
      if (!send) throw new Error("The extension can't be reached. Use Chrome, and check that the extension is on.");
      const { token } = await api<{ token: string }>("POST", `/companies/${chosen}/extension/connect`);
      const ok = await new Promise<boolean>((done) => send(id, { type: "connect", token, company_id: chosen, api: env.apiUrl }, (r) => done(!!r?.ok && !chrome.runtime?.lastError)));
      if (!ok) throw new Error("The extension didn't answer. Reload it and try again.");
      setState("done");
    } catch (e) {
      setError(message(e));
      setState("idle");
    }
  };
  return (
    <>
      <h1 className="text-4xl font-extrabold">Connect the Chrome extension</h1>
      <p className="mt-2 text-pretty text-muted-foreground">It will be able to see your commitments, reminders and notifications, add new ones, and ask your assistant. It can&apos;t read your messages or change settings. Disconnect it any time in Your preferences.</p>
      <div className="mt-7 max-w-sm space-y-5">
        <Field label="Workspace">{(p) => <Select {...p} value={chosen} onChange={(e) => setCompany(e.target.value)}>{me.data.memberships.map((m) => <option key={m.company_id} value={m.company_id}>{m.company_name}</option>)}</Select>}</Field>
        <FormError>{error}</FormError>
        <Button size="lg" loading={state === "busy"} disabled={!chosen} onClick={connect}>Connect extension</Button>
      </div>
    </>
  );
}

export default function ExtensionPage() {
  return <SinglePage><Suspense><Connect /></Suspense></SinglePage>;
}
