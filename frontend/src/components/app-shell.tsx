"use client";
import { useQueryClient } from "@tanstack/react-query";
import {
  Activity, Bell, CalendarClock, Cctv, ChartColumn, ChartLine, ChevronDown, Database, FileSearch, FileVideo, Flame, FlaskConical, Footprints, KeyRound, LayoutDashboard, ListTree, LogOut, Map, Menu, MonitorPlay, Route, ScrollText, Search, Settings, Share2, ShieldAlert,
  SquareDashed, UserRound, UserRoundCheck, Users, Waypoints, X,
} from "lucide-react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { DropdownMenu } from "radix-ui";
import { useEffect, useState, type ReactNode } from "react";
import { Button } from "@/components/ui/button";
import { Wordmark } from "@/components/wordmark";
import { Status, TONE_TEXT } from "@/components/ui/display";
import { useAlertSummary } from "@/hooks/use-alerts";
import { useLiveConnection } from "@/hooks/use-live-connection";
import { useMe } from "@/hooks/use-me";
import { signOut } from "@/lib/api";
import { cn } from "@/lib/cn";
import { SEVERITIES } from "@/lib/security";
import { useLive } from "@/store/live";
import { useToasts } from "@/store/toasts";

/** Only pages that work are listed. Later phases add their own entries. */
const NAV = [
  {
    group: "Monitor",
    items: [
      { href: "/", label: "Command Center", icon: LayoutDashboard, needs: null },
      { href: "/live", label: "Live Surveillance", icon: MonitorPlay, needs: "cameras.view" },
      { href: "/map", label: "Digital Twin", icon: Map, needs: "cameras.view" },
      { href: "/movement", label: "Movement Analytics", icon: Flame, needs: "analytics.view" },
      { href: "/cameras", label: "Cameras", icon: Cctv, needs: "cameras.view" },
      { href: "/reports", label: "Reports", icon: ChartColumn, needs: "analytics.view" },
    ],
  },
  {
    group: "Security",
    items: [
      { href: "/alerts", label: "Alerts", icon: Bell, needs: "incidents.view" },
      { href: "/incidents", label: "Incidents", icon: ShieldAlert, needs: "incidents.view" },
      { href: "/events", label: "Events", icon: ListTree, needs: "incidents.view" },
      { href: "/search", label: "Search", icon: Search, needs: "incidents.view" },
      { href: "/investigator", label: "Incident Investigator", icon: FileSearch, needs: "incidents.view" },
      { href: "/correlation", label: "Event Correlation", icon: Share2, needs: "incidents.view" },
      { href: "/anomalies", label: "Unusual Movement", icon: Route, needs: "incidents.view" },
      { href: "/evidence", label: "Evidence", icon: FileVideo, needs: "evidence.view" },
      { href: "/movements", label: "Movements", icon: Waypoints, needs: "evidence.view" },
      { href: "/identities", label: "Enrolled People", icon: UserRoundCheck, needs: "identities.view" },
    ],
  },
  {
    group: "Rules",
    items: [
      { href: "/zones", label: "Zones and Boundaries", icon: SquareDashed, needs: "cameras.view" },
      { href: "/activities", label: "Activities", icon: Footprints, needs: "cameras.view" },
      { href: "/schedules", label: "Schedules", icon: CalendarClock, needs: "cameras.view" },
    ],
  },
  {
    group: "Research",
    items: [
      { href: "/lab", label: "Model Evaluation Lab", icon: FlaskConical, needs: "research.view" },
      { href: "/datasets", label: "Dataset Management", icon: Database, needs: "research.view" },
      { href: "/experiments", label: "Experiment Tracking", icon: ChartLine, needs: "research.view" },
    ],
  },
  {
    group: "Administration",
    items: [
      { href: "/users", label: "Users", icon: Users, needs: "users.read" },
      { href: "/roles", label: "Roles", icon: KeyRound, needs: "users.read" },
      { href: "/settings", label: "System Settings", icon: Settings, needs: "settings.read" },
    ],
  },
  {
    group: "Oversight",
    items: [
      { href: "/system", label: "Observability", icon: Activity, needs: "system.read" },
      { href: "/audit", label: "Audit Log", icon: ScrollText, needs: "audit.read" },
    ],
  },
];

function Navigation({ onNavigate }: { onNavigate: () => void }) {
  const pathname = usePathname();
  const { can } = useMe();
  return (
    <nav aria-label="Main" className="space-y-5 px-3">
      {NAV.map(({ group, items }) => {
        const visible = items.filter((item) => !item.needs || can(item.needs));
        if (!visible.length) return null;
        return (
          <div key={group}>
            <h2 className="mb-1 px-2 text-[13px] text-muted">{group}</h2>
            <ul className="space-y-0.5">
              {visible.map(({ href, label, icon: Icon }) => (
                <li key={href}>
                  <Link
                    href={href}
                    onClick={onNavigate}
                    aria-current={pathname === href || (href !== "/" && pathname.startsWith(`${href}/`)) ? "page" : undefined}
                    className="flex h-8 items-center gap-2.5 rounded-md px-2 text-muted hover:bg-raised hover:text-ink aria-[current=page]:bg-raised aria-[current=page]:font-medium aria-[current=page]:text-ink"
                  >
                    <Icon aria-hidden className="size-4" />
                    {label}
                  </Link>
                </li>
              ))}
            </ul>
          </div>
        );
      })}
    </nav>
  );
}

function Clock({ timeZone }: { timeZone: string }) {
  const [now, setNow] = useState(() => new Date());
  useEffect(() => {
    const timer = setInterval(() => setNow(new Date()), 1000);
    return () => clearInterval(timer);
  }, []);
  return (
    <time dateTime={now.toISOString()} className="hidden text-[13px] text-muted tabular-nums sm:block">
      {now.toLocaleTimeString("en-GB", { timeZone })} <span>{timeZone.replaceAll("_", " ")}</span>
    </time>
  );
}

/** The newest state always comes from the server, so alerts missed while offline are counted too. */
function AlertsLink() {
  const { data } = useAlertSummary();
  const count = data?.unacknowledged ?? 0;
  const worst = data?.newest[0];
  return (
    <Link
      href="/alerts"
      aria-label={count ? `${count} ${count === 1 ? "alert" : "alerts"} not acknowledged` : "Alerts"}
      className="flex h-8 items-center gap-1.5 rounded-md px-2 text-muted hover:bg-raised hover:text-ink"
    >
      <Bell aria-hidden className={cn("size-4", worst && TONE_TEXT[SEVERITIES[worst.severity].tone])} />
      {count > 0 && <span className="font-semibold tabular-nums text-ink">{count > 99 ? "99+" : count}</span>}
    </Link>
  );
}

const menuItem = "flex items-center gap-2.5 rounded-sm px-2 py-1.5 outline-none data-highlighted:bg-line";

function UserMenu() {
  const { user } = useMe();
  const router = useRouter();
  const client = useQueryClient();
  const show = useToasts((s) => s.show);
  const leave = async () => {
    try {
      await signOut();
      router.replace("/login");
      client.clear();
    } catch {
      show("Sign-out failed, so you are still signed in. Try again.", "critical");
    }
  };
  return (
    <DropdownMenu.Root>
      <DropdownMenu.Trigger asChild>
        <Button variant="ghost" className="text-ink">
          {user.full_name}
          <ChevronDown aria-hidden className="text-muted" />
        </Button>
      </DropdownMenu.Trigger>
      <DropdownMenu.Portal>
        <DropdownMenu.Content align="end" sideOffset={6} className="z-50 w-56 rounded-md border border-line-strong/60 bg-raised p-1 shadow-xl">
          <div className="border-b border-line px-2 pb-2 pt-1.5">
            <p className="truncate font-medium">{user.username}</p>
            <p className="text-[13px] text-muted">{user.role.name}</p>
          </div>
          <DropdownMenu.Item className={cn(menuItem, "mt-1")} onSelect={() => router.push("/account")}>
            <UserRound aria-hidden className="size-4 text-muted" /> Your account
          </DropdownMenu.Item>
          <DropdownMenu.Item className={menuItem} onSelect={leave}>
            <LogOut aria-hidden className="size-4 text-muted" /> Sign out
          </DropdownMenu.Item>
        </DropdownMenu.Content>
      </DropdownMenu.Portal>
    </DropdownMenu.Root>
  );
}

export function AppShell({ children }: { children: ReactNode }) {
  const { workspace, can } = useMe();
  const canView = can("cameras.view") || can("incidents.view");
  useLiveConnection(canView);
  const interrupted = useLive((s) => s.state === "interrupted");
  const [open, setOpen] = useState(false);
  return (
    <div className="min-h-dvh lg:grid lg:grid-cols-[15rem_1fr] print:block!">
      <a href="#main" className="sr-only z-[70] rounded-md bg-ink px-3 py-2 text-ground focus:not-sr-only focus:fixed focus:left-3 focus:top-3">
        Skip to content
      </a>
      {open && <div aria-hidden onClick={() => setOpen(false)} className="fixed inset-0 z-20 bg-black/60 lg:hidden" />}
      <aside
        onKeyDown={(e) => e.key === "Escape" && setOpen(false)}
        className={cn(
          "fixed inset-y-0 left-0 z-30 w-60 overflow-y-auto print:hidden! border-r border-line bg-panel lg:sticky lg:top-0 lg:block lg:h-dvh",
          !open && "hidden",
        )}
      >
        <div className="mb-3 flex h-14 items-center justify-between pl-5 pr-3">
          <Wordmark />
          <Button variant="ghost" size="icon" aria-label="Close menu" className="lg:hidden" onClick={() => setOpen(false)}>
            <X />
          </Button>
        </div>
        <Navigation onNavigate={() => setOpen(false)} />
      </aside>
      <div className="min-w-0">
        <header className="print:hidden sticky top-0 z-10 flex h-14 items-center gap-3 border-b border-line bg-ground px-4 lg:px-6">
          <Button variant="ghost" size="icon" aria-label="Open menu" className="lg:hidden" onClick={() => setOpen(true)}>
            <Menu />
          </Button>
          <span className="mr-auto truncate font-medium">{workspace.organization_name}</span>
          {canView && interrupted && <Status tone="high">Live updates interrupted</Status>}
          {can("incidents.view") && <AlertsLink />}
          <Clock timeZone={workspace.timezone} />
          <UserMenu />
        </header>
        <main id="main" className="mx-auto max-w-7xl px-4 py-6 lg:px-6">
          {children}
        </main>
      </div>
    </div>
  );
}
