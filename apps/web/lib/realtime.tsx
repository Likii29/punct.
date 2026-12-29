"use client";

import { useQueryClient } from "@tanstack/react-query";
import { createContext, useContext, useEffect, useMemo, useRef, useState } from "react";
import { toast } from "sonner";
import { env } from "./env";
import { supabase } from "./supabase";
import { useWorkspace } from "./workspace";

type Event = { type: string; [key: string]: string | null };
type Typing = Record<string, { name: string; until: number }>; // `${conversation}:${member}`
type Value = { connected: boolean; typingIn: (conversationId: string) => string[]; sendTyping: (conversationId: string) => void };

const Context = createContext<Value>({ connected: false, typingIn: () => [], sendTyping: () => {} });
export const useRealtime = () => useContext(Context);

/** One socket per workspace. Events only say what changed; the data is refetched through the API. */
export function RealtimeProvider({ children }: { children: React.ReactNode }) {
  const { company } = useWorkspace();
  const queries = useQueryClient();
  const [connected, setConnected] = useState(false);
  const [typing, setTyping] = useState<Typing>({});
  const socket = useRef<WebSocket | null>(null);

  useEffect(() => {
    let stopped = false;
    let retry = 0;
    let timer: ReturnType<typeof setTimeout>;
    const refresh = (...names: string[]) => names.forEach((n) => void queries.invalidateQueries({ queryKey: ["w", company.id, n] }));

    const handle = (e: Event) => {
      if (e.type === "ready") {
        // Anything may have changed while we were away.
        if (retry > 0) void queries.invalidateQueries({ queryKey: ["w", company.id] });
        retry = 0;
        setConnected(true);
      } else if (e.type === "message") {
        void queries.invalidateQueries({ queryKey: ["w", company.id, "messages", e.conversation_id] });
        refresh("conversations", "notifications", "dashboard");
        setTyping((t) => Object.fromEntries(Object.entries(t).filter(([k]) => !k.startsWith(`${e.conversation_id}:`))));
      } else if (e.type === "read" || e.type === "conversation" || e.type === "presence") refresh("conversations");
      else if (e.type === "typing") {
        setTyping((t) => ({ ...t, [`${e.conversation_id}:${e.member_id}`]: { name: e.name ?? "Someone", until: Date.now() + 4000 } }));
      } else if (e.type === "notification") {
        refresh("notifications", "dashboard");
        if (e.about !== "message" && e.about !== "proposal" && document.visibilityState === "visible") toast(e.title);
      } else if (e.type === "commitment") refresh("commitments", "commitment", "stats", "dashboard", "messages", "meeting");
      else if (e.type === "proposal") refresh("proposals", "notifications", "messages", "meeting");
      else if (e.type === "calendar") refresh("calendar", "appointment", "dashboard");
      else if (e.type === "meeting") {
        void queries.invalidateQueries({ queryKey: ["w", company.id, "meeting", e.meeting_id] });
        refresh("meetings", "calendar");
      }
    };

    const connect = async () => {
      const { data } = await supabase().auth.getSession();
      if (stopped || !data.session) return;
      const ws = new WebSocket(`${env.apiUrl.replace(/^http/, "ws")}/v1/realtime`);
      socket.current = ws;
      ws.onopen = () => ws.send(JSON.stringify({ token: data.session!.access_token, company_id: company.id }));
      ws.onmessage = (m) => handle(JSON.parse(m.data));
      ws.onclose = (e) => {
        setConnected(false);
        if (stopped) return;
        // Access ended: reloading memberships shows the "no access" page.
        if (e.code === 4403) return void queries.invalidateQueries({ queryKey: ["me"] });
        timer = setTimeout(connect, Math.min(30_000, 1000 * 2 ** retry++));
      };
    };
    void connect();
    const ping = setInterval(() => socket.current?.readyState === 1 && socket.current.send('{"type":"ping"}'), 30_000);
    const sweep = setInterval(() => setTyping((t) => {
      const live = Object.entries(t).filter(([, v]) => v.until > Date.now());
      return live.length === Object.keys(t).length ? t : Object.fromEntries(live);
    }), 1000);
    return () => {
      stopped = true;
      clearTimeout(timer);
      clearInterval(ping);
      clearInterval(sweep);
      socket.current?.close();
    };
  }, [company.id, queries]);

  const lastTyping = useRef(0);
  const value = useMemo<Value>(() => ({
    connected,
    typingIn: (id) => Object.entries(typing).filter(([k]) => k.startsWith(`${id}:`)).map(([, v]) => v.name),
    sendTyping: (id) => {
      if (Date.now() - lastTyping.current < 2000 || socket.current?.readyState !== 1) return;
      lastTyping.current = Date.now();
      socket.current.send(JSON.stringify({ type: "typing", conversation_id: id }));
    },
  }), [connected, typing]);
  return <Context value={value}>{children}</Context>;
}
