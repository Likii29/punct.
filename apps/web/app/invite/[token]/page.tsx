"use client";

import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { signOut, SinglePage } from "@/components/single-page";
import { Button } from "@/components/ui/button";
import { Field, FormError, Input } from "@/components/ui/field";
import { LoadError, LoadingRows } from "@/components/ui/misc";
import { api, ApiError, message } from "@/lib/api";
import { useMe } from "@/lib/queries";
import { ROLE_LABEL, type InvitationPreview } from "@/lib/types";
import { browserTimezone } from "@/lib/utils";

export default function InvitePage() {
  const { token } = useParams<{ token: string }>();
  const me = useMe();
  const invite = useQuery({
    queryKey: ["invite", token],
    queryFn: () => api<InvitationPreview>("POST", "/invitations/preview", { token }),
  });
  const dead = invite.error instanceof ApiError && [404, 410, 422].includes(invite.error.status);
  return (
    <SinglePage email={me.data?.email}>
      {dead ? (
        <>
          <h1 className="text-4xl font-extrabold">This invitation can&apos;t be used</h1>
          <p className="mt-2 text-muted-foreground">
            {invite.error!.message} Ask the person who invited you for a new link.
          </p>
          <Button asChild variant="outline" className="mt-6"><Link href="/">Go to Punct.</Link></Button>
        </>
      ) : invite.error ? (
        <LoadError error={invite.error} retry={() => invite.refetch()} />
      ) : !invite.data || me.isPending ? (
        <LoadingRows rows={2} />
      ) : (
        <Invitation token={token} invite={invite.data} email={me.data?.email} timezone={me.data?.timezone} />
      )}
    </SinglePage>
  );
}

function Invitation({ token, invite, email, timezone }: { token: string; invite: InvitationPreview; email?: string; timezone?: string }) {
  const router = useRouter();
  const queries = useQueryClient();
  const [title, setTitle] = useState("");
  const accept = useMutation({
    mutationFn: async () => {
      const joined = await api<{ slug: string }>("POST", "/invitations/accept", { token, job_title: title || null });
      if (timezone === "UTC") await api("PATCH", "/me", { timezone: browserTimezone() }).catch(() => {});
      return joined;
    },
    onSuccess: async ({ slug }) => {
      await queries.invalidateQueries({ queryKey: ["me"] });
      router.push(`/w/${slug}`);
    },
  });
  const path = `/invite/${token}`;
  const query = `?next=${encodeURIComponent(path)}&email=${encodeURIComponent(invite.email)}`;
  return (
    <>
      <h1 className="text-4xl font-extrabold">Join {invite.company_name}</h1>
      <p className="mt-2 text-muted-foreground">
        {invite.invited_by_name ?? "Someone"} invited {invite.email} to join as {ROLE_LABEL[invite.role].toLowerCase()}.
      </p>
      {!email ? (
        <div className="mt-8 flex flex-wrap gap-3">
          <Button asChild size="lg"><Link href={`/signup${query}`}>Create an account</Link></Button>
          <Button asChild size="lg" variant="outline"><Link href={`/login${query}`}>I already have one</Link></Button>
        </div>
      ) : email.toLowerCase() !== invite.email.toLowerCase() ? (
        <div className="mt-8 space-y-4">
          <FormError>You&apos;re signed in as {email}. This invitation is for {invite.email}.</FormError>
          <Button size="lg" onClick={() => signOut(`/login${query}`)}>Switch account</Button>
        </div>
      ) : (
        <form className="mt-8 max-w-sm space-y-5" onSubmit={(e) => { e.preventDefault(); accept.mutate(); }}>
          <Field label="Your job title" optional>
            {(p) => <Input {...p} maxLength={80} value={title} onChange={(e) => setTitle(e.target.value)} />}
          </Field>
          <FormError>{accept.error && message(accept.error)}</FormError>
          <Button type="submit" size="lg" loading={accept.isPending || accept.isSuccess}>Join workspace</Button>
        </form>
      )}
    </>
  );
}
