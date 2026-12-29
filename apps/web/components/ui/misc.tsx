import { cn, initials } from "@/lib/utils";
import { message } from "@/lib/api";
import { Button } from "./button";

export const Skeleton = ({ className }: { className?: string }) => (
  <div aria-hidden className={cn("animate-pulse rounded-md bg-muted", className)} />
);

export function LoadingRows({ rows = 4 }: { rows?: number }) {
  return (
    <div role="status" aria-label="Loading" className="space-y-3">
      {Array.from({ length: rows }, (_, i) => <Skeleton key={i} className="h-12" />)}
    </div>
  );
}

export function LoadError({ error, retry }: { error: unknown; retry: () => void }) {
  return (
    <div role="alert" className="flex flex-wrap items-center gap-4 border-l-2 border-destructive py-1 pl-4">
      <p className="text-sm">{message(error)}</p>
      <Button variant="outline" onClick={retry}>Try again</Button>
    </div>
  );
}

const HUES = ["#4a4ce8", "#0f7a5a", "#96570a", "#a23a86", "#1c6f99", "#b8431f"];

export function Avatar({ name, className }: { name: string; className?: string }) {
  const hue = HUES[[...name].reduce((n, c) => n + c.charCodeAt(0), 0) % HUES.length];
  return (
    <span aria-hidden style={{ background: hue }}
      className={cn("inline-grid size-8 shrink-0 place-items-center rounded-[38%] text-xs font-semibold text-white", className)}>
      {initials(name)}
    </span>
  );
}

export function Tag({ tone, children }: { tone?: "primary" | "warning" | "danger" | "success"; children: React.ReactNode }) {
  return (
    <span className={cn("inline-flex rounded-full bg-muted px-2.5 py-0.5 text-xs font-semibold whitespace-nowrap",
      tone === "primary" && "bg-primary-soft text-primary",
      tone === "warning" && "bg-sun-soft text-sun-ink",
      tone === "success" && "bg-success-soft text-success",
      tone === "danger" && "bg-destructive-soft text-destructive")}>
      {children}
    </span>
  );
}

export function Empty({ title, children, action }: { title: string; children?: React.ReactNode; action?: React.ReactNode }) {
  return (
    <div className="rounded-lg bg-muted px-6 py-12 text-center">
      <p className="font-medium">{title}</p>
      {children && <p className="mx-auto mt-1 max-w-sm text-sm text-muted-foreground">{children}</p>}
      {action && <div className="mt-4">{action}</div>}
    </div>
  );
}
