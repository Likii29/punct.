"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useTheme } from "next-themes";
import { useEffect, useState, useSyncExternalStore } from "react";
import {
  CalendarDays, ChartNoAxesColumn, Check, ChevronsUpDown, House, Inbox, ListChecks, LogOut, Menu, MessageSquare,
  PanelLeftClose, PanelLeftOpen, Plug, Plus, Search, Settings, Sparkles, UserRound, Users, Video, type LucideIcon,
} from "lucide-react";
import { Wordmark } from "@/components/brand";
import { SearchDialog } from "@/components/search-dialog";
import { signOut } from "@/components/single-page";
import { Button } from "@/components/ui/button";
import { Dialog, DialogTrigger, DrawerContent } from "@/components/ui/dialog";
import {
  DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuLabel, DropdownMenuRadioGroup,
  DropdownMenuRadioItem, DropdownMenuSeparator, DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { Avatar } from "@/components/ui/misc";
import { Tooltip } from "@/components/ui/tooltip";
import { useNotifications } from "@/lib/queries";
import { ROLE_LABEL } from "@/lib/types";
import { cn } from "@/lib/utils";
import { useWorkspace } from "@/lib/workspace";

type Item = { label: string; icon: LucideIcon; path: string; badge?: "messages" | "inbox" };
const WORK: Item[] = [
  { label: "Dashboard", icon: House, path: "" },
  { label: "Inbox", icon: Inbox, path: "/inbox", badge: "inbox" },
  { label: "Messages", icon: MessageSquare, path: "/messages", badge: "messages" },
  { label: "Meetings", icon: Video, path: "/meetings" },
  { label: "Promise Ledger", icon: ListChecks, path: "/ledger" },
  { label: "Calendar", icon: CalendarDays, path: "/calendar" },
  { label: "AI Assistant", icon: Sparkles, path: "/assistant" },
  { label: "Integrations", icon: Plug, path: "/integrations" },
];
const MANAGE: Item[] = [
  { label: "Team", icon: Users, path: "/team" },
  { label: "Analytics", icon: ChartNoAxesColumn, path: "/analytics" },
  { label: "Company settings", icon: Settings, path: "/settings" },
];

const KEY = "punct:sidebar";
const listeners = new Set<() => void>();
let fallback = false;
const readCollapsed = () => {
  try {
    return localStorage.getItem(KEY) === "collapsed";
  } catch {
    return fallback;
  }
};
const writeCollapsed = (value: boolean) => {
  fallback = value;
  try {
    localStorage.setItem(KEY, value ? "collapsed" : "open");
  } catch {}
  listeners.forEach((l) => l());
};
const subscribe = (l: () => void) => (listeners.add(l), () => void listeners.delete(l));

export function AppShell({ children }: { children: React.ReactNode }) {
  const collapsed = useSyncExternalStore(subscribe, readCollapsed, () => false);
  const [drawer, setDrawer] = useState(false);
  const [searching, setSearching] = useState(false);
  useEffect(() => {
    const open = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        setSearching(true);
      }
    };
    window.addEventListener("keydown", open);
    return () => window.removeEventListener("keydown", open);
  }, []);
  const search = () => { setDrawer(false); setSearching(true); };
  return (
    <div className="flex h-dvh flex-col bg-frame text-frame-foreground md:flex-row">
      <a href="#content" className="sr-only z-50 rounded-full bg-sun px-4 py-2 font-semibold text-[#1a1939] focus:not-sr-only focus:fixed focus:top-3 focus:left-3">
        Skip to content
      </a>
      <aside className={cn("hidden h-dvh shrink-0 transition-[width] duration-150 md:block", collapsed ? "w-[4.5rem]" : "w-64")}>
        <Sidebar collapsed={collapsed} onToggle={() => writeCollapsed(!collapsed)} onSearch={search} />
      </aside>
      <header className="flex items-center gap-2 px-3 py-2 md:hidden">
        <Dialog open={drawer} onOpenChange={setDrawer}>
          <DialogTrigger asChild>
            <Button variant="ghost" size="icon" className="hover:bg-frame-hover" aria-label="Open navigation"><Menu /></Button>
          </DialogTrigger>
          <DrawerContent title="Navigation"><Sidebar onNavigate={() => setDrawer(false)} onSearch={search} /></DrawerContent>
        </Dialog>
        <Wordmark />
        <Button variant="ghost" size="icon" className="ml-auto hover:bg-frame-hover" aria-label="Search" onClick={search}><Search /></Button>
      </header>
      <main id="content" tabIndex={-1} className="@container min-h-0 min-w-0 flex-1 overflow-y-auto rounded-t-xl bg-background text-foreground outline-none md:my-2.5 md:mr-2.5 md:rounded-xl">
        {children}
      </main>
      <SearchDialog open={searching} onOpenChange={setSearching} />
    </div>
  );
}

/** Ordinary pages. Messages, the assistant and meeting rooms lay themselves out edge to edge. */
export function Page({ title, actions, children, className }: { title?: React.ReactNode; actions?: React.ReactNode; children: React.ReactNode; className?: string }) {
  return (
    <div className={cn("mx-auto max-w-6xl px-5 py-8 sm:px-8 lg:px-12 lg:py-11", className)}>
      {title && (
        <header className="mb-7 flex flex-wrap items-center justify-between gap-4">
          <h1 className="text-4xl font-extrabold">{title}</h1>
          {actions && <div className="flex flex-wrap gap-2">{actions}</div>}
        </header>
      )}
      {children}
    </div>
  );
}

function Sidebar({ collapsed = false, onToggle, onNavigate, onSearch }: { collapsed?: boolean; onToggle?: () => void; onNavigate?: () => void; onSearch: () => void }) {
  return (
    <div className="flex h-full flex-col gap-1 bg-frame p-3 text-frame-foreground">
      <div className={cn("mb-2 flex h-11 items-center", collapsed ? "justify-center" : "justify-between pl-2.5")}>
        {!collapsed && <Wordmark className="text-2xl" />}
        {onToggle && (
          <Tooltip label={collapsed ? "Expand sidebar" : undefined}>
            <Button variant="ghost" size="icon" className="text-frame-muted hover:bg-frame-hover" onClick={onToggle}
              aria-label={collapsed ? "Expand sidebar" : "Collapse sidebar"}>
              {collapsed ? <PanelLeftOpen /> : <PanelLeftClose />}
            </Button>
          </Tooltip>
        )}
      </div>
      <WorkspaceMenu collapsed={collapsed} />
      <Tooltip label={collapsed ? "Search" : undefined}>
        <button type="button" onClick={onSearch} aria-label="Search"
          className={cn("mt-2 flex h-10 shrink-0 items-center gap-2.5 rounded-full bg-frame-hover text-sm text-frame-muted hover:text-frame-foreground", collapsed ? "justify-center" : "px-3.5")}>
          <Search className="size-4" aria-hidden />
          {!collapsed && <><span>Search</span><kbd className="ml-auto font-sans text-xs">Ctrl K</kbd></>}
        </button>
      </Tooltip>
      <nav aria-label="Main" className="mt-3 min-h-0 flex-1 overflow-y-auto">
        <NavList items={WORK} collapsed={collapsed} onNavigate={onNavigate} />
        {collapsed ? <hr className="my-3 border-frame-hover" /> : <h2 className="mt-5 mb-1 px-3 font-sans text-xs font-medium tracking-normal text-frame-muted">Management</h2>}
        <NavList items={MANAGE} collapsed={collapsed} onNavigate={onNavigate} />
      </nav>
      <UserMenu collapsed={collapsed} />
    </div>
  );
}

function NavList({ items, collapsed, onNavigate }: { items: Item[]; collapsed: boolean; onNavigate?: () => void }) {
  const { company } = useWorkspace();
  const pathname = usePathname();
  const { data } = useNotifications();
  const counts = { messages: data?.unread_messages ?? 0, inbox: (data?.unread ?? 0) + (data?.pending_proposals ?? 0) };
  const base = `/w/${company.slug}`;
  return (
    <ul className="space-y-0.5">
      {items.map(({ label, icon: Icon, path, badge }) => {
        const active = path ? pathname.startsWith(base + path) : pathname === base;
        const count = badge ? counts[badge] : 0;
        return (
          <li key={label}>
            <Tooltip label={collapsed ? label : undefined}>
              <Link href={base + path} onClick={onNavigate} aria-current={active ? "page" : undefined}
                className={cn("relative flex h-10 items-center gap-3 rounded-full text-[0.9375rem] font-medium [&_svg]:size-[1.1rem] [&_svg]:shrink-0", collapsed ? "justify-center" : "px-3.5",
                  active ? "bg-background text-foreground" : "hover:bg-frame-hover")}>
                <Icon aria-hidden />
                <span className={cn(collapsed && "sr-only")}>{label}</span>
                {count > 0 && (
                  <span aria-label={`${count} new`} className={cn("rounded-full bg-sun px-1.5 text-xs font-bold text-[#1a1939] tabular-nums", collapsed ? "absolute top-0.5 right-1" : "ml-auto")}>
                    {count > 99 ? "99+" : count}
                  </span>
                )}
              </Link>
            </Tooltip>
          </li>
        );
      })}
    </ul>
  );
}

function CompanyMark({ name }: { name: string }) {
  return (
    <span aria-hidden className="grid size-7 shrink-0 place-items-center rounded-[38%] bg-sun font-display text-sm font-extrabold text-[#1a1939]">
      {name[0]?.toUpperCase()}
    </span>
  );
}

function WorkspaceMenu({ collapsed }: { collapsed: boolean }) {
  const { company, me } = useWorkspace();
  return (
    <DropdownMenu>
      <DropdownMenuTrigger aria-label={`Workspace: ${company.name}. Switch workspace`}
        className={cn("flex h-12 shrink-0 items-center gap-2.5 rounded-full text-left hover:bg-frame-hover", collapsed ? "justify-center" : "px-2")}>
        <CompanyMark name={company.name} />
        {!collapsed && (
          <>
            <span className="min-w-0 flex-1 truncate text-sm font-medium">{company.name}</span>
            <ChevronsUpDown className="mr-1 size-4 text-frame-muted" aria-hidden />
          </>
        )}
      </DropdownMenuTrigger>
      <DropdownMenuContent align="start">
        <DropdownMenuLabel>Your workspaces</DropdownMenuLabel>
        {me.memberships.map((m) => (
          <DropdownMenuItem key={m.slug} asChild>
            <Link href={`/w/${m.slug}`} aria-current={m.slug === company.slug ? "true" : undefined}>
              <CompanyMark name={m.company_name} />
              <span className="min-w-0 flex-1 truncate">{m.company_name}</span>
              {m.slug === company.slug && <Check aria-hidden />}
            </Link>
          </DropdownMenuItem>
        ))}
        <DropdownMenuSeparator />
        <DropdownMenuItem asChild><Link href="/onboarding"><Plus /> Create a workspace</Link></DropdownMenuItem>
      </DropdownMenuContent>
    </DropdownMenu>
  );
}

function UserMenu({ collapsed }: { collapsed: boolean }) {
  const { me, viewer } = useWorkspace();
  const { theme, setTheme } = useTheme();
  const name = me.full_name || me.email;
  return (
    <DropdownMenu>
      <DropdownMenuTrigger aria-label="Your account"
        className={cn("flex h-13 shrink-0 items-center gap-2.5 rounded-full text-left hover:bg-frame-hover", collapsed ? "justify-center" : "px-2")}>
        <Avatar name={name} />
        {!collapsed && (
          <span className="min-w-0">
            <span className="block truncate text-sm font-medium">{name}</span>
            <span className="block truncate text-xs text-frame-muted">{viewer.job_title || ROLE_LABEL[viewer.role]}</span>
          </span>
        )}
      </DropdownMenuTrigger>
      <DropdownMenuContent align="start" side="top">
        <DropdownMenuItem asChild><Link href="/account"><UserRound /> Your account</Link></DropdownMenuItem>
        <DropdownMenuSeparator />
        <DropdownMenuLabel>Appearance</DropdownMenuLabel>
        <DropdownMenuRadioGroup value={theme} onValueChange={setTheme}>
          <DropdownMenuRadioItem value="light">Light</DropdownMenuRadioItem>
          <DropdownMenuRadioItem value="dark">Dark</DropdownMenuRadioItem>
          <DropdownMenuRadioItem value="system">Match my device</DropdownMenuRadioItem>
        </DropdownMenuRadioGroup>
        <DropdownMenuSeparator />
        <DropdownMenuItem onSelect={() => void signOut()}><LogOut /> Sign out</DropdownMenuItem>
      </DropdownMenuContent>
    </DropdownMenu>
  );
}
