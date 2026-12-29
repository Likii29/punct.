import { cn } from "@/lib/utils";

export const Wordmark = ({ className }: { className?: string }) => (
  <span className={cn("font-display text-xl font-extrabold tracking-tight", className)}>
    Punct<span className="text-sun">.</span>
  </span>
);

/**
 * The status language of the product. A commitment is a sentence: it opens as a question,
 * carries on, and is only finished when it reaches its full stop.
 */
export const MARKS: Record<string, { mark: string; label: string; tone: string }> = {
  pending_confirmation: { mark: "?", label: "Needs confirmation", tone: "bg-primary-soft text-primary" },
  confirmed: { mark: ",", label: "Confirmed", tone: "bg-muted text-foreground" },
  in_progress: { mark: "…", label: "In progress", tone: "bg-sun-soft text-sun-ink" },
  completed: { mark: ".", label: "Completed", tone: "bg-success-soft text-success" },
  overdue: { mark: "!", label: "Overdue", tone: "bg-destructive-soft text-destructive" },
  rescheduled: { mark: ";", label: "Rescheduled", tone: "bg-sun-soft text-sun-ink" },
  cancelled: { mark: "–", label: "Cancelled", tone: "bg-muted text-muted-foreground" },
  disputed: { mark: "‽", label: "Disputed", tone: "bg-destructive-soft text-destructive" },
};

const LIFT: Record<string, string> = { ",": "-translate-y-[0.3em]", "…": "-translate-y-[0.2em]", ".": "-translate-y-[0.32em] scale-125", ";": "-translate-y-[0.08em]" };

/** The mark on its own, sized by font-size. */
export const Mark = ({ status, className }: { status: string; className?: string }) => {
  const { mark, tone } = MARKS[status] ?? MARKS.confirmed;
  return (
    <span aria-hidden className={cn("inline-grid size-[1.55em] shrink-0 place-items-center overflow-hidden rounded-[38%] font-display leading-none font-extrabold", tone, className)}>
      <span className={LIFT[mark]}>{mark}</span>
    </span>
  );
};

export function StatusMark({ status, className }: { status: string; className?: string }) {
  const label = (MARKS[status] ?? MARKS.confirmed).label;
  return <span role="img" aria-label={label} title={label} className={cn("inline-flex text-xl", className)}><Mark status={status} /></span>;
}

export const StatusTag = ({ status }: { status: string }) => (
  <span className="inline-flex items-center gap-2 text-sm font-semibold"><Mark status={status} className="text-base" /><span>{(MARKS[status] ?? MARKS.confirmed).label}</span></span>
);
