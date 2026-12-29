import { clsx, type ClassValue } from "clsx";
import { twMerge } from "tailwind-merge";

export const cn = (...inputs: ClassValue[]) => twMerge(clsx(inputs));

/** Only ever follow redirects that stay on this site. */
export function safePath(path: string | null | undefined, fallback = "/") {
  if (!path || !path.startsWith("/") || /^\/[/\\]/.test(path) || /[\r\n\t]/.test(path)) return fallback;
  return path;
}

/** Full page load, so nothing cached for a previous account survives. Never resolves. */
export function hardNavigate(path: string) {
  window.location.assign(path);
  return new Promise<never>(() => {});
}

export const browserTimezone = () => Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC";

export function timezones(current?: string) {
  const all = new Set(["UTC", ...Intl.supportedValuesOf("timeZone")]);
  if (current) all.add(current);
  return [...all].sort();
}

const dayKey = (d: Date, tz: string) => d.toLocaleDateString("en-CA", { timeZone: tz });

/** "Today, 3:00 PM", "Tomorrow, 9:30 AM", "Fri 2 Jan, 11:00 AM" */
export function when(iso: string, tz: string, now = new Date()) {
  const d = new Date(iso);
  const time = d.toLocaleTimeString("en-US", { timeZone: tz, hour: "numeric", minute: "2-digit" });
  const days = Math.round((Date.parse(dayKey(d, tz)) - Date.parse(dayKey(now, tz))) / 86_400_000);
  if (days === 0) return `Today, ${time}`;
  if (days === 1) return `Tomorrow, ${time}`;
  if (days === -1) return `Yesterday, ${time}`;
  return `${d.toLocaleDateString("en-GB", { timeZone: tz, weekday: "short", day: "numeric", month: "short" })}, ${time}`;
}

export function overdueBy(iso: string, now = Date.now()) {
  const hours = Math.floor((now - Date.parse(iso)) / 3_600_000);
  if (hours < 1) return "just now";
  if (hours < 24) return `${plural(hours, "hour")} late`;
  return `${plural(Math.floor(hours / 24), "day")} late`;
}

export const plural = (n: number, one: string, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;

export const initials = (name: string) =>
  name.split(/[\s@.]+/).filter(Boolean).slice(0, 2).map((p) => p[0]!.toUpperCase()).join("");

export const timeOf = (iso: string, tz: string) =>
  new Date(iso).toLocaleTimeString("en-US", { timeZone: tz, hour: "numeric", minute: "2-digit" });

/** The instant at which a wall clock in `tz` shows the given local date and time ("2026-12-29T15:00"). */
export function fromLocal(local: string, tz: string): Date {
  const guess = Date.parse(`${local}Z`);
  const offset = (at: number) => {
    const p = Object.fromEntries(
      new Intl.DateTimeFormat("en-US", { timeZone: tz, hourCycle: "h23", year: "numeric", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit", second: "2-digit" })
        .formatToParts(at).map((x) => [x.type, x.value]),
    );
    return Date.parse(`${p.year}-${p.month}-${p.day}T${p.hour}:${p.minute}:${p.second}Z`) - Math.floor(at / 1000) * 1000;
  };
  // Applying the offset twice settles times next to a daylight-saving change.
  return new Date(guess - offset(guess - offset(guess)));
}

/** The reverse, for filling datetime-local inputs. */
export function toLocal(at: Date | string, tz: string) {
  const d = new Date(at);
  return `${d.toLocaleDateString("en-CA", { timeZone: tz })}T${d.toLocaleTimeString("en-GB", { timeZone: tz, hour: "2-digit", minute: "2-digit" })}`;
}

export const dayOf = (at: Date | string, tz: string) => new Date(at).toLocaleDateString("en-CA", { timeZone: tz });

export function fileSize(bytes: number) {
  return bytes < 1024 * 1024 ? `${Math.max(1, Math.round(bytes / 1024))} KB` : `${(bytes / 1024 / 1024).toFixed(1)} MB`;
}
