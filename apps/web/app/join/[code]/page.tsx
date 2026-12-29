"use client";

import { useParams } from "next/navigation";
import { useMutation, useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { Lobby, Room, type Joined } from "@/components/meetings/room";
import { Button } from "@/components/ui/button";
import { Field, FormError, Input } from "@/components/ui/field";
import { api, ApiError, message } from "@/lib/api";
import { browserTimezone, when } from "@/lib/utils";

type Preview = { title: string; company_name: string; host_name: string | null; status: string; starts_at: string; transcribed: boolean };
type State = { status: string; transcription_enabled: boolean; recording: boolean; recording_requested: boolean; agreed_to_ai: boolean; chat: { id: string; sender_name: string; body: string }[] };

/** For people without an account. The link opens one meeting and nothing else. */
export default function GuestPage() {
  const { code } = useParams<{ code: string }>();
  const [name, setName] = useState("");
  const [left, setLeft] = useState(false);
  const preview = useQuery({ queryKey: ["guest", code], queryFn: () => api<Preview>("POST", "/guest/preview", { code }), refetchInterval: 10_000 });
  const join = useMutation({ mutationFn: (acknowledge_ai: boolean) => api<Joined & { session: string }>("POST", "/guest/join", { code, name: name.trim(), acknowledge_ai }) });
  const session = { "X-Guest-Session": join.data?.session ?? "" };
  const state = useQuery({ queryKey: ["guest-state", code], queryFn: () => api<State>("GET", "/guest/state", undefined, session), enabled: !!join.data && !left, refetchInterval: 3000, retry: false });
  const over = left || (state.error instanceof ApiError && state.error.status === 410) || state.data?.status === "ended";

  if (preview.error && !preview.data) return <Lobby title="This link doesn't work"><p>{message(preview.error)} Ask the host for a new one.</p></Lobby>;
  if (!preview.data) return <Lobby title="Opening the meeting…"><p className="text-muted-foreground">One moment.</p></Lobby>;
  const p = preview.data;
  if (over || p.status === "ended") return <Lobby title={left ? "You left the meeting" : "This meeting is over"}>{left && <Button onClick={() => location.reload()}>Join again</Button>}</Lobby>;
  if (join.data) {
    const s = state.data;
    return (
      <Room title={p.title} joined={join.data} onLeave={() => { if (!left) { setLeft(true); void api("POST", "/guest/leave", undefined, session).catch(() => {}); } }}
        state={{ transcribing: s?.transcription_enabled ?? p.transcribed, recording: s?.recording ?? false, recordingRequested: s?.recording_requested ?? false, agreed: s?.agreed_to_ai ?? p.transcribed, chat: s?.chat ?? [] }}
        onAgree={async () => { await api("POST", "/guest/acknowledge", undefined, session); await state.refetch(); }}
        onChat={async (body) => { await api("POST", "/guest/chat", { body }, session); await state.refetch(); }}
        onClip={(clip, a, b) => { const f = new FormData(); f.append("file", clip); f.append("starts_ms", String(a)); f.append("ends_ms", String(b)); return api("POST", "/guest/audio", f, session); }} />
    );
  }
  const live = p.status === "live";
  return (
    <Lobby title={p.title} subtitle={`${p.host_name ?? "Someone"} at ${p.company_name}, ${when(p.starts_at, browserTimezone())}`} notice={p.transcribed}>
      {live ? (
        <form className="space-y-5" onSubmit={(e) => { e.preventDefault(); join.mutate(p.transcribed); }}>
          <Field label="Your name">{(f) => <Input {...f} required maxLength={80} autoComplete="name" value={name} onChange={(e) => setName(e.target.value)} />}</Field>
          <FormError>{join.error && message(join.error)}</FormError>
          <Button type="submit" size="lg" loading={join.isPending}>{p.transcribed ? "Agree and join" : "Join meeting"}</Button>
        </form>
      ) : <p role="status">The host hasn&apos;t started yet. This page updates by itself.</p>}
    </Lobby>
  );
}
