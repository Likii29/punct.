"use client";

import Link from "next/link";
import { Button } from "@/components/ui/button";
import { Wordmark } from "@/components/brand";
import { supabase } from "@/lib/supabase";
import { hardNavigate } from "@/lib/utils";

export async function signOut(next = "/login") {
  await supabase().auth.signOut({ scope: "local" });
  await hardNavigate(next);
}

/** Centered column for steps that happen outside a workspace. */
export function SinglePage({ email, children }: { email?: string; children: React.ReactNode }) {
  return (
    <div className="mx-auto flex min-h-dvh max-w-xl flex-col px-6 py-8">
      <header className="flex items-center justify-between gap-4">
        <Link href="/" aria-label="Punct. home"><Wordmark className="text-xl" /></Link>
        {email && (
          <div className="flex min-w-0 items-center gap-3 text-sm text-muted-foreground">
            <span className="truncate">{email}</span>
            <Button variant="link" size="inline" onClick={() => signOut()}>Sign out</Button>
          </div>
        )}
      </header>
      <main className="py-14">{children}</main>
    </div>
  );
}
