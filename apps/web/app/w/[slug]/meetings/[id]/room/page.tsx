"use client";

import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useMutation } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { Lobby, Room, type Joined } from "@/components/meetings/room";
import { ProposalCard } from "@/components/proposal-card";
import { StatusMark } from "@/components/brand";
import { Button } from "@/components/ui/button";
import { FormError, Select, Textarea } from "@/components/ui/field";
import { Avatar, LoadError, LoadingRows } from "@/components/ui/misc";
import { api, ApiError, message } from "@/lib/api";
import { useAction, useMeeting, useScoped } from "@/lib/queries";
import type { MeetingDetail, Proposal } from "@/lib/types";
import { when } from "@/lib/utils";
import { useWorkspace } from "@/lib/workspace";

export default function RoomPage() {
  const { id } = useParams<{ id: string }>();
  const meeting = useMeeting(id);
  if (meeting.error && !meeting.data) return <div className="p-8"><LoadError error={meeting.error} retry={() => meeting.refetch()} /></div>;
  if (!meeting.data) return <div className="p-8"><LoadingRows /></div>;
  // The room covers the whole window, sidebar included.
  return createPortal(<div className="fixed inset-0 z-30 overflow-y-auto"><Entry m={meeting.data} /></div>, document.body);
}

function Entry({ m }: { m: MeetingDetail }) {
  const { company, me, viewer } = useWorkspace();
  const router = useRouter();
  const [joined, setJoined] = useState<Joined | null>(null);
  const back = `/w/${company.slug}/meetings/${m.id}`;
  const notice = m.transcription_enabled || m.recording;
  const join = useMutation({
    mutationFn: (acknowledge_ai: boolean) => api<Joined>("POST", `/companies/${company.id}/meetings/${m.id}/join`, { acknowledge_ai }),
    onSuccess: setJoined,
  });
  // The server has the last word on whether consent is needed.
  const asked = notice || (join.error instanceof ApiError && join.error.code === "ai_notice");
  if (joined) return <Live m={m} joined={joined} leave={() => { void api("POST", `/companies/${company.id}/meetings/${m.id}/leave`).catch(() => {}); router.push(back); }} />;
  return (
    <Lobby title={m.title} subtitle={m.status === "ended" ? "This meeting is over." : when(m.starts_at, me.timezone)} notice={asked}>
      <FormError>{join.error && !(join.error instanceof ApiError && join.error.code === "ai_notice") && message(join.error)}</FormError>
      <div className="mt-4 flex gap-2">
        {m.status !== "ended" && <Button size="lg" loading={join.isPending} onClick={() => join.mutate(asked)}>{asked ? "Agree and join" : m.host_id === viewer.member_id && m.status !== "live" ? "Start meeting" : "Join meeting"}</Button>}
        <Button asChild size="lg" variant="ghost"><Link href={back}>Go back</Link></Button>
      </div>
    </Lobby>
  );
}

function Live({ m, joined, leave }: { m: MeetingDetail; joined: Joined; leave: () => void }) {
  const { company, viewer } = useWorkspace();
  const host = m.host_id === viewer.member_id;
  const path = `/companies/${company.id}/meetings/${m.id}`;
  const chat = useScoped<{ id: string; sender_name: string; body: string }[]>(["meeting", m.id, "chat"], `/meetings/${m.id}/chat`);
  const proposals = useScoped<Proposal[]>(["proposals", "meeting", m.id], `/proposals?meeting_id=${m.id}`);
  const mine = m.participants.find((p) => p.member_id === viewer.member_id);
  const agree = useAction((base) => api("POST", `${base}/meetings/${m.id}/acknowledge`));
  const transcription = useAction((base, on: boolean) => api("POST", `${base}/meetings/${m.id}/transcription`, { on }));
  const recording = useAction((base, on: boolean) => api("POST", `${base}/meetings/${m.id}/recording`, { on }));
  const end = useAction((base) => api("POST", `${base}/meetings/${m.id}/end`), { onSuccess: leave });
  const remove = useAction((base, id: string) => api("DELETE", `${base}/meetings/${m.id}/participants/${id}`));
  const left = useRef(false);
  useEffect(() => {
    if (m.status === "ended" && !left.current) { left.current = true; leave(); }
  }, [m.status, leave]);
  const here = m.participants.filter((p) => p.joined);
  const waiting = here.filter((p) => !p.agreed_to_ai);
  return (
    <Room title={m.title} joined={joined} onLeave={leave} onAgree={() => agree.mutate(undefined)}
      state={{ transcribing: m.transcription_enabled, recording: m.recording, recordingRequested: m.recording || recording.isSuccess && waiting.length > 0, agreed: !!mine?.agreed_to_ai, chat: chat.data ?? [] }}
      onChat={async (body) => { await api("POST", `${path}/chat`, { body }); await chat.refetch(); }}
      onClip={(clip, a, b) => { const f = new FormData(); f.append("file", clip); f.append("starts_ms", String(a)); f.append("ends_ms", String(b)); return api("POST", `${path}/audio`, f); }}
      hostControls={host && (
        <>
          {m.can_transcribe && <Button size="sm" variant="sun" loading={transcription.isPending} onClick={() => transcription.mutate(!m.transcription_enabled)}>{m.transcription_enabled ? "Stop transcribing" : "Transcribe"}</Button>}
          {m.can_record && <Button size="sm" variant="sun" loading={recording.isPending} title={waiting.length ? `Waiting for ${waiting.map((p) => p.name).join(", ")} to agree` : undefined} onClick={() => recording.mutate(!m.recording)}>{m.recording ? "Stop recording" : waiting.length && recording.isSuccess ? "Try recording again" : "Record"}</Button>}
          <Button size="sm" variant="destructive" loading={end.isPending} onClick={() => end.mutate(undefined)}>End for everyone</Button>
        </>
      )}
      people={<ul>{here.map((p) => <li key={p.id} className="flex items-center gap-3 py-2"><Avatar name={p.name} /><span className="flex-1">{p.name}{p.member_id === m.host_id && <span className="block text-sm text-muted-foreground">Host</span>}{!p.member_id && <span className="block text-sm text-muted-foreground">Guest</span>}</span>{host && p.member_id !== viewer.member_id && <Button size="sm" variant="ghost" onClick={() => remove.mutate(p.id)}>Remove</Button>}</li>)}</ul>}
      notes={<Notes m={m} />}
      actions={
        <div className="space-y-3">
          {!m.transcription_enabled && <p className="text-sm text-muted-foreground">Action items are found while the meeting is being transcribed.</p>}
          {m.transcription_enabled && !m.commitments.length && !proposals.data?.length && <p className="text-sm text-muted-foreground">Nothing yet. Commitments appear here shortly after they&apos;re made. Each person sees the ones they need to confirm.</p>}
          {proposals.data?.map((p) => <ProposalCard key={p.id} proposal={p} compact />)}
          {m.commitments.map((c) => <p key={c.id} className="flex items-center gap-3"><StatusMark status={c.status} /><span className="font-semibold">{c.title}<span className="block text-sm font-normal text-muted-foreground">{c.responsible_name}</span></span></p>)}
        </div>
      } />
  );
}

function Notes({ m }: { m: MeetingDetail }) {
  const [text, setText] = useState("");
  const [kind, setKind] = useState("note");
  const add = useAction((base, body: object) => api("POST", `${base}/meetings/${m.id}/notes`, body), { onSuccess: () => setText("") });
  const label: Record<string, string> = { decision: "Decision", question: "Question", follow_up: "Follow-up", note: "Note" };
  return (
    <>
      <form className="space-y-2" onSubmit={(e) => { e.preventDefault(); if (text.trim()) add.mutate({ content: text.trim(), kind }); }}>
        <Textarea aria-label="Note" placeholder="Shared with everyone invited" maxLength={2000} value={text} onChange={(e) => setText(e.target.value)} />
        <div className="flex gap-2">
          <Select aria-label="Type of note" value={kind} onChange={(e) => setKind(e.target.value)}>{Object.entries(label).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</Select>
          <Button type="submit" loading={add.isPending} disabled={!text.trim()}>Add</Button>
        </div>
      </form>
      <ul className="mt-4 space-y-3">{m.notes.map((n) => <li key={n.id}><p className="text-sm font-semibold text-primary">{label[n.kind]}</p><p>{n.content}</p><p className="text-sm text-muted-foreground">{n.author ?? "AI"}</p></li>)}</ul>
    </>
  );
}
