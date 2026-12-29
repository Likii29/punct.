"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { useState } from "react";
import { SquarePen } from "lucide-react";
import { ConversationIcon } from "@/components/messages/conversation-icon";
import { NewConversation } from "@/components/messages/new-conversation";
import { Button } from "@/components/ui/button";
import { LoadError, LoadingRows } from "@/components/ui/misc";
import { useConversations } from "@/lib/queries";
import type { Conversation } from "@/lib/types";
import { cn } from "@/lib/utils";
import { useWorkspace } from "@/lib/workspace";

export default function MessagesLayout({ children }: { children: React.ReactNode }) {
  const { id } = useParams<{ id?: string }>();
  const { company } = useWorkspace();
  const { data, error, refetch } = useConversations();
  const [creating, setCreating] = useState(false);
  const channels = data?.filter((c) => c.kind === "department" || c.kind === "project") ?? [];
  const rest = data?.filter((c) => c.kind === "direct" || c.kind === "group") ?? [];
  const list = (items: Conversation[]) => (
    <ul>
      {items.map((c) => (
        <li key={c.id}>
          <Link href={`/w/${company.slug}/messages/${c.id}`} aria-current={c.id === id ? "page" : undefined}
            className={cn("flex items-center gap-3 rounded-lg px-3 py-2.5", c.id === id ? "bg-primary-soft" : "hover:bg-muted")}>
            <ConversationIcon c={c} />
            <span className="min-w-0 flex-1">
              <span className={cn("block truncate", c.unread ? "font-bold" : "font-medium")}>{c.title}</span>
              <span className={cn("block truncate text-sm", c.unread ? "text-foreground" : "text-muted-foreground")}>{c.preview ?? "No messages yet"}</span>
            </span>
            {c.unread > 0 && <span aria-label={`${c.unread} unread`} className={cn("rounded-full px-1.5 text-xs font-bold tabular-nums", c.muted ? "bg-muted text-muted-foreground" : "bg-primary text-primary-foreground")}>{c.unread}</span>}
          </Link>
        </li>
      ))}
    </ul>
  );
  return (
    <div className="flex h-full">
      <section aria-label="Conversations" className={cn("w-full shrink-0 overflow-y-auto border-r p-3 @3xl:block @3xl:w-80", id && "hidden")}>
        <header className="mb-2 flex items-center justify-between py-2 pl-3">
          <h1 className="text-3xl font-extrabold">Messages</h1>
          <Button size="icon" aria-label="New conversation" onClick={() => setCreating(true)}><SquarePen /></Button>
        </header>
        {error ? <LoadError error={error} retry={() => refetch()} /> : !data ? <LoadingRows /> : !data.length ? (
          <p className="px-3 py-4 text-muted-foreground">No conversations yet. Start one with a teammate.</p>
        ) : (
          <>
            {channels.length > 0 && <><h2 className="mt-3 mb-1 px-3 font-sans text-sm font-semibold tracking-normal text-muted-foreground">Channels</h2>{list(channels)}</>}
            {rest.length > 0 && <><h2 className="mt-4 mb-1 px-3 font-sans text-sm font-semibold tracking-normal text-muted-foreground">People and groups</h2>{list(rest)}</>}
          </>
        )}
      </section>
      <div className={cn("min-w-0 flex-1", !id && "hidden @3xl:block")}>{children}</div>
      <NewConversation open={creating} onOpenChange={setCreating} />
    </div>
  );
}
