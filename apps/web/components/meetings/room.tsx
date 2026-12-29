"use client";

import "@livekit/components-styles";
import { useState } from "react";
import { Circle, ListChecks, MessageSquare, NotebookPen, PhoneOff, Users, X } from "lucide-react";
import { CarouselLayout, FocusLayout, FocusLayoutContainer, GridLayout, LiveKitRoom, ParticipantTile, RoomAudioRenderer, TrackToggle, useConnectionState, useLocalParticipant, useTracks } from "@livekit/components-react";
import { ConnectionState, Track } from "livekit-client";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/field";
import { cn } from "@/lib/utils";
import { useClips } from "./use-clips";

export type RoomState = {
  transcribing: boolean;
  recording: boolean;
  recordingRequested: boolean;
  agreed: boolean;
  chat: { id: string; sender_name: string; body: string }[];
};
export type Joined = { token: string; url: string; started_at: string };
type Panel = "people" | "chat" | "notes" | "actions";

type Props = {
  title: string;
  joined: Joined;
  state: RoomState;
  people?: React.ReactNode;
  notes?: React.ReactNode;
  actions?: React.ReactNode;
  hostControls?: React.ReactNode;
  onAgree: () => void;
  onChat: (body: string) => Promise<unknown>;
  onClip: (clip: File, startMs: number, endMs: number) => Promise<void>;
  onLeave: () => void;
};

/** The meeting room, shared by members and guests. */
export function Room(props: Props) {
  // "failed" means we never got in; losing an established connection is handled by leaving.
  const [state, setState] = useState<"trying" | "in" | "failed">("trying");
  const [attempt, setAttempt] = useState(0);
  return (
    <LiveKitRoom key={attempt} token={props.joined.token} serverUrl={props.joined.url} connect audio video data-lk-theme="default"
      className="dark flex! h-dvh! flex-col bg-frame! text-frame-foreground"
      onConnected={() => setState("in")}
      onDisconnected={() => (state === "in" ? props.onLeave() : setState("failed"))}
      onMediaDeviceFailure={() => toast.error("Punct. can't use your camera or microphone. Check your browser's site settings.")}
      onError={() => setState((s) => (s === "in" ? s : "failed"))}>
      <Inside {...props} failed={state === "failed"} retry={() => { setState("trying"); setAttempt((n) => n + 1); }} />
      <RoomAudioRenderer />
    </LiveKitRoom>
  );
}

function Inside({ title, joined, state, people, notes, actions, hostControls, onAgree, onChat, onClip, onLeave, failed, retry }: Props & { failed: boolean; retry: () => void }) {
  const [panel, setPanel] = useState<Panel | null>(null);
  const [text, setText] = useState("");
  const connection = useConnectionState();
  const { microphoneTrack, isMicrophoneEnabled } = useLocalParticipant();
  useClips(microphoneTrack?.track?.mediaStreamTrack, state.transcribing && state.agreed && isMicrophoneEnabled, joined.started_at, onClip);
  const tracks = useTracks([{ source: Track.Source.Camera, withPlaceholder: true }, { source: Track.Source.ScreenShare, withPlaceholder: false }], { onlySubscribed: false });
  const screen = tracks.find((t) => t.source === Track.Source.ScreenShare && t.publication);
  const asks = (state.transcribing || state.recordingRequested) && !state.agreed;
  const panels = [["people", "People", Users, people], ["chat", "Chat", MessageSquare, true], ["notes", "Notes", NotebookPen, notes], ["actions", "Action items", ListChecks, actions]] as const;
  return (
    <>
      <header className="flex flex-wrap items-center gap-x-4 gap-y-1 px-5 py-3">
        <h1 className="min-w-0 truncate text-xl font-bold">{title}</h1>
        <div role="status" className="flex items-center gap-3 text-sm">
          {!failed && connection !== ConnectionState.Connected && <span className="text-sun">{connection === ConnectionState.Reconnecting ? "Reconnecting…" : "Connecting…"}</span>}
          {state.recording && <span className="flex items-center gap-1.5 font-semibold text-destructive"><Circle className="size-3 fill-current" /> Recording</span>}
          {state.transcribing && <span className="font-semibold text-success">{state.agreed ? "AI transcription is on" : "AI transcription is on, but not for you"}</span>}
        </div>
        <div className="ml-auto flex gap-2">{hostControls}</div>
      </header>
      {asks && (
        <div role="alert" className="mx-5 mb-3 flex flex-wrap items-center gap-4 rounded-lg bg-sun px-5 py-3 text-[#1a1939]">
          <p className="flex-1 basis-72 font-medium">{state.recordingRequested && !state.recording ? "The host wants to record this meeting." : "This meeting is being transcribed by AI."} Until you agree, your voice isn&apos;t transcribed. You can also leave.</p>
          <Button className="bg-[#1a1939] text-white hover:bg-[#1a1939]/85" onClick={onAgree}>I agree</Button>
        </div>
      )}
      <div className="flex min-h-0 flex-1 gap-3 px-3">
        <div className={cn("min-w-0 flex-1 overflow-hidden rounded-xl", panel && "max-md:hidden")}>
          {failed ? (
            <div role="alert" className="grid h-full place-items-center rounded-xl bg-frame-hover p-8 text-center">
              <div className="max-w-sm"><p className="font-display text-2xl font-bold">The video server can&apos;t be reached</p><p className="mt-2 text-frame-muted">Check your connection. Chat and notes still work while you wait.</p><Button variant="sun" className="mt-5" onClick={retry}>Try again</Button></div>
            </div>
          ) : screen ? (
            <FocusLayoutContainer className="h-full"><CarouselLayout tracks={tracks.filter((t) => t !== screen)}><ParticipantTile /></CarouselLayout><FocusLayout trackRef={screen} /></FocusLayoutContainer>
          ) : <GridLayout tracks={tracks} className="h-full"><ParticipantTile /></GridLayout>}
        </div>
        {panel && (
          <aside aria-label={panels.find(([k]) => k === panel)![1]} className="flex w-full flex-col rounded-xl bg-background text-foreground md:w-80">
            <div className="flex items-center justify-between px-5 pt-4 pb-2"><h2 className="text-xl font-bold">{panels.find(([k]) => k === panel)![1]}</h2><button type="button" aria-label="Close panel" onClick={() => setPanel(null)}><X className="size-5" /></button></div>
            {panel === "chat" ? (
              <>
                <ul className="min-h-0 flex-1 space-y-3 overflow-y-auto px-5 py-2" aria-live="polite">
                  {!state.chat.length && <li className="text-sm text-muted-foreground">Messages here stay with the meeting.</li>}
                  {state.chat.map((m) => <li key={m.id}><b className="text-sm">{m.sender_name}</b><p className="break-words">{m.body}</p></li>)}
                </ul>
                <form className="p-3" onSubmit={async (e) => { e.preventDefault(); const body = text.trim(); if (!body) return; setText(""); try { await onChat(body); } catch { setText(body); toast.error("That message wasn't sent. Try again."); } }}>
                  <Input aria-label="Message everyone in the meeting" placeholder="Message everyone" maxLength={2000} value={text} onChange={(e) => setText(e.target.value)} />
                </form>
              </>
            ) : <div className="min-h-0 flex-1 overflow-y-auto px-5 pb-5">{panel === "people" ? people : panel === "notes" ? notes : actions}</div>}
          </aside>
        )}
      </div>
      <footer className="flex flex-wrap items-center justify-center gap-2 px-3 py-4">
        <TrackToggle source={Track.Source.Microphone} className="rounded-full! px-5!">Mic</TrackToggle>
        <TrackToggle source={Track.Source.Camera} className="rounded-full! px-5!">Camera</TrackToggle>
        <TrackToggle source={Track.Source.ScreenShare} className="rounded-full! px-5!">Share screen</TrackToggle>
        <span className="mx-1 h-6 w-px bg-frame-hover" />
        {panels.map(([k, label, Icon, content]) => content && (
          <button key={k} type="button" aria-label={label} title={label} aria-pressed={panel === k} onClick={() => setPanel(panel === k ? null : k)}
            className={cn("grid size-11 place-items-center rounded-full", panel === k ? "bg-background text-foreground" : "bg-frame-hover hover:bg-frame-hover/70")}><Icon className="size-5" /></button>
        ))}
        <Button variant="destructive" size="lg" className="ml-1" onClick={onLeave}><PhoneOff /> Leave</Button>
      </footer>
    </>
  );
}

/** Shown before entering a meeting that is transcribed or recorded, and for anything that stops you joining. */
export function Lobby({ title, subtitle, notice, children }: { title: string; subtitle?: React.ReactNode; notice?: boolean; children: React.ReactNode }) {
  return (
    <main className="grid min-h-dvh place-items-center bg-frame p-6 text-frame-foreground">
      <div className="w-full max-w-lg rounded-xl bg-background p-8 text-foreground">
        <h1 className="text-4xl font-extrabold">{title}</h1>
        {subtitle && <p className="mt-2 text-muted-foreground">{subtitle}</p>}
        {notice && (
          <div className="mt-5 rounded-lg bg-sun-soft p-4 text-sun-ink">
            <p className="font-semibold">This meeting is transcribed or recorded.</p>
            <p className="mt-1 text-sm">What you say is turned into text by an AI service, then used to write a summary and find commitments. The people invited can read it. Your audio clips are deleted once they&apos;re transcribed.</p>
          </div>
        )}
        <div className="mt-6">{children}</div>
      </div>
    </main>
  );
}
