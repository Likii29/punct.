"use client";

import { X } from "lucide-react";
import { Dialog as D } from "radix-ui";
import { cn } from "@/lib/utils";

export const Dialog = D.Root;
export const DialogTrigger = D.Trigger;
export const DialogClose = D.Close;

export function DialogContent({
  title, description, className, children,
}: { title: string; description?: React.ReactNode; className?: string; children: React.ReactNode }) {
  return (
    <D.Portal>
      <D.Overlay className="fixed inset-0 z-40 bg-[#0e0e24]/55" />
      <D.Content
        {...(description ? {} : { "aria-describedby": undefined })}
        className={cn(
          "animate-pop fixed top-[12vh] left-1/2 z-50 max-h-[80vh] w-[calc(100vw-2rem)] max-w-md -translate-x-1/2 overflow-y-auto rounded-xl border bg-popover p-6 shadow-2xl",
          className,
        )}
      >
        <D.Title className="pr-8 text-2xl font-bold">{title}</D.Title>
        {description && <D.Description className="mt-1.5 text-sm text-muted-foreground">{description}</D.Description>}
        <div className="mt-5">{children}</div>
        <D.Close className="absolute top-5 right-5 rounded-sm text-muted-foreground hover:text-foreground" aria-label="Close">
          <X className="size-4" />
        </D.Close>
      </D.Content>
    </D.Portal>
  );
}

export function DrawerContent({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <D.Portal>
      <D.Overlay className="fixed inset-0 z-40 bg-[#0e0e24]/55" />
      <D.Content aria-describedby={undefined} className="animate-pop fixed inset-y-0 left-0 z-50 w-72 bg-frame">
        <D.Title className="sr-only">{title}</D.Title>
        {children}
      </D.Content>
    </D.Portal>
  );
}
