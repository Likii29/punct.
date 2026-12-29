"use client";

import { useState } from "react";
import { Button } from "@/components/ui/button";
import { FormError } from "@/components/ui/field";
import { env } from "@/lib/env";
import { authMessage, supabase } from "@/lib/supabase";

export const callbackUrl = (next: string) => `${location.origin}/auth/callback?next=${encodeURIComponent(next)}`;

export function GoogleButton({ next }: { next: string }) {
  const [error, setError] = useState("");
  if (!env.googleAuth) return null;
  return (
    <div className="mt-6 space-y-4">
      <Button variant="outline" size="lg" className="w-full" onClick={async () => {
        const { error } = await supabase().auth.signInWithOAuth({ provider: "google", options: { redirectTo: callbackUrl(next) } });
        if (error) setError(authMessage(error));
      }}>
        Continue with Google
      </Button>
      <FormError>{error}</FormError>
      <p className="text-sm text-muted-foreground">Or use your email:</p>
    </div>
  );
}

export function AuthHeading({ title, children }: { title: string; children?: React.ReactNode }) {
  return (
    <header>
      <h1 className="text-3xl font-extrabold">{title}</h1>
      {children && <p className="mt-1.5 text-muted-foreground">{children}</p>}
    </header>
  );
}

export function CheckEmail({ email, children }: { email: string; children: React.ReactNode }) {
  return (
    <div role="status">
      <h1 className="text-3xl font-extrabold">Check your email</h1>
      <p className="mt-2 text-muted-foreground">
        {children} <span className="font-medium text-foreground">{email}</span>. Open it in this browser to continue.
      </p>
    </div>
  );
}
