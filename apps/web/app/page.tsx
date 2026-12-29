"use client";

import { useRouter } from "next/navigation";
import { useEffect } from "react";
import { LoadError } from "@/components/ui/misc";
import { Wordmark } from "@/components/brand";
import { ApiError } from "@/lib/api";
import { useMe } from "@/lib/queries";

/** Sends people to their workspace, to set one up, or to sign in. */
export default function Home() {
  const router = useRouter();
  const me = useMe();
  const signedOut = me.error instanceof ApiError && me.error.status === 401;

  useEffect(() => {
    if (signedOut) return router.replace("/login");
    if (!me.data) return;
    let last: string | null = null;
    try {
      last = localStorage.getItem("punct:last-workspace");
    } catch {}
    const target = me.data.memberships.find((m) => m.slug === last) ?? me.data.memberships[0];
    router.replace(target ? `/w/${target.slug}` : "/onboarding");
  }, [me.data, signedOut, router]);

  return (
    <main className="grid min-h-dvh place-items-center p-6">
      {me.error && !signedOut ? <LoadError error={me.error} retry={() => me.refetch()} /> : <Wordmark className="text-2xl" />}
    </main>
  );
}
