"use client";

import Link from "next/link";
import { Check, Circle } from "lucide-react";
import { Page } from "@/components/app-shell";
import { Mark, StatusMark } from "@/components/brand";
import { ProposalCard } from "@/components/proposal-card";
import { Button } from "@/components/ui/button";
import { Empty, LoadError, Skeleton, Tag } from "@/components/ui/misc";
import { api } from "@/lib/api";
import { useAction, useDashboard, useProposals } from "@/lib/queries";
import type { CommitmentItem, Dashboard } from "@/lib/types";
import { cn, overdueBy, plural, when } from "@/lib/utils";
import { useWorkspace } from "@/lib/workspace";

export default function DashboardPage() {
  const { data, error, refetch } = useDashboard();
  const proposals = useProposals();
  return (
    <Page>
      {error && !data ? <LoadError error={error} retry={() => refetch()} /> : !data ? <Loading /> : (
        <>
          <Briefing data={data} />
          <Tally counts={data.counts} />
          <div className="mt-11 grid grid-cols-[minmax(0,1fr)] gap-x-12 gap-y-12 @5xl:grid-cols-[minmax(0,1.8fr)_minmax(0,1fr)]">
            <div className="space-y-11">
              {data.setup && <Setup steps={data.setup} />}
              {!!proposals.data?.length && (
                <section>
                  <SectionTitle title="Suggestions for you" path={proposals.data.length > 2 ? "/inbox" : undefined} link="See all" />
                  <div className="mt-3 space-y-3">{proposals.data.slice(0, 2).map((p) => <ProposalCard key={p.id} proposal={p} />)}</div>
                </section>
              )}
              <Commitments data={data} />
            </div>
            <div className="space-y-9">
              <Meetings data={data} />
              {data.appointments.length > 0 && <Appointments data={data} />}
              {data.questions.length > 0 && <Questions data={data} />}
              <Conversations data={data} />
              {data.team && <Team rows={data.team} />}
            </div>
          </div>
        </>
      )}
    </Page>
  );
}

function SectionTitle({ title, path, link }: { title: string; path?: string; link?: string }) {
  const { company } = useWorkspace();
  return (
    <div className="flex items-baseline justify-between gap-4">
      <h2 className="text-2xl font-bold">{title}</h2>
      {path && <Link href={`/w/${company.slug}${path}`} className="text-sm font-semibold text-primary hover:underline">{link}</Link>}
    </div>
  );
}

function greeting(tz: string) {
  const hour = Number(new Date().toLocaleString("en-US", { timeZone: tz, hour: "numeric", hourCycle: "h23" }));
  return hour < 5 ? "Hello" : hour < 12 ? "Good morning" : hour < 17 ? "Good afternoon" : "Good evening";
}

/** The day in a few sentences: what to do first, by name. The tally below has the totals. */
function brief({ counts, overdue, upcoming, needs_confirmation, meetings, appointments, timezone }: Dashboard) {
  const out: string[] = [];
  const timeToday = (iso: string) => {
    const text = when(iso, timezone);
    return text.startsWith("Today, ") ? text.slice(7) : null;
  };
  const [late] = overdue;
  if (late) {
    const more = counts.overdue - 1;
    out.push(`“${late.title}” is ${late.due_at ? overdueBy(late.due_at) : "overdue"}${more ? `, and ${more} more ${more === 1 ? "is" : "are"} overdue` : ""}.`);
  }
  const due = upcoming.find((c) => c.due_at && timeToday(c.due_at));
  if (due) out.push(`“${due.title}” is due at ${timeToday(due.due_at!)}.`);
  if (!late && !due && needs_confirmation[0]) out.push(`Confirm or correct “${needs_confirmation[0].title}”.`);
  const live = meetings.find((m) => m.status === "live");
  const next = meetings.find((m) => m.status !== "live" && timeToday(m.starts_at));
  if (live) out.push(`${live.title} is happening now.`);
  else if (next) out.push(`Your next meeting is ${next.title} at ${timeToday(next.starts_at)}.`);
  if (appointments[0]) out.push(`${appointments[0].organizer_name ?? "Someone"} is waiting for your answer about ${appointments[0].title}.`);
  return out.length ? out.join(" ") : "Nothing is waiting on you.";
}

function Briefing({ data }: { data: Dashboard }) {
  const { me } = useWorkspace();
  const first = me.full_name.split(" ")[0];
  const b = data.briefing?.written_by === "ai" ? data.briefing : null;
  return (
    <section aria-label="Daily briefing" className="rounded-xl bg-sun px-6 py-7 text-[#1a1939] sm:px-9 sm:py-9">
      <div className="flex flex-wrap items-baseline justify-between gap-x-6">
        <h1 className="text-4xl font-extrabold sm:text-5xl">{greeting(data.timezone)}{first && `, ${first}`}</h1>
        <p className="font-medium">{new Date().toLocaleDateString("en-GB", { timeZone: data.timezone, weekday: "long", day: "numeric", month: "long" })}</p>
      </div>
      <p className="mt-4 max-w-3xl text-lg leading-relaxed font-medium text-pretty sm:text-xl sm:leading-relaxed">{b ? b.body : brief(data)}</p>
      {b && <p className="mt-3 text-sm">Written by AI this morning from your records.</p>}
    </section>
  );
}

function Tally({ counts }: { counts: Dashboard["counts"] }) {
  const { company } = useWorkspace();
  const tally = [
    ["overdue", counts.overdue, "Overdue", "overdue"],
    ["pending_confirmation", counts.needs_confirmation, "To confirm", "pending_confirmation"],
    ["in_progress", counts.open, "Open", ""],
    ["completed", counts.completed_this_week, "Done in 7 days", "completed"],
  ] as const;
  return (
    <ul className="mt-3 grid grid-cols-2 gap-3 @3xl:grid-cols-4">
      {tally.map(([status, n, label, filter]) => (
        <li key={status}>
          <Link href={`/w/${company.slug}/ledger${filter && `?status=${filter}`}`} className="flex items-center gap-4 rounded-xl bg-muted px-5 py-4 hover:bg-primary-soft">
            <Mark status={status} className="text-3xl" />
            <span><span className="block font-display text-3xl leading-none font-extrabold tabular-nums">{n}</span><span className="text-sm text-muted-foreground">{label}</span></span>
          </Link>
        </li>
      ))}
    </ul>
  );
}

const STEPS: Record<string, [title: string, detail: string, path: string]> = {
  profile: ["Finish the company profile", "Add what you do and how big the team is.", "/settings"],
  departments: ["Create departments", "Managers see the commitments of their own department.", "/team?tab=departments"],
  people: ["Invite your team", "Send a link by email, or copy it and share it yourself.", "/team?invite=1"],
};

function Setup({ steps }: { steps: NonNullable<Dashboard["setup"]> }) {
  const { company } = useWorkspace();
  return (
    <section>
      <h2 className="text-xl font-bold">Get the workspace ready</h2>
      <ul className="mt-3 divide-y rounded-lg border">
        {steps.map(({ key, done }) => {
          const [title, detail, path] = STEPS[key];
          return (
            <li key={key} className="flex items-center gap-3.5 px-4 py-3.5">
              {done ? <Check className="size-5 text-success" aria-label="Done" /> : <Circle className="size-5 text-input" aria-label="To do" />}
              {done ? (
                <span className="text-muted-foreground">{title}</span>
              ) : (
                <span>
                  <Link href={`/w/${company.slug}${path}`} className="font-medium text-primary hover:underline">{title}</Link>
                  <span className="block text-sm text-muted-foreground">{detail}</span>
                </span>
              )}
            </li>
          );
        })}
      </ul>
    </section>
  );
}

function Commitments({ data }: { data: Dashboard }) {
  const { company } = useWorkspace();
  const groups: [string, CommitmentItem[], boolean][] = [
    ["Overdue", data.overdue, false],
    ["Confirm or correct", data.needs_confirmation, false],
    ["Coming up", data.upcoming, false],
    ["Waiting on others", data.waiting_on, true],
  ];
  const shown = groups.filter(([, items]) => items.length);
  if (!shown.length) {
    return (
      <section>
        <SectionTitle title="Commitments" />
        <Empty title="No commitments yet" action={<Button asChild><Link href={`/w/${company.slug}/ledger?new=1`}>Add a commitment</Link></Button>}>
          Record something you or a teammate promised. Punct. also finds them in messages and meetings when AI is connected.
        </Empty>
      </section>
    );
  }
  return shown.map(([title, items, others]) => (
    <section key={title}>
      <SectionTitle title={title} />
      <ul className="mt-2">
        {items.map((c) => <Commitment key={c.id} item={c} tz={data.timezone} others={others} />)}
      </ul>
    </section>
  ));
}

function Commitment({ item: c, tz, others }: { item: CommitmentItem; tz: string; others: boolean }) {
  const { company } = useWorkspace();
  const who = others ? (c.responsible_name ?? "No one yet") : c.counterpart_name && `For ${c.counterpart_name}`;
  const late = c.status === "overdue" && c.due_at;
  return (
    <li>
      <Link href={`/w/${company.slug}/ledger/${c.id}`} className="-mx-3 flex items-center gap-3.5 rounded-lg px-3 py-2.5 hover:bg-muted">
        <StatusMark status={c.status} />
        <span className="min-w-0 flex-1">
          <span className="block font-semibold text-pretty">
            {c.title}
            {(c.priority === "high" || c.priority === "urgent") && (
              <span className="ml-2"><Tag tone={c.priority === "urgent" ? "danger" : "warning"}>{c.priority === "urgent" ? "Urgent" : "High priority"}</Tag></span>
            )}
          </span>
          {who && <span className="block text-sm text-muted-foreground">{who}</span>}
        </span>
        <span className={cn("shrink-0 text-right text-sm tabular-nums", late ? "font-semibold text-destructive" : "text-muted-foreground")}>
          {late ? overdueBy(c.due_at!) : c.due_at ? when(c.due_at, tz) : "No deadline"}
        </span>
      </Link>
    </li>
  );
}

function Side({ title, empty, children }: { title: string; empty?: string | false; children?: React.ReactNode }) {
  return (
    <section>
      <h2 className="text-lg font-bold">{title}</h2>
      {empty ? <p className="mt-1 text-sm text-muted-foreground">{empty}</p> : <ul className="mt-1.5">{children}</ul>}
    </section>
  );
}

const SideLink = ({ path, children }: { path: string; children: React.ReactNode }) => {
  const { company } = useWorkspace();
  return <li><Link href={`/w/${company.slug}${path}`} className="-mx-3 block rounded-md px-3 py-2 hover:bg-muted">{children}</Link></li>;
};

function Meetings({ data }: { data: Dashboard }) {
  return (
    <Side title="Next meetings" empty={!data.meetings.length && "No meetings in the next 7 days."}>
      {data.meetings.map((m) => (
        <SideLink key={m.id} path={`/meetings/${m.id}`}>
          <p className="font-semibold">{m.title}</p>
          <p className="text-sm text-muted-foreground">
            {m.status === "live" ? <span className="font-semibold text-success">Happening now</span> : when(m.starts_at, data.timezone)}
            {m.participants > 0 && ` with ${plural(m.participants, "person", "people")}`}
          </p>
        </SideLink>
      ))}
    </Side>
  );
}

function Appointments({ data }: { data: Dashboard }) {
  const respond = useAction((base, v: { id: string; response: "accepted" | "declined" }) => api("POST", `${base}/appointments/${v.id}/respond`, { response: v.response }), {
    success: (_, v) => (v.response === "accepted" ? "Accepted" : "Declined"),
  });
  return (
    <Side title="Waiting for your answer">
      {data.appointments.map((a) => (
        <li key={a.id} className="py-2">
          <p className="font-semibold">{a.title}</p>
          <p className="text-sm text-muted-foreground">{when(a.starts_at, data.timezone)}{a.organizer_name && `, proposed by ${a.organizer_name}`}</p>
          <div className="mt-2 flex gap-2">
            <Button size="sm" loading={respond.isPending} onClick={() => respond.mutate({ id: a.id, response: "accepted" })}>Accept</Button>
            <Button size="sm" variant="outline" disabled={respond.isPending} onClick={() => respond.mutate({ id: a.id, response: "declined" })}>Decline</Button>
          </div>
        </li>
      ))}
    </Side>
  );
}

function Questions({ data }: { data: Dashboard }) {
  return (
    <Side title="Unanswered questions">
      {data.questions.map((q) => (
        <SideLink key={q.id} path={`/messages/${q.conversation_id}?m=${q.message_id}`}>
          <p className="font-semibold">{q.summary}</p>
          <p className="text-sm text-muted-foreground">{q.mine_to_answer ? `${q.other_name ?? "Someone"} is waiting for you` : `Waiting for ${q.other_name ?? "someone"}`}</p>
        </SideLink>
      ))}
    </Side>
  );
}

function Conversations({ data }: { data: Dashboard }) {
  return (
    <Side title="Recent conversations" empty={!data.conversations.length && "No conversations yet."}>
      {data.conversations.map((c) => (
        <SideLink key={c.id} path={`/messages/${c.id}`}>
          <div className="flex items-center justify-between gap-3">
            <p className="truncate font-semibold">{c.title}</p>
            {c.unread > 0 && <span className="rounded-full bg-primary px-1.5 text-xs font-bold text-primary-foreground tabular-nums" aria-label={`${c.unread} unread`}>{c.unread}</span>}
          </div>
          <p className="truncate text-sm text-muted-foreground">{c.sender_name && `${c.sender_name}: `}{c.preview}</p>
        </SideLink>
      ))}
    </Side>
  );
}

function Team({ rows }: { rows: NonNullable<Dashboard["team"]> }) {
  const max = Math.max(1, ...rows.map((r) => r.open));
  return (
    <Side title="Team workload" empty={!rows.length && "No open commitments across the team."}>
      {rows.map((r) => (
        <li key={r.member_id} className="py-2.5 text-sm">
          <div className="flex justify-between gap-3">
            <span className="truncate font-medium">{r.name}</span>
            <span className="shrink-0 text-muted-foreground">
              {r.open} open{r.overdue > 0 && <span className="text-destructive">, {r.overdue} overdue</span>}
            </span>
          </div>
          <div aria-hidden className="mt-1.5 flex h-1.5 overflow-hidden rounded-full bg-muted">
            <span className="bg-destructive" style={{ width: `${(r.overdue / max) * 100}%` }} />
            <span className="bg-foreground/60" style={{ width: `${((r.open - r.overdue) / max) * 100}%` }} />
          </div>
        </li>
      ))}
    </Side>
  );
}

function Loading() {
  return (
    <div role="status" aria-label="Loading your dashboard" className="space-y-4">
      <Skeleton className="h-52 rounded-xl" />
      <Skeleton className="h-20 rounded-xl" />
      <Skeleton className="mt-10 h-64" />
    </div>
  );
}
