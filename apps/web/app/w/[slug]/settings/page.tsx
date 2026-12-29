"use client";

import { useRouter, useSearchParams } from "next/navigation";
import { Page } from "@/components/app-shell";
import { AuditLog } from "@/components/settings/audit-log";
import { CompanyProfile } from "@/components/settings/company-profile";
import { PoliciesForm } from "@/components/settings/policies";
import { PreferencesForm } from "@/components/settings/preferences";
import { RolePermissions } from "@/components/settings/roles";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { useWorkspace } from "@/lib/workspace";

export default function SettingsPage() {
  const { can, company } = useWorkspace();
  const router = useRouter();
  const params = useSearchParams();
  const tabs = [
    { key: "company", label: "Company", body: <CompanyProfile /> },
    { key: "policies", label: "Policies", body: <PoliciesForm /> },
    { key: "you", label: "Your preferences", body: <PreferencesForm /> },
    { key: "roles", label: "Roles", body: <RolePermissions /> },
    ...(can("audit.view") ? [{ key: "audit", label: "Audit log", body: <AuditLog /> }] : []),
  ];
  const active = tabs.find((t) => t.key === params.get("tab"))?.key ?? "company";
  return (
    <Page title="Company settings">
      <Tabs value={active} onValueChange={(t) => router.replace(`/w/${company.slug}/settings?tab=${t}`, { scroll: false })}>
        <TabsList label="Company settings">
          {tabs.map((t) => <TabsTrigger key={t.key} value={t.key}>{t.label}</TabsTrigger>)}
        </TabsList>
        {tabs.map((t) => <TabsContent key={t.key} value={t.key}>{t.body}</TabsContent>)}
      </Tabs>
    </Page>
  );
}
