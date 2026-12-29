"use client";

import { Tooltip as T } from "radix-ui";

export const TooltipProvider = ({ children }: { children: React.ReactNode }) => (
  <T.Provider delayDuration={250}>{children}</T.Provider>
);

export function Tooltip({ label, side = "right", children }: { label?: string; side?: "right" | "top"; children: React.ReactNode }) {
  if (!label) return children;
  return (
    <T.Root>
      <T.Trigger asChild>{children}</T.Trigger>
      <T.Portal>
        <T.Content side={side} sideOffset={6} className="z-50 rounded-md bg-foreground px-2 py-1 text-xs text-background">
          {label}
        </T.Content>
      </T.Portal>
    </T.Root>
  );
}
