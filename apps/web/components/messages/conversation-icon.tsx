"use client";

import { Users } from "lucide-react";
import { Avatar } from "@/components/ui/misc";
import type { Conversation } from "@/lib/types";
import { cn } from "@/lib/utils";
import { useWorkspace } from "@/lib/workspace";

export const other = (c: Conversation, me: string) => c.members.find((m) => m.member_id !== me);

export function ConversationIcon({ c, className }: { c: Conversation; className?: string }) {
  const { viewer } = useWorkspace();
  if (c.kind !== "direct") {
    return <span aria-hidden className={cn("grid size-10 shrink-0 place-items-center rounded-[38%] bg-primary-soft text-primary", className)}>{c.kind === "group" ? <Users className="size-4.5" /> : <span className="font-display text-xl font-extrabold">#</span>}</span>;
  }
  const online = other(c, viewer.member_id)?.online;
  return (
    <span className="relative shrink-0">
      <Avatar name={c.title} className={cn("size-10", className)} />
      {online && <span role="img" aria-label="Online" className="absolute -right-0.5 -bottom-0.5 size-3 rounded-full border-2 border-background bg-success" />}
    </span>
  );
}
