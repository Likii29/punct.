"use client";

import Link from "next/link";
import { useState } from "react";
import { CalendarPlus, Video } from "lucide-react";
import { Page } from "@/components/app-shell";
import { MeetingDialog } from "@/components/meetings/meeting-dialog";
import { Button } from "@/components/ui/button";
import { Empty, LoadError, LoadingRows, Tag } from "@/components/ui/misc";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { useMeetings } from "@/lib/queries";
import { plural, when } from "@/lib/utils";
import { useWorkspace } from "@/lib/workspace";

export default function MeetingsPage() {
  const [creating, setCreating] = useState<"now" | "later" | null>(null);
  return (
    <Page title="Meetings" actions={<><Button variant="outline" onClick={() => setCreating("later")}><CalendarPlus /> Schedule</Button><Button onClick={() => setCreating("now")}><Video /> Start now</Button></>}>
      <Tabs defaultValue="upcoming">
        <TabsList label="Meetings"><TabsTrigger value="upcoming">Upcoming</TabsTrigger><TabsTrigger value="past">Past</TabsTrigger></TabsList>
        <TabsContent value="upcoming"><List type="upcoming" onCreate={() => setCreating("later")} /></TabsContent>
        <TabsContent value="past"><List type="past" onCreate={() => setCreating("later")} /></TabsContent>
      </Tabs>
      <MeetingDialog open={!!creating} now={creating === "now"} onOpenChange={(o) => !o && setCreating(null)} />
    </Page>
  );
}

function List({ type, onCreate }: { type: "upcoming" | "past"; onCreate: () => void }) {
  const { company, me } = useWorkspace();
  const { data, error, refetch } = useMeetings(type);
  if (error) return <LoadError error={error} retry={() => refetch()} />;
  if (!data) return <LoadingRows />;
  if (!data.length) return <Empty title={type === "upcoming" ? "Nothing scheduled" : "No past meetings"} action={type === "upcoming" && <Button onClick={onCreate}>Schedule a meeting</Button>} />;
  return (
    <ul className="grid gap-3 @3xl:grid-cols-2">
      {data.map((m) => (
        <li key={m.id}>
          <Link href={`/w/${company.slug}/meetings/${m.id}`} className={`block h-full rounded-xl p-5 ${m.status === "live" ? "bg-success-soft" : "bg-muted hover:bg-primary-soft"}`}>
            <p className="flex items-center gap-2 text-sm font-semibold">
              {m.status === "live" ? <span className="text-success">Happening now</span> : when(m.starts_at, me.timezone)}
              {m.my_response === "pending" && type === "upcoming" && <Tag tone="primary">Not answered</Tag>}{m.source === "zoom" && <Tag>Zoom</Tag>}
            </p>
            <p className="mt-1.5 font-display text-2xl font-bold">{m.title}</p>
            <p className="mt-1 text-sm text-muted-foreground">Hosted by {m.host_name ?? "someone who has left"}, {plural(m.participant_count, "person", "people")}</p>
          </Link>
        </li>
      ))}
    </ul>
  );
}
