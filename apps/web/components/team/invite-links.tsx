"use client";

import { useState } from "react";
import { Check, Copy } from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import type { InviteResult } from "@/lib/types";

/** What happened to each invitation. Links are shown only here, because only a hash is stored. */
export function InviteLinks({ results, lasting = "Copy them now, because they won't be shown again. Each works for 7 days, only for that address." }: { results: InviteResult[]; lasting?: string }) {
  const created = results.filter((r) => r.ok);
  const status = created[0]?.email_status;
  const allSent = created.length > 0 && created.every((r) => r.email_status === "sent");
  return (
    <div className="space-y-4">
      {created.length > 0 && (
        <p className="text-sm text-muted-foreground">
          {allSent
            ? "The invitations were emailed. You can also share the links yourself."
            : status === "not_configured"
              ? "Email isn't set up for this server, so nothing was sent. Copy each link and share it yourself."
              : "Some emails couldn't be sent. Copy the links and share them yourself."}{" "}
          {lasting}
        </p>
      )}
      <ul className="divide-y rounded-lg border">
        {results.map((r) => (
          <li key={r.email} className="flex items-center gap-3 px-3 py-2">
            <span className="min-w-0 flex-1 truncate text-sm">{r.email}</span>
            {r.link ? <CopyLink link={r.link} email={r.email} /> : <span className="text-sm text-destructive">{r.error}</span>}
          </li>
        ))}
      </ul>
    </div>
  );
}

function CopyLink({ link, email }: { link: string; email: string }) {
  const [copied, setCopied] = useState(false);
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(link);
      setCopied(true);
    } catch {
      toast.error("Your browser blocked copying. Allow clipboard access and try again.");
    }
  };
  return (
    <Button variant="outline" onClick={copy} aria-label={`Copy link for ${email}`} data-link={link}>
      {copied ? <Check /> : <Copy />} {copied ? "Copied" : "Copy link"}
    </Button>
  );
}
