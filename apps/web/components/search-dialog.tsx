"use client";

import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { ListChecks, Mail, MessageSquare, Video } from "lucide-react";
import { Dialog, DialogContent } from "@/components/ui/dialog";
import { Input } from "@/components/ui/field";
import { message } from "@/lib/api";
import { useScoped } from "@/lib/queries";
import type { SearchHit } from "@/lib/types";
import { when } from "@/lib/utils";
import { useWorkspace } from "@/lib/workspace";

export const hitPath = (h: SearchHit) =>
  ({ message: `/messages/${h.parent_id}?m=${h.id}`, transcript: `/meetings/${h.parent_id}`, meeting: `/meetings/${h.id}`, commitment: `/ledger/${h.id}`, email: "/integrations" })[h.kind];

const ICON = { message: MessageSquare, transcript: Video, meeting: Video, commitment: ListChecks, email: Mail };

export function SearchDialog({ open, onOpenChange }: { open: boolean; onOpenChange: (open: boolean) => void }) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      {open && <DialogContent title="Search" className="max-w-2xl"><Search close={() => onOpenChange(false)} /></DialogContent>}
    </Dialog>
  );
}

function Search({ close }: { close: () => void }) {
  const { company, me } = useWorkspace();
  const router = useRouter();
  const [text, setText] = useState("");
  const [q, setQ] = useState("");
  useEffect(() => {
    const t = setTimeout(() => setQ(text.trim()), 250);
    return () => clearTimeout(t);
  }, [text]);
  const { data, error, isFetching } = useScoped<SearchHit[]>(["search", q], `/search?q=${encodeURIComponent(q)}`, q.length > 1);
  return (
    <>
      <Input autoFocus type="search" aria-label="Search messages, meetings, commitments and email" placeholder="Messages, meetings, commitments, email" value={text} onChange={(e) => setText(e.target.value)} />
      <div className="mt-4 min-h-40" aria-live="polite">
        {error ? <p className="text-sm text-destructive">{message(error)}</p>
          : q.length < 2 ? <p className="text-sm text-muted-foreground">You&apos;ll only see things you have access to.</p>
          : !data ? <p className="text-sm text-muted-foreground">{isFetching && "Searching…"}</p>
          : !data.length ? <p className="text-sm text-muted-foreground">Nothing found for “{q}”. Try fewer words.</p>
          : (
            <ul className="-mx-2">
              {data.map((h) => {
                const Icon = ICON[h.kind];
                return (
                  <li key={h.kind + h.id}>
                    <button type="button" className="flex w-full items-start gap-3 rounded-md px-2 py-2 text-left hover:bg-muted"
                      onClick={() => { close(); router.push(`/w/${company.slug}${hitPath(h)}`); }}>
                      <Icon className="mt-1 size-4 shrink-0 text-primary" aria-label={h.kind} />
                      <span className="min-w-0 flex-1">
                        <span className="flex justify-between gap-3"><span className="truncate font-semibold">{h.title}</span><span className="shrink-0 text-sm text-muted-foreground">{when(h.at, me.timezone)}</span></span>
                        <span className="line-clamp-2 text-sm text-muted-foreground">{h.snippet}</span>
                      </span>
                    </button>
                  </li>
                );
              })}
            </ul>
          )}
      </div>
    </>
  );
}
