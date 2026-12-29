"use client";

import { useParams } from "next/navigation";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { SinglePage } from "@/components/single-page";
import { Button } from "@/components/ui/button";
import { FormError } from "@/components/ui/field";
import { LoadingRows } from "@/components/ui/misc";
import { api, message } from "@/lib/api";
import type { Rsvp } from "@/lib/types";
import { browserTimezone, when } from "@/lib/utils";

export default function RsvpPage() {
  const { token } = useParams<{ token: string }>();
  const queries = useQueryClient();
  const tz = browserTimezone();
  const { data: r, error } = useQuery({ queryKey: ["rsvp", token], queryFn: () => api<Rsvp>("POST", "/rsvp/preview", { token }) });
  const answer = useMutation({ mutationFn: (response: string) => api<Rsvp>("POST", "/rsvp/answer", { token, response }), onSuccess: (d) => queries.setQueryData(["rsvp", token], d) });
  if (error) return <SinglePage><h1 className="text-4xl font-extrabold">This invitation can&apos;t be opened</h1><p className="mt-2 text-muted-foreground">{message(error)} If the time changed, look for a newer invitation.</p></SinglePage>;
  if (!r) return <SinglePage><LoadingRows rows={2} /></SinglePage>;
  const closed = r.status === "cancelled";
  return (
    <SinglePage>
      <p className="text-muted-foreground">{r.organizer_name ?? "Someone"} from {r.company_name} would like to meet you</p>
      <h1 className="mt-1 text-5xl font-extrabold">{r.title}</h1>
      <p className="mt-5 text-xl font-semibold">{when(r.starts_at, tz)}</p>
      <p className="text-muted-foreground">Shown in your time zone, {tz.replaceAll("_", " ")}</p>
      {r.location && <p className="mt-4">{r.location}</p>}
      {r.description && <p className="mt-4 whitespace-pre-wrap">{r.description}</p>}
      {closed ? <p className="mt-8 font-semibold">This appointment was cancelled.</p> : (
        <div className="mt-8 space-y-4">
          {r.response !== "pending" && <p role="status" className="rounded-lg bg-success-soft p-4 font-semibold text-success">{r.response === "accepted" ? "You've accepted." : "You've declined."} {r.organizer_name ?? "The organizer"} has been told.</p>}
          <FormError>{answer.error && message(answer.error)}</FormError>
          <div className="flex gap-2">
            {r.response !== "accepted" && <Button size="lg" loading={answer.isPending && answer.variables === "accepted"} onClick={() => answer.mutate("accepted")}>Accept</Button>}
            {r.response !== "declined" && <Button size="lg" variant="outline" loading={answer.isPending && answer.variables === "declined"} onClick={() => answer.mutate("declined")}>{r.response === "accepted" ? "I can't make it after all" : "Decline"}</Button>}
          </div>
        </div>
      )}
    </SinglePage>
  );
}
