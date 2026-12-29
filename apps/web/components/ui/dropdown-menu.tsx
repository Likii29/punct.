"use client";

import { Check } from "lucide-react";
import { DropdownMenu as M } from "radix-ui";
import { cn } from "@/lib/utils";

export const DropdownMenu = M.Root;
export const DropdownMenuTrigger = M.Trigger;
export const DropdownMenuRadioGroup = M.RadioGroup;

export function DropdownMenuContent({ className, ...props }: React.ComponentProps<typeof M.Content>) {
  return (
    <M.Portal>
      <M.Content sideOffset={6} collisionPadding={8}
        className={cn("animate-pop z-50 min-w-52 rounded-lg border bg-popover p-1 shadow-lg", className)} {...props} />
    </M.Portal>
  );
}

const item =
  "flex cursor-pointer items-center gap-2.5 rounded-md px-2.5 py-1.5 text-sm outline-none select-none data-[highlighted]:bg-muted data-[disabled]:pointer-events-none data-[disabled]:opacity-50 [&_svg]:size-4";

export function DropdownMenuItem({ className, destructive, ...props }: React.ComponentProps<typeof M.Item> & { destructive?: boolean }) {
  return <M.Item className={cn(item, destructive && "text-destructive", className)} {...props} />;
}

export function DropdownMenuRadioItem({ children, ...props }: React.ComponentProps<typeof M.RadioItem>) {
  return (
    <M.RadioItem className={item} {...props}>
      {children}
      <M.ItemIndicator className="ml-auto"><Check /></M.ItemIndicator>
    </M.RadioItem>
  );
}

export const DropdownMenuLabel = (props: React.ComponentProps<typeof M.Label>) => (
  <M.Label className="px-2.5 py-1.5 text-xs text-muted-foreground" {...props} />
);
export const DropdownMenuSeparator = () => <M.Separator className="my-1 h-px bg-border" />;
