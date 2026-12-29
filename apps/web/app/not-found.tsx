import Link from "next/link";
import { Button } from "@/components/ui/button";

export default function NotFound() {
  return (
    <main className="grid min-h-dvh place-items-center p-6">
      <div className="max-w-sm">
        <h1 className="text-3xl font-extrabold">This page doesn&apos;t exist</h1>
        <p className="mt-2 text-muted-foreground">The link may be old, or the page may have moved.</p>
        <Button asChild className="mt-5"><Link href="/">Go to your workspace</Link></Button>
      </div>
    </main>
  );
}
