"use client";

import { Button } from "@/components/ui/button";
import { LoadError, LoadingRows } from "@/components/ui/misc";
import { useAuditLog } from "@/lib/queries";
import { when } from "@/lib/utils";
import { useWorkspace } from "@/lib/workspace";

export function AuditLog() {
  const { me } = useWorkspace();
  const log = useAuditLog();
  if (log.error && !log.data) return <LoadError error={log.error} retry={() => log.refetch()} />;
  if (!log.data) return <LoadingRows />;
  return (
    <div className="max-w-4xl">
      <p className="text-muted-foreground">Administrative changes in this workspace, newest first. Entries can&apos;t be edited or deleted.</p>
      <ul className="mt-5 divide-y border-y">
        {log.data.pages.flatMap((p) => p.entries).map((e) => (
          <li key={e.id} className="flex flex-wrap justify-between gap-x-6 py-3">
            <p>
              {e.summary}
              <span className="block text-sm text-muted-foreground">{e.actor_name ?? (e.actor_type === "user" ? "A former member" : "Punct.")}</span>
            </p>
            <time dateTime={e.created_at} className="text-sm text-muted-foreground tabular-nums">{when(e.created_at, me.timezone)}</time>
          </li>
        ))}
      </ul>
      {log.hasNextPage && (
        <Button variant="outline" className="mt-5" loading={log.isFetchingNextPage} onClick={() => log.fetchNextPage()}>Show older entries</Button>
      )}
    </div>
  );
}
