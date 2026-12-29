"use client";

import Link from "next/link";
import { useParams, useSearchParams } from "next/navigation";
import { useInfiniteQuery } from "@tanstack/react-query";
import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { ArrowLeft, Bell, BellOff, FileText, Info, ListPlus, Pencil, Reply, SmilePlus, Trash2 } from "lucide-react";
import { Mark } from "@/components/brand";
import { ConfirmDialog } from "@/components/confirm-dialog";
import { CommitmentDialog } from "@/components/ledger/commitment-dialog";
import { Composer } from "@/components/messages/composer";
import { ConversationIcon } from "@/components/messages/conversation-icon";
import { PeoplePicker } from "@/components/people-picker";
import { ProposalCard } from "@/components/proposal-card";
import { Button } from "@/components/ui/button";
import { Dialog, DialogContent } from "@/components/ui/dialog";
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger } from "@/components/ui/dropdown-menu";
import { Textarea } from "@/components/ui/field";
import { Avatar, LoadError, LoadingRows } from "@/components/ui/misc";
import { Tooltip } from "@/components/ui/tooltip";
import { api } from "@/lib/api";
import { useAction, useConversations, useProposals } from "@/lib/queries";
import { useRealtime } from "@/lib/realtime";
import type { Conversation, Message, MessagePage } from "@/lib/types";
import { cn, dayOf, fileSize, timeOf, when } from "@/lib/utils";
import { useWorkspace } from "@/lib/workspace";

export default function ConversationPage() {
  const { id } = useParams<{ id: string }>();
  const focus = useSearchParams().get("m");
  const { data, error, refetch } = useConversations();
  const c = data?.find((x) => x.id === id);
  if (error) return <div className="p-8"><LoadError error={error} retry={() => refetch()} /></div>;
  if (!data) return <div className="p-8"><LoadingRows /></div>;
  if (!c) return <div className="grid h-full place-items-center p-8 text-muted-foreground">This conversation doesn&apos;t exist, or you&apos;re not in it.</div>;
  return <Thread key={`${id}:${focus}`} c={c} focus={focus} />;
}

function Thread({ c, focus }: { c: Conversation; focus: string | null }) {
  const { company, viewer, me } = useWorkspace();
  const { typingIn } = useRealtime();
  const [replyTo, setReplyTo] = useState<Message | null>(null);
  const [details, setDetails] = useState(false);
  const [showAll, setShowAll] = useState(!focus);
  const path = `/companies/${company.id}/conversations/${c.id}`;
  const query = useInfiniteQuery({
    queryKey: ["w", company.id, "messages", c.id, showAll ? "latest" : focus],
    initialPageParam: null as string | null,
    queryFn: ({ pageParam }) => api<MessagePage>("GET", `${path}/messages${pageParam ? `?before=${pageParam}` : showAll ? "" : `?around=${focus}`}`),
    getNextPageParam: (page) => (page.more ? page.messages[0]?.id : null),
  });
  const mute = useAction((base) => api("PATCH", `${base}/conversations/${c.id}`, { muted: !c.muted }), { success: c.muted ? "Notifications on" : "Muted" });
  const messages = query.data ? [...query.data.pages].reverse().flatMap((p) => p.messages) : [];
  const last = messages.at(-1)?.id;
  const typing = typingIn(c.id);

  // Keep the newest message in view, unless the person has scrolled up to read.
  const scroller = useRef<HTMLDivElement>(null);
  const pinned = useRef(true);
  const height = useRef(0);
  const first = messages[0]?.id;
  const firstSeen = useRef<string | undefined>(undefined);
  useLayoutEffect(() => {
    const el = scroller.current;
    if (!el || !last) return;
    if (!showAll && firstSeen.current === undefined) document.getElementById(`m-${focus}`)?.scrollIntoView({ block: "center" });
    else if (firstSeen.current && firstSeen.current !== first && !pinned.current) el.scrollTop += el.scrollHeight - height.current; // older messages were added above
    else if (pinned.current) el.scrollTop = el.scrollHeight;
    height.current = el.scrollHeight;
    firstSeen.current = first;
  }, [last, first, messages.length, typing.length, showAll, focus]);

  const unread = c.unread;
  useEffect(() => {
    const read = () => {
      if (document.visibilityState === "visible" && unread > 0 && last) void api("POST", `${path}/read`).catch(() => {});
    };
    read();
    document.addEventListener("visibilitychange", read);
    return () => document.removeEventListener("visibilitychange", read);
  }, [last, unread, path]);

  const online = c.kind === "direct" ? c.members.find((m) => m.member_id !== viewer.member_id)?.online : false;
  const mineLast = messages.findLast((m) => m.sender_id === viewer.member_id);
  const readers = mineLast ? c.members.filter((m) => m.member_id !== viewer.member_id && m.last_read_at && m.last_read_at >= mineLast.created_at) : [];

  return (
    <section aria-label={c.title} className="flex h-full flex-col">
      <header className="flex items-center gap-3 border-b px-4 py-3">
        <Link href={`/w/${company.slug}/messages`} aria-label="All conversations" className="@3xl:hidden"><ArrowLeft /></Link>
        <ConversationIcon c={c} />
        <div className="min-w-0 flex-1">
          <h2 className="truncate text-xl font-bold">{c.title}</h2>
          <p className="truncate text-sm text-muted-foreground">{c.kind === "direct" ? (online ? "Online" : "Away") : `${c.members.length} people, ${c.members.filter((m) => m.online).length} online`}</p>
        </div>
        <Tooltip side="top" label={c.muted ? "Turn notifications on" : "Mute"}>
          <Button variant="ghost" size="icon" aria-label={c.muted ? "Turn notifications on" : "Mute"} loading={mute.isPending} onClick={() => mute.mutate(undefined)}>{!mute.isPending && (c.muted ? <BellOff /> : <Bell />)}</Button>
        </Tooltip>
        <Button variant="ghost" size="icon" aria-label="Conversation details" onClick={() => setDetails(true)}><Info /></Button>
      </header>
      <div ref={scroller} className="min-h-0 flex-1 overflow-y-auto px-4 pt-4" onScroll={(e) => { const el = e.currentTarget; pinned.current = el.scrollHeight - el.scrollTop - el.clientHeight < 80; height.current = el.scrollHeight; }}>
        {query.hasNextPage && <div className="mb-4 text-center"><Button variant="outline" size="sm" loading={query.isFetchingNextPage} onClick={() => query.fetchNextPage()}>Show earlier messages</Button></div>}
        {query.error && !query.data ? <LoadError error={query.error} retry={() => query.refetch()} /> : !query.data ? <LoadingRows /> : !messages.length ? (
          <p className="py-16 text-center text-muted-foreground">Say hello. This is the start of your conversation{c.kind === "direct" ? ` with ${c.title}` : ""}.</p>
        ) : (
          <ol>
            {messages.map((m, i) => {
              const prev = messages[i - 1];
              const newDay = !prev || dayOf(prev.created_at, me.timezone) !== dayOf(m.created_at, me.timezone);
              const grouped = !newDay && prev.sender_id === m.sender_id && !m.reply_to && Date.parse(m.created_at) - Date.parse(prev.created_at) < 300_000;
              return (
                <li key={m.id} id={`m-${m.id}`}>
                  {newDay && <p className="my-4 text-center text-sm font-semibold text-muted-foreground">{when(m.created_at, me.timezone).split(",")[0]}</p>}
                  <Bubble m={m} grouped={grouped} highlighted={m.id === focus} onReply={() => setReplyTo(m)} />
                </li>
              );
            })}
          </ol>
        )}
        <p className="h-6 pt-1 text-right text-xs text-muted-foreground" aria-live="off">
          {readers.length > 0 && mineLast?.id === last && (c.kind === "direct" ? "Read" : `Read by ${readers.length === c.members.length - 1 ? "everyone" : readers.map((r) => r.name.split(" ")[0]).join(", ")}`)}
        </p>
      </div>
      {!showAll && <div className="pb-2 text-center"><Button size="sm" variant="outline" onClick={() => setShowAll(true)}>Go to latest messages</Button></div>}
      <p className="h-5 px-6 text-sm text-muted-foreground" aria-live="polite">{typing.length > 0 && `${typing.join(", ")} ${typing.length === 1 ? "is" : "are"} typing…`}</p>
      <Composer conversationId={c.id} replyTo={replyTo} clearReply={() => setReplyTo(null)} />
      <Dialog open={details} onOpenChange={setDetails}>{details && <Details c={c} />}</Dialog>
    </section>
  );
}

const EMOJI = ["👍", "❤️", "😂", "🎉", "👀", "✅", "🙏", "😮"];

/** Turns web addresses into links; everything else stays plain text. */
function Text({ children }: { children: string }) {
  return children.split(/(https?:\/\/[^\s<]+[^\s<.,;:!?)"'])/g).map((part, i) => (i % 2 ? <a key={i} href={part} target="_blank" rel="noopener noreferrer nofollow" className="underline underline-offset-2">{part}</a> : part));
}

function Bubble({ m, grouped, highlighted, onReply }: { m: Message; grouped: boolean; highlighted: boolean; onReply: () => void }) {
  const { viewer, me, company } = useWorkspace();
  const proposals = useProposals();
  const mine = m.sender_id === viewer.member_id;
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState(m.body);
  const [deleting, setDeleting] = useState(false);
  const [committing, setCommitting] = useState(false);
  const react = useAction((base, v: { emoji: string; on: boolean }) => api(v.on ? "PUT" : "DELETE", `${base}/messages/${m.id}/reactions/${encodeURIComponent(v.emoji)}`));
  const edit = useAction((base, body: string) => api("PATCH", `${base}/messages/${m.id}`, { body }), { onSuccess: () => setEditing(false) });
  const remove = useAction((base) => api("DELETE", `${base}/messages/${m.id}`), { onSuccess: () => setDeleting(false) });
  const suggested = m.proposals.map((p) => proposals.data?.find((x) => x.id === p.id)).filter((p) => !!p);
  const tool = "grid size-8 place-items-center rounded-full hover:bg-muted [&_svg]:size-4";

  return (
    <div className={cn("group relative -mx-2 flex gap-3 rounded-lg px-2", grouped ? "py-0.5" : "mt-3 py-1", highlighted && "bg-sun-soft")}>
      <div className="w-9 shrink-0">{!grouped && <Avatar name={m.sender_name} className="size-9" />}</div>
      <div className="min-w-0 flex-1">
        {!grouped && <p className="text-sm"><span className="font-bold">{mine ? "You" : m.sender_name}</span> <time dateTime={m.created_at} className="text-muted-foreground">{timeOf(m.created_at, me.timezone)}</time></p>}
        {m.reply_to && <a href={`#m-${m.reply_to.id}`} className="my-1 block w-fit max-w-full truncate rounded-md bg-muted px-3 py-1 text-sm text-muted-foreground"><b>{m.reply_to.sender_name}</b> {m.reply_to.body}</a>}
        {m.deleted ? <p className="text-muted-foreground">Message deleted</p> : editing ? (
          <form onSubmit={(e) => { e.preventDefault(); if (draft.trim()) edit.mutate(draft.trim()); }} className="space-y-2">
            <Textarea autoFocus aria-label="Edit message" className="field-sizing-content min-h-12" value={draft} onChange={(e) => setDraft(e.target.value)} onKeyDown={(e) => e.key === "Escape" && setEditing(false)} />
            <div className="flex gap-2"><Button type="submit" size="sm" loading={edit.isPending}>Save</Button><Button size="sm" variant="ghost" onClick={() => setEditing(false)}>Cancel</Button></div>
          </form>
        ) : m.body && <p className="max-w-prose break-words whitespace-pre-wrap"><Text>{m.body}</Text>{m.edited_at && <span className="text-xs text-muted-foreground"> (edited)</span>}</p>}
        {m.attachments.length > 0 && (
          <ul className="mt-1.5 flex flex-wrap gap-2">
            {m.attachments.map((f) => (
              <li key={f.id}>
                {f.content_type.startsWith("image/") ? (
                  // eslint-disable-next-line @next/next/no-img-element -- signed, short-lived addresses can't go through the image optimizer
                  <a href={f.url} target="_blank" rel="noopener noreferrer"><img src={f.url} alt={f.name} className="max-h-72 max-w-full rounded-lg border sm:max-w-sm" /></a>
                ) : f.content_type.startsWith("audio/") ? <audio controls preload="metadata" src={f.url} aria-label={f.name} className="h-11 max-w-full" /> : (
                  <a href={f.url} target="_blank" rel="noopener noreferrer" className="flex items-center gap-3 rounded-lg border px-4 py-2.5 hover:bg-muted">
                    <FileText className="size-5 text-primary" aria-hidden /><span><span className="block max-w-60 truncate font-semibold">{f.name}</span><span className="text-sm text-muted-foreground">{fileSize(f.size_bytes)}</span></span>
                  </a>
                )}
              </li>
            ))}
          </ul>
        )}
        {m.commitments.map((c) => (
          <Link key={c.id} href={`/w/${company.slug}/ledger/${c.id}`} className="mt-1.5 flex w-fit max-w-full items-center gap-2 rounded-full bg-muted py-1 pr-4 pl-1.5 text-sm font-semibold hover:bg-primary-soft">
            <Mark status={c.status} className="text-sm" /><span className="truncate">{c.title}</span>
          </Link>
        ))}
        {suggested.map((p) => <div key={p.id} className="mt-2 max-w-xl"><ProposalCard proposal={p} compact /></div>)}
        {m.reactions.length > 0 && (
          <ul className="mt-1.5 flex flex-wrap gap-1.5">
            {m.reactions.map((r) => (
              <li key={r.emoji}>
                <button type="button" title={r.names.join(", ")} aria-pressed={r.mine} onClick={() => react.mutate({ emoji: r.emoji, on: !r.mine })}
                  className={cn("rounded-full border px-2.5 py-0.5 text-sm tabular-nums", r.mine ? "border-primary bg-primary-soft" : "hover:bg-muted")}>{r.emoji} {r.count}</button>
              </li>
            ))}
          </ul>
        )}
      </div>
      {!m.deleted && !editing && m.kind !== "system" && (
        <div className="absolute -top-3 right-2 flex rounded-full border bg-popover opacity-0 shadow-sm group-focus-within:opacity-100 group-hover:opacity-100 has-data-[state=open]:opacity-100 pointer-coarse:opacity-100">
          <DropdownMenu>
            <DropdownMenuTrigger className={tool} aria-label="Add a reaction"><SmilePlus /></DropdownMenuTrigger>
            <DropdownMenuContent className="flex min-w-0">
              {EMOJI.map((e) => <DropdownMenuItem key={e} aria-label={e} className="px-2 text-lg" onSelect={() => react.mutate({ emoji: e, on: true })}>{e}</DropdownMenuItem>)}
            </DropdownMenuContent>
          </DropdownMenu>
          <button type="button" className={tool} aria-label="Reply" title="Reply" onClick={onReply}><Reply /></button>
          {m.body && <button type="button" className={tool} aria-label="Make this a commitment" title="Make this a commitment" onClick={() => setCommitting(true)}><ListPlus /></button>}
          {mine && m.body && <button type="button" className={tool} aria-label="Edit" title="Edit" onClick={() => { setDraft(m.body); setEditing(true); }}><Pencil /></button>}
          {mine && <button type="button" className={cn(tool, "text-destructive")} aria-label="Delete" title="Delete" onClick={() => setDeleting(true)}><Trash2 /></button>}
        </div>
      )}
      <ConfirmDialog open={deleting} onOpenChange={setDeleting} title="Delete this message?" action="Delete" pending={remove.isPending} onConfirm={() => remove.mutate(undefined)}>
        The text and any files are removed for everyone. This can&apos;t be undone.
      </ConfirmDialog>
      <CommitmentDialog open={committing} onOpenChange={setCommitting} defaults={{ title: m.body.split("\n")[0].slice(0, 200), message_id: m.id, responsible_id: m.sender_id ?? undefined }} />
    </div>
  );
}

function Details({ c }: { c: Conversation }) {
  const { viewer } = useWorkspace();
  const [adding, setAdding] = useState<string[]>([]);
  const change = useAction((base, body: object) => api("PATCH", `${base}/conversations/${c.id}`, body), { success: "Conversation updated", onSuccess: () => setAdding([]) });
  const editable = c.kind === "group" || c.kind === "project";
  return (
    <DialogContent title={c.title}>
      <h3 className="font-sans text-sm font-semibold tracking-normal">People</h3>
      <ul className="mt-2">
        {c.members.map((m) => (
          <li key={m.member_id} className="flex items-center gap-3 py-1.5">
            <Avatar name={m.name} /><span className="flex-1">{m.name}{m.member_id === viewer.member_id && " (you)"}</span>
            <span className="text-sm text-muted-foreground">{m.online ? "Online" : ""}</span>
            {editable && m.member_id === viewer.member_id && <Button size="sm" variant="ghost" onClick={() => change.mutate({ remove_member_ids: [m.member_id] })}>Leave</Button>}
            {editable && m.member_id !== viewer.member_id && c.created_by === viewer.member_id && <Button size="sm" variant="ghost" onClick={() => change.mutate({ remove_member_ids: [m.member_id] })}>Remove</Button>}
          </li>
        ))}
      </ul>
      {editable && (
        <div className="mt-5 space-y-3 border-t pt-5">
          <PeoplePicker label="Add people" value={adding} onChange={setAdding} exclude={c.members.map((m) => m.member_id)} />
          <Button disabled={!adding.length} loading={change.isPending} onClick={() => change.mutate({ add_member_ids: adding })}>Add</Button>
        </div>
      )}
    </DialogContent>
  );
}
