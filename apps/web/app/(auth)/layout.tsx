import { Suspense } from "react";
import { Mark, Wordmark } from "@/components/brand";

const STORY = [
  ["pending_confirmation", "Can you send the proposal by Friday?"],
  ["confirmed", "Sure, I'll send it."],
  ["overdue", "It's Saturday, and nobody has it."],
  ["completed", "Sent. The client has it."],
] as const;

export default function AuthLayout({ children }: { children: React.ReactNode }) {
  return (
    <div className="grid min-h-dvh lg:grid-cols-[minmax(26rem,5fr)_7fr]">
      <main className="flex flex-col px-6 py-8 sm:px-12">
        <Wordmark className="text-2xl" />
        <div className="my-auto w-full max-w-sm py-12">
          <Suspense>{children}</Suspense>
        </div>
      </main>
      <aside className="hidden flex-col justify-between bg-frame p-14 text-frame-foreground lg:flex">
        <p className="max-w-2xl font-display text-7xl leading-[1.02] font-extrabold tracking-[-0.04em] text-balance">
          Every conversation<Dot /> Every commitment<Dot /> Accounted for<Dot />
        </p>
        <ul className="flex max-w-xl flex-col gap-2.5">
          {STORY.map(([status, line], i) => (
            <li key={status} className="flex w-fit items-center gap-3.5 rounded-xl bg-frame-hover py-3 pr-6 pl-3 text-lg" style={{ marginLeft: `${i * 2.25}rem` }}>
              <Mark status={status} className="text-2xl" />
              {line}
            </li>
          ))}
        </ul>
      </aside>
    </div>
  );
}

const Dot = () => <span className="text-sun">.</span>;
