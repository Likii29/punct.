"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { useQuery } from "@tanstack/react-query";
import { useEffect } from "react";
import { AppShell } from "@/components/app-shell";
import { Wordmark } from "@/components/brand";
import { Button } from "@/components/ui/button";
import { LoadError } from "@/components/ui/misc";
import { api } from "@/lib/api";
import { useMe } from "@/lib/queries";
import type { WorkspaceView } from "@/lib/types";
import { RealtimeProvider } from "@/lib/realtime";
import { WorkspaceProvider } from "@/lib/workspace";

export default function WorkspaceLayout({ children }: { children: React.ReactNode }) {
  const { slug } = useParams<{ slug: string }>();
  const me = useMe();
  const membership = me.data?.memberships.find((m) => m.slug === slug);
  const view = useQuery({
    queryKey: ["w", membership?.company_id, "view"],
    queryFn: () => api<WorkspaceView>("GET", `/companies/${membership!.company_id}`),
    enabled: !!membership,
  });

  useEffect(() => {
    if (!membership) return;
    try {
      localStorage.setItem("punct:last-workspace", slug);
    } catch {}
  }, [membership, slug]);

  const error = me.error ?? view.error;
  if (me.data && view.data) {
    return <WorkspaceProvider me={me.data} view={view.data}><RealtimeProvider><AppShell>{children}</AppShell></RealtimeProvider></WorkspaceProvider>;
  }
  return (
    <main className="grid min-h-dvh place-items-center p-6">
      {error ? (
        <LoadError error={error} retry={() => { void me.refetch(); void view.refetch(); }} />
      ) : me.data && !membership ? (
        <div className="max-w-sm">
          <h1 className="text-3xl font-extrabold">You don&apos;t have access to this workspace</h1>
          <p className="mt-2 text-muted-foreground">It may not exist, or your access may have ended.</p>
          <Button asChild className="mt-5"><Link href="/">Go to your workspace</Link></Button>
        </div>
      ) : (
        <Wordmark className="animate-pulse text-4xl" />
      )}
    </main>
  );
}
