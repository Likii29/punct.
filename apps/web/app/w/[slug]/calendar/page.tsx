"use client";

import Link from "next/link";
import { useState } from "react";
import { ChevronLeft, ChevronRight, Plus } from "lucide-react";
import { Page } from "@/components/app-shell";
import { AppointmentDetails, AppointmentDialog } from "@/components/appointments";
import { Button } from "@/components/ui/button";
import { Dialog } from "@/components/ui/dialog";
import { FormError } from "@/components/ui/field";
import { LoadError, Skeleton } from "@/components/ui/misc";
import { useScoped } from "@/lib/queries";
import type { Calendar, CalendarEvent } from "@/lib/types";
import { cn, dayOf, fromLocal, timeOf } from "@/lib/utils";
import { useWorkspace } from "@/lib/workspace";

const addDays = (day: string, n: number) => new Date(Date.parse(`${day}T12:00:00Z`) + n * 86_400_000).toISOString().slice(0, 10);
const monday = (day: string) => addDays(day, -((new Date(`${day}T12:00:00Z`).getUTCDay() + 6) % 7));

export default function CalendarPage() {
  const { me, company } = useWorkspace();
  const tz = me.timezone;
  const today = dayOf(new Date(), tz);
  const [start, setStart] = useState(monday(today));
  const [creating, setCreating] = useState(false);
  const [opened, setOpened] = useState<string | null>(null);
  const days = Array.from({ length: 7 }, (_, i) => addDays(start, i));
  const range = `start=${encodeURIComponent(fromLocal(`${start}T00:00`, tz).toISOString())}&end=${encodeURIComponent(fromLocal(`${addDays(start, 7)}T00:00`, tz).toISOString())}`;
  const { data, error, refetch } = useScoped<Calendar>(["calendar", start], `/calendar?${range}`);
  const label = (d: string, o: Intl.DateTimeFormatOptions) => new Date(`${d}T12:00:00Z`).toLocaleDateString("en-GB", { timeZone: "UTC", ...o });
  return (
    <Page title="Calendar" actions={<Button onClick={() => setCreating(true)}><Plus /> New appointment</Button>}>
      <div className="mb-5 flex items-center gap-2">
        <Button variant="outline" size="icon" aria-label="Previous week" onClick={() => setStart(addDays(start, -7))}><ChevronLeft /></Button>
        <Button variant="outline" size="icon" aria-label="Next week" onClick={() => setStart(addDays(start, 7))}><ChevronRight /></Button>
        <Button variant="ghost" onClick={() => setStart(monday(today))}>This week</Button>
        <h2 className="ml-2 text-xl font-bold">{label(start, { day: "numeric", month: "long" })} to {label(days[6], { day: "numeric", month: "long", year: "numeric" })}</h2>
      </div>
      <FormError>{data?.google_error && `Google Calendar: ${data.google_error}`}</FormError>
      {error ? <LoadError error={error} retry={() => refetch()} /> : (
        <ol className="grid gap-2 @3xl:grid-cols-7">
          {days.map((d) => {
            const events = data?.events.filter((e) => dayOf(e.starts_at, tz) === d) ?? [];
            return (
              <li key={d} className={cn("rounded-lg p-2.5 @3xl:min-h-96", d === today ? "bg-sun-soft" : "bg-muted", !events.length && "max-@3xl:hidden")}>
                <h3 className="mb-2 flex items-baseline justify-between px-1"><span className="font-sans text-sm font-semibold tracking-normal">{label(d, { weekday: "short" })}</span><span className="text-2xl font-extrabold">{label(d, { day: "numeric" })}</span></h3>
                {!data ? <Skeleton className="h-16 bg-background" /> : <ul className="space-y-1.5">{events.map((e) => <li key={`${e.kind}${e.id ?? e.title}${e.starts_at}`}><Event e={e} tz={tz} base={`/w/${company.slug}`} open={setOpened} /></li>)}</ul>}
              </li>
            );
          })}
        </ol>
      )}
      {data && !data.events.length && <p className="mt-6 text-muted-foreground @3xl:hidden">Nothing this week.</p>}
      <AppointmentDialog open={creating} onOpenChange={setCreating} />
      <Dialog open={!!opened} onOpenChange={(o) => !o && setOpened(null)}>{opened && <AppointmentDetails id={opened} />}</Dialog>
    </Page>
  );
}

function Event({ e, tz, base, open }: { e: CalendarEvent; tz: string; base: string; open: (id: string) => void }) {
  const waiting = e.my_response === "pending" || e.status === "awaiting_confirmation";
  const style = cn("block w-full rounded-md px-2.5 py-2 text-left text-sm", {
    meeting: "bg-primary text-primary-foreground", appointment: waiting ? "border-2 border-dashed border-primary bg-background" : "bg-success-soft text-success",
    commitment: "bg-background", google: "border bg-background",
  }[e.kind], (e.my_response === "declined" || e.status === "declined") && "line-through opacity-60");
  const body = <><span className="block tabular-nums">{e.kind === "commitment" ? `Due ${timeOf(e.starts_at, tz)}` : timeOf(e.starts_at, tz)}</span><span className="line-clamp-3 font-semibold">{e.title}</span></>;
  if (e.kind === "appointment") return <button type="button" className={style} onClick={() => open(e.id!)}>{body}</button>;
  if (e.kind === "google") return e.url ? <a className={style} href={e.url} target="_blank" rel="noopener noreferrer">{body}</a> : <div className={style}>{body}</div>;
  return <Link className={style} href={`${base}/${e.kind === "meeting" ? "meetings" : "ledger"}/${e.id}`}>{body}</Link>;
}
