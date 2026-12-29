"use client";

import { Tabs as T } from "radix-ui";

export const Tabs = T.Root;
export const TabsContent = (props: React.ComponentProps<typeof T.Content>) => (
  <T.Content className="pt-6 outline-none" {...props} />
);
export const TabsList = ({ label, children }: { label: string; children: React.ReactNode }) => (
  <T.List aria-label={label} className="flex gap-6 overflow-x-auto border-b">{children}</T.List>
);
export const TabsTrigger = (props: React.ComponentProps<typeof T.Trigger>) => (
  <T.Trigger
    className="-mb-px border-b-2 border-transparent py-2.5 text-sm font-medium whitespace-nowrap text-muted-foreground -outline-offset-2 hover:text-foreground data-[state=active]:border-primary data-[state=active]:text-foreground"
    {...props}
  />
);
