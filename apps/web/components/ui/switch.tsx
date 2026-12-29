"use client";

import { Switch as S } from "radix-ui";

export const Switch = (props: React.ComponentProps<typeof S.Root>) => (
  <S.Root
    className="inline-flex h-5 w-9 shrink-0 items-center rounded-full bg-input p-0.5 transition-colors disabled:opacity-50 data-[state=checked]:bg-primary"
    {...props}
  >
    <S.Thumb className="size-4 rounded-full bg-white shadow-sm transition-transform data-[state=checked]:translate-x-4" />
  </S.Root>
);
