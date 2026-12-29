"use client";

import { Button } from "@/components/ui/button";

export default function ErrorPage({ reset }: { error: Error; reset: () => void }) {
  return (
    <main className="grid min-h-dvh place-items-center p-6">
      <div className="max-w-sm">
        <h1 className="text-3xl font-extrabold">This page stopped working</h1>
        <p className="mt-2 text-muted-foreground">Nothing you saved was lost. Reload the page to continue.</p>
        <Button className="mt-5" onClick={reset}>Reload</Button>
      </div>
    </main>
  );
}
