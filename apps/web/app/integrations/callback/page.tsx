"use client";

import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useRef, useState } from "react";
import { SinglePage } from "@/components/single-page";
import { Button } from "@/components/ui/button";
import { api, message } from "@/lib/api";

/** Google and Zoom return here. The signed-in person finishes the connection they started. */
function Finish() {
  const params = useSearchParams();
  const router = useRouter();
  const denied = params.has("error") || !params.get("code") || !params.get("state");
  const [error, setError] = useState("");
  const started = useRef(false);
  useEffect(() => {
    if (denied || started.current) return;
    started.current = true;
    api<{ slug: string }>("POST", "/oauth/finish", { state: params.get("state"), code: params.get("code") })
      .then((r) => router.replace(`/w/${r.slug}/integrations`))
      .catch((e) => setError(message(e)));
  }, [denied, params, router]);
  if (!denied && !error) return <h1 role="status" className="text-4xl font-extrabold">Connecting…</h1>;
  return (
    <>
      <h1 className="text-4xl font-extrabold">Not connected</h1>
      <p className="mt-2 text-muted-foreground">{denied ? "The connection was cancelled. Nothing was shared." : error}</p>
      <Button asChild className="mt-6"><Link href="/">Back to your workspace</Link></Button>
    </>
  );
}

export default function CallbackPage() {
  return <SinglePage><Suspense><Finish /></Suspense></SinglePage>;
}
