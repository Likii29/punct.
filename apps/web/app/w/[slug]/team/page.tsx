"use client";

import { useRouter, useSearchParams } from "next/navigation";
import { UserPlus } from "lucide-react";
import { Page } from "@/components/app-shell";
import { Departments } from "@/components/team/departments";
import { InviteDialog } from "@/components/team/invite-dialog";
import { Invitations } from "@/components/team/invitations";
import { People } from "@/components/team/people";
import { Button } from "@/components/ui/button";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { useInvitations, useMembers } from "@/lib/queries";
import { useWorkspace } from "@/lib/workspace";

export default function TeamPage() {
  const router = useRouter();
  const params = useSearchParams();
  const { can, company } = useWorkspace();
  const canInvite = can("members.invite");
  const members = useMembers();
  const invitations = useInvitations(canInvite);
  const tabs = ["people", ...(canInvite ? ["invitations"] : []), "departments"];
  const tab = tabs.includes(params.get("tab") ?? "") ? params.get("tab")! : "people";
  const inviting = canInvite && params.get("invite") === "1";
  const go = (next: { tab?: string; invite?: boolean }) => {
    const q = new URLSearchParams({ tab: next.tab ?? tab, ...(next.invite ? { invite: "1" } : {}) });
    router.replace(`/w/${company.slug}/team?${q}`, { scroll: false });
  };
  return (
    <Page title="Team" actions={canInvite && <Button onClick={() => go({ invite: true })}><UserPlus /> Invite people</Button>}>
      <Tabs value={tab} onValueChange={(t) => go({ tab: t })}>
        <TabsList label="Team">
          <TabsTrigger value="people">People {members.data && <Count n={members.data.length} />}</TabsTrigger>
          {canInvite && (
            <TabsTrigger value="invitations">Invitations {!!invitations.data?.length && <Count n={invitations.data.length} />}</TabsTrigger>
          )}
          <TabsTrigger value="departments">Departments</TabsTrigger>
        </TabsList>
        <TabsContent value="people"><People /></TabsContent>
        {canInvite && <TabsContent value="invitations"><Invitations onInvite={() => go({ invite: true })} /></TabsContent>}
        <TabsContent value="departments"><Departments /></TabsContent>
      </Tabs>
      {canInvite && <InviteDialog open={inviting} onOpenChange={(o) => go({ invite: o })} />}
    </Page>
  );
}

const Count = ({ n }: { n: number }) => <span className="ml-1 text-muted-foreground tabular-nums">{n}</span>;
