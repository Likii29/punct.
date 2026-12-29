"use client";

import { createContext, useContext } from "react";
import type { Me, WorkspaceView } from "./types";

type Value = WorkspaceView & { me: Me; can: (permission: string) => boolean };
const Context = createContext<Value | null>(null);

export function WorkspaceProvider({ me, view, children }: { me: Me; view: WorkspaceView; children: React.ReactNode }) {
  const can = (p: string) => view.viewer.permissions.includes(p);
  return <Context value={{ ...view, me, can }}>{children}</Context>;
}

export function useWorkspace() {
  const value = useContext(Context);
  if (!value) throw new Error("useWorkspace must be used inside a workspace");
  return value;
}
