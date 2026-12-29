"use client";

import { useEffect, useRef } from "react";

const MIN = 4000;
const MAX = 25_000;
const PAUSE = 900;
const LOUD = 0.012;

/**
 * Cuts your own microphone into short clips at natural pauses and hands over the ones with speech.
 * Each person sends only their own voice, so the transcript always knows who spoke. Nothing runs
 * unless `active`, which requires that this person agreed and isn't muted.
 */
export function useClips(track: MediaStreamTrack | undefined, active: boolean, startedAt: string | undefined, send: (clip: File, startMs: number, endMs: number) => Promise<void>) {
  const sender = useRef(send);
  useEffect(() => { sender.current = send; });
  useEffect(() => {
    if (!track || !active || !startedAt || typeof MediaRecorder === "undefined") return;
    const type = ["audio/webm;codecs=opus", "audio/mp4"].find((t) => MediaRecorder.isTypeSupported(t));
    const zero = Date.parse(startedAt);
    const stream = new MediaStream([track]);
    const audio = new AudioContext();
    const meter = audio.createAnalyser();
    meter.fftSize = 1024;
    audio.createMediaStreamSource(stream).connect(meter);
    const samples = new Float32Array(meter.fftSize);
    let recorder: MediaRecorder | null = null;
    let began = 0;
    let spoken = 0;
    let lastLoud = 0;
    let stopped = false;

    const begin = () => {
      const parts: Blob[] = [];
      const r = new MediaRecorder(stream, type ? { mimeType: type } : undefined);
      const from = Date.now();
      began = from;
      spoken = 0;
      r.ondataavailable = (e) => parts.push(e.data);
      r.onstop = () => {
        if (spoken < 350) return;
        const base = r.mimeType.split(";")[0];
        const clip = new File(parts, base === "audio/mp4" ? "clip.m4a" : "clip.webm", { type: base });
        void sender.current(clip, Math.max(0, from - zero), Math.max(0, Date.now() - zero)).catch(() => {});
      };
      r.start();
      recorder = r;
    };
    begin();
    const timer = setInterval(() => {
      meter.getFloatTimeDomainData(samples);
      const now = Date.now();
      if (Math.sqrt(samples.reduce((n, x) => n + x * x, 0) / samples.length) > LOUD) {
        spoken += 100;
        lastLoud = now;
      }
      const age = now - began;
      if (age > MAX || (age > MIN && spoken > 0 && now - lastLoud > PAUSE)) {
        recorder?.stop();
        if (!stopped) begin();
      }
    }, 100);
    return () => {
      stopped = true;
      clearInterval(timer);
      if (recorder?.state === "recording") recorder.stop();
      void audio.close();
    };
  }, [track, active, startedAt]);
}
