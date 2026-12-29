"use client";

import { useState } from "react";
import { ConfirmDialog } from "@/components/confirm-dialog";
import { Button } from "@/components/ui/button";
import { Dialog, DialogClose, DialogContent } from "@/components/ui/dialog";
import { Empty, LoadError, LoadingRows, Tag } from "@/components/ui/misc";
import { api } from "@/lib/api";
import { useAction, useInvitations } from "@/lib/queries";
import { RANK, ROLE_LABEL, type Invitation, type InviteResult } from "@/lib/types";
import { when } from "@/lib/utils";
import { useWorkspace } from "@/lib/workspace";
import { InviteLinks } from "./invite-links";

export function Invitations({ onInvite }: { onInvite: () => void }) {
  const { me, viewer } = useWorkspace();
  const { data, error, refetch } = useInvitations(true);
  const [revoking, setRevoking] = useState<Invitation | null>(null);
  const renew = useAction((base, id: string) => api<InviteResult>("POST", `${base}/invitations/${id}/renew`));
  const revoke = useAction((base, id: string) => api("DELETE", `${base}/invitations/${id}`), {
    success: "Invitation revoked", onSuccess: () => setRevoking(null),
  });
  if (error) return <LoadError error={error} retry={() => refetch()} />;
  if (!data) return <LoadingRows rows={3} />;
  if (!data.length) {
    return <Empty title="No pending invitations" action={<Button variant="outline" onClick={onInvite}>Invite people</Button>} />;
  }
  return (
    <>
      <ul className="divide-y rounded-lg border bg-card">
        {data.map((i) => (
          <li key={i.id} className="flex flex-wrap items-center gap-x-4 gap-y-2 px-4 py-3">
            <div className="min-w-0 flex-1 basis-64">
              <p className="truncate font-medium">{i.email}</p>
              <p className="text-sm text-muted-foreground">
                {ROLE_LABEL[i.role]}{i.department_name && ` in ${i.department_name}`}, invited by {i.invited_by_name ?? "someone who has left"}
              </p>
            </div>
            {i.expired ? <Tag tone="warning">Expired</Tag> : <span className="text-sm text-muted-foreground">Expires {when(i.expires_at, me.timezone)}</span>}
            {RANK[i.role] < RANK[viewer.role] && (
              <div className="flex gap-1">
                <Button variant="outline" loading={renew.isPending && renew.variables === i.id} onClick={() => renew.mutate(i.id)}
                  aria-label={`Get a new link for ${i.email}`}>New link</Button>
                <Button variant="ghost" onClick={() => setRevoking(i)} aria-label={`Revoke invitation for ${i.email}`}>Revoke</Button>
              </div>
            )}
          </li>
        ))}
      </ul>
      <Dialog open={!!renew.data} onOpenChange={(o) => !o && renew.reset()}>
        {renew.data && (
          <DialogContent title="New invitation link" description="The previous link no longer works.">
            <InviteLinks results={[renew.data]} />
            <div className="mt-5 flex justify-end"><DialogClose asChild><Button>Done</Button></DialogClose></div>
          </DialogContent>
        )}
      </Dialog>
      <ConfirmDialog open={!!revoking} onOpenChange={(o) => !o && setRevoking(null)} title="Revoke this invitation?"
        action="Revoke" pending={revoke.isPending} onConfirm={() => revoking && revoke.mutate(revoking.id)}>
        The link for {revoking?.email} will stop working. You can invite them again later.
      </ConfirmDialog>
    </>
  );
}
