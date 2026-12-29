"use client";

import { useEffect, useRef, useState } from "react";
import { FileText, Mic, Paperclip, SendHorizontal, Square, X } from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { api, message } from "@/lib/api";
import { useAction } from "@/lib/queries";
import { useRealtime } from "@/lib/realtime";
import type { Attachment, Message } from "@/lib/types";
import { fileSize } from "@/lib/utils";
import { useWorkspace } from "@/lib/workspace";

export function useUpload() {
  const { company } = useWorkspace();
  return async (file: File) => {
    if (file.size > 25 * 1024 * 1024) throw new Error(`${file.name} is over 25 MB.`);
    const form = new FormData();
    form.append("file", file);
    return api<Attachment>("POST", `/companies/${company.id}/attachments`, form);
  };
}

export function Composer({ conversationId, replyTo, clearReply }: { conversationId: string; replyTo: Message | null; clearReply: () => void }) {
  const { sendTyping } = useRealtime();
  const upload = useUpload();
  const [body, setBody] = useState("");
  const [files, setFiles] = useState<Attachment[]>([]);
  const [uploading, setUploading] = useState(0);
  const picker = useRef<HTMLInputElement>(null);
  const box = useRef<HTMLTextAreaElement>(null);
  const send = useAction(
    (base, v: { body: string; attachment_ids: string[]; voice?: boolean }) => api("POST", `${base}/conversations/${conversationId}/messages`, { ...v, reply_to_id: replyTo?.id ?? null }),
    { onSuccess: (_, v) => { if (!v.voice) { setBody(""); setFiles([]); } clearReply(); } },
  );
  useEffect(() => { if (replyTo) box.current?.focus(); }, [replyTo]);

  const add = async (list: FileList | File[]) => {
    for (const file of [...list].slice(0, 10 - files.length)) {
      setUploading((n) => n + 1);
      try {
        const saved = await upload(file);
        setFiles((f) => [...f, saved]);
      } catch (e) {
        toast.error(message(e));
      } finally {
        setUploading((n) => n - 1);
      }
    }
  };
  const submit = () => {
    if ((!body.trim() && !files.length) || uploading || send.isPending) return;
    send.mutate({ body: body.trim(), attachment_ids: files.map((f) => f.id) });
  };
  return (
    <form className="mx-4 mb-4 rounded-xl border border-input bg-card p-2 focus-within:border-primary" onSubmit={(e) => { e.preventDefault(); submit(); }}
      onDragOver={(e) => e.preventDefault()} onDrop={(e) => { e.preventDefault(); void add(e.dataTransfer.files); }}>
      {replyTo && (
        <div className="mx-1 mb-2 flex items-center gap-2 rounded-md bg-muted px-3 py-1.5 text-sm">
          <span className="min-w-0 flex-1 truncate">Replying to <b>{replyTo.sender_name}</b>: {replyTo.body || "Attachment"}</span>
          <button type="button" onClick={clearReply} aria-label="Cancel reply"><X className="size-4" /></button>
        </div>
      )}
      {(files.length > 0 || uploading > 0) && (
        <ul className="mx-1 mb-2 flex flex-wrap gap-2">
          {files.map((f) => (
            <li key={f.id} className="flex items-center gap-2 rounded-md bg-muted px-3 py-1.5 text-sm">
              <FileText className="size-4" aria-hidden /><span className="max-w-48 truncate">{f.name}</span><span className="text-muted-foreground">{fileSize(f.size_bytes)}</span>
              <button type="button" aria-label={`Remove ${f.name}`} onClick={() => setFiles((x) => x.filter((y) => y.id !== f.id))}><X className="size-4" /></button>
            </li>
          ))}
          {uploading > 0 && <li role="status" className="px-2 py-1.5 text-sm text-muted-foreground">Uploading…</li>}
        </ul>
      )}
      <div className="flex items-end gap-1">
        <input ref={picker} type="file" multiple hidden onChange={(e) => { if (e.target.files) void add(e.target.files); e.target.value = ""; }} />
        <Button variant="ghost" size="icon" aria-label="Attach files" onClick={() => picker.current?.click()}><Paperclip /></Button>
        <textarea ref={box} rows={1} aria-label="Message" placeholder="Write a message" value={body} maxLength={8000}
          className="field-sizing-content max-h-44 min-h-10 flex-1 resize-none bg-transparent px-2 py-2 outline-none placeholder:text-muted-foreground"
          onChange={(e) => { setBody(e.target.value); if (e.target.value) sendTyping(conversationId); }}
          onPaste={(e) => { if (e.clipboardData.files.length) { e.preventDefault(); void add(e.clipboardData.files); } }}
          onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) { e.preventDefault(); submit(); } }} />
        {body.trim() || files.length ? (
          <Button type="submit" size="icon" aria-label="Send" loading={send.isPending} disabled={uploading > 0}>{!send.isPending && <SendHorizontal />}</Button>
        ) : (
          <VoiceButton onRecorded={async (file) => { const saved = await upload(file); await send.mutateAsync({ body: "", attachment_ids: [saved.id], voice: true }); }} />
        )}
      </div>
    </form>
  );
}

function VoiceButton({ onRecorded }: { onRecorded: (file: File) => Promise<void> }) {
  const [seconds, setSeconds] = useState<number | null>(null);
  const [busy, setBusy] = useState(false);
  const recorder = useRef<MediaRecorder | null>(null);
  const keep = useRef(true);
  useEffect(() => {
    if (seconds === null) return;
    const t = setTimeout(() => (seconds >= 300 ? recorder.current?.stop() : setSeconds(seconds + 1)), 1000);
    return () => clearTimeout(t);
  }, [seconds]);
  useEffect(() => () => { keep.current = false; if (recorder.current?.state === "recording") recorder.current.stop(); }, []);

  const start = async () => {
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      const type = ["audio/webm;codecs=opus", "audio/mp4"].find((t) => MediaRecorder.isTypeSupported(t));
      const r = new MediaRecorder(stream, type ? { mimeType: type } : undefined);
      const parts: Blob[] = [];
      keep.current = true;
      r.ondataavailable = (e) => parts.push(e.data);
      r.onstop = async () => {
        stream.getTracks().forEach((t) => t.stop());
        setSeconds(null);
        if (!keep.current) return;
        const base = r.mimeType.split(";")[0];
        setBusy(true);
        try {
          await onRecorded(new File(parts, `Voice message.${base === "audio/mp4" ? "m4a" : "webm"}`, { type: base }));
        } catch (e) {
          toast.error(message(e));
        } finally {
          setBusy(false);
        }
      };
      r.start();
      recorder.current = r;
      setSeconds(0);
    } catch {
      toast.error("Punct. can't use your microphone. Allow it in your browser's site settings.");
    }
  };
  if (seconds !== null) {
    return (
      <div className="flex items-center gap-1">
        <span role="timer" className="px-2 text-sm font-semibold text-destructive tabular-nums">{Math.floor(seconds / 60)}:{String(seconds % 60).padStart(2, "0")}</span>
        <Button variant="ghost" size="icon" aria-label="Discard recording" onClick={() => { keep.current = false; recorder.current?.stop(); }}><X /></Button>
        <Button size="icon" aria-label="Stop and send" onClick={() => recorder.current?.stop()}><Square /></Button>
      </div>
    );
  }
  return <Button variant="ghost" size="icon" aria-label="Record a voice message" loading={busy} onClick={start}>{!busy && <Mic />}</Button>;
}
