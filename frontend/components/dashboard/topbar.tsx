"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import {
  Menu,
  Search,
  Moon,
  Sun,
  Settings,
  UserRound,
  LogOut,
} from "lucide-react";
import { useTheme } from "next-themes";
import { useMe, useReviewQueue } from "@/lib/api/queries";
import { authClient } from "@/lib/auth/client";
import { Button } from "@/components/ui/button";
import { Avatar, AvatarFallback, AvatarImage } from "@/components/ui/avatar";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuGroup,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import {
  Sheet,
  SheetContent,
  SheetHeader,
  SheetTitle,
} from "@/components/ui/sheet";
import { CommandMenu } from "./command-menu";
import PlaygroundPage from "@/app/dashboard/playground/page";

const nav = [
  { label: "Overview", href: "/dashboard", paths: ["/dashboard"] },
  {
    label: "Review",
    href: "/dashboard/review",
    paths: ["/dashboard/review", "/dashboard/actions"],
  },
  {
    label: "Tickets",
    href: "/dashboard/tickets",
    paths: ["/dashboard/tickets"],
  },
  {
    label: "Customers",
    href: "/dashboard/customers",
    paths: ["/dashboard/customers"],
  },
  {
    label: "Knowledge",
    href: "/dashboard/knowledge",
    paths: ["/dashboard/knowledge", "/dashboard/knowledge-base"],
  },
  {
    label: "Rules",
    href: "/dashboard/automation",
    paths: [
      "/dashboard/automation",
      "/dashboard/config",
      "/dashboard/procedures",
    ],
  },
  {
    label: "Connections",
    href: "/dashboard/channels",
    paths: ["/dashboard/channels", "/dashboard/connectors"],
  },
  {
    label: "Insights",
    href: "/dashboard/analytics",
    paths: [
      "/dashboard/analytics",
      "/dashboard/evals",
      "/dashboard/shadow-report",
      "/dashboard/usage",
    ],
  },
];
const subnav = {
  Review: [
    { label: "Review queue", href: "/dashboard/review" },
    { label: "Actions", href: "/dashboard/actions" },
  ],
  Rules: [
    { label: "Automation", href: "/dashboard/automation" },
    { label: "Procedures", href: "/dashboard/procedures" },
  ],
  Connections: [
    { label: "Channels", href: "/dashboard/channels" },
    { label: "Data connectors", href: "/dashboard/connectors" },
  ],
  Insights: [
    { label: "Analytics", href: "/dashboard/analytics" },
    { label: "Evals", href: "/dashboard/evals" },
    { label: "Shadow report", href: "/dashboard/shadow-report" },
  ],
  Settings: [
    { label: "Workspace", href: "/dashboard/settings" },
    { label: "Team", href: "/dashboard/settings/team" },
    { label: "Integrations", href: "/dashboard/settings/integrations" },
    { label: "Account", href: "/dashboard/settings/account" },
  ],
};
function matches(path: string, base: string) {
  return (
    path === base || (base !== "/dashboard" && path.startsWith(base + "/"))
  );
}
function ThemeControl() {
  const { resolvedTheme, setTheme } = useTheme();
  const [mounted, setMounted] = useState(false);
  useEffect(() => {
    /* Theme is known after hydration. */
    // eslint-disable-next-line react-hooks/set-state-in-effect
    setMounted(true);
  }, []);
  return (
    <Button
      variant="ghost"
      size="icon"
      aria-label="Toggle theme"
      disabled={!mounted}
      onClick={() => setTheme(resolvedTheme === "dark" ? "light" : "dark")}
    >
      {mounted && resolvedTheme === "dark" ? <Sun /> : <Moon />}
    </Button>
  );
}
export function Topbar({
  userEmail,
  userImage,
}: {
  userEmail?: string | null;
  userImage?: string | null;
}) {
  const pathname = usePathname();
  const router = useRouter();
  const { resolvedTheme, setTheme } = useTheme();
  const [helpOpen, setHelpOpen] = useState(false);
  const [cmdOpen, setCmdOpen] = useState(false);
  const [menuOpen, setMenuOpen] = useState(false);
  const [testOpen, setTestOpen] = useState(false);
  const { data: me } = useMe();
  const { data: queue } = useReviewQueue();
  const active = nav.find((item) =>
    item.paths.some((path) => matches(pathname, path)),
  );
  const section = pathname.startsWith("/dashboard/settings")
    ? "Settings"
    : active?.label;
  const subs =
    section && section in subnav ? subnav[section as keyof typeof subnav] : [];
  useEffect(() => {
    const match = pathname.match(/^\/dashboard\/tickets\/([^/]+)$/);
    if (!match || !me?.tenant_id) return;
    const key = `triax-recent-tickets:${me.tenant_id}`;
    const id = match[1];
    try {
      const saved = JSON.parse(localStorage.getItem(key) || "[]");
      const previous = Array.isArray(saved)
        ? saved.filter((item): item is string => typeof item === "string")
        : [];
      localStorage.setItem(
        key,
        JSON.stringify(
          [id, ...previous.filter((item) => item !== id)].slice(0, 5),
        ),
      );
    } catch {
      /* Recent tickets are optional when storage is unavailable. */
    }
  }, [pathname, me?.tenant_id]);
  useEffect(() => {
    function onKeyDown(event: KeyboardEvent) {
      const target = event.target as HTMLElement | null;
      if (
        event.key === "?" &&
        !event.metaKey &&
        !event.ctrlKey &&
        !event.altKey &&
        !target?.closest("input, textarea, select, [contenteditable=true]")
      ) {
        event.preventDefault();
        setHelpOpen(true);
      }
    }
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, []);
  const navRef = useRef<HTMLElement>(null);
  const indicator = useRef<HTMLSpanElement>(null);
  const hoverIndicator = useRef<HTMLSpanElement>(null);
  useEffect(() => {
    const element = navRef.current;
    const bar = indicator.current;
    if (!element || !bar) return;
    const update = () => {
      const selected = element.querySelector<HTMLElement>(
        '[aria-current="page"]',
      );
      if (selected) {
        bar.style.width = `${selected.offsetWidth}px`;
        bar.style.transform = `translateX(${selected.offsetLeft}px)`;
        bar.style.opacity = "1";
      } else bar.style.opacity = "0";
    };
    update();
    const observer = new ResizeObserver(update);
    observer.observe(element);
    return () => observer.disconnect();
  }, [pathname]);
  const email = me?.email || userEmail || "";
  const name = me?.name || email.split("@")[0] || "Admin";
  const avatarUrl =
    userImage && /^https:\/\//i.test(userImage) ? userImage : undefined;
  return (
    <>
      <header className="dashboard-header" aria-label="Primary">
        <div className="dashboard-header-inner">
          <div className="dashboard-brand">
            <Link className="dashboard-wordmark" href="/dashboard">
              triax
            </Link>
            <DropdownMenu>
              <DropdownMenuTrigger className="dashboard-workspace">
                {me?.tenant_name || "Workspace"}
              </DropdownMenuTrigger>
              <DropdownMenuContent align="start">
                <DropdownMenuItem
                  onClick={() => {
                    if (me?.tenant_id)
                      void navigator.clipboard.writeText(me.tenant_id);
                  }}
                >
                  Copy workspace ID
                </DropdownMenuItem>
                <DropdownMenuItem
                  onClick={() => router.push("/dashboard/settings")}
                >
                  Settings
                </DropdownMenuItem>
              </DropdownMenuContent>
            </DropdownMenu>
          </div>
          <nav
            ref={navRef}
            className="dashboard-nav"
            aria-label="Dashboard"
            onMouseLeave={() => {
              if (hoverIndicator.current)
                hoverIndicator.current.style.opacity = "0";
            }}
          >
            <span ref={hoverIndicator} className="dashboard-nav-hover" />
            {nav.map((item) => (
              <Link
                key={item.href}
                href={item.href}
                onMouseEnter={(event) => {
                  const el = event.currentTarget;
                  if (hoverIndicator.current) {
                    hoverIndicator.current.style.width = `${el.offsetWidth}px`;
                    hoverIndicator.current.style.transform = `translateX(${el.offsetLeft}px)`;
                    hoverIndicator.current.style.opacity = "1";
                  }
                }}
                aria-current={active?.label === item.label ? "page" : undefined}
              >
                {item.label}
                {item.label === "Review" && queue?.items?.length ? (
                  <span className="dashboard-count" aria-live="polite">
                    {" "}
                    {queue.items.length > 99 ? "99+" : queue.items.length}
                  </span>
                ) : null}
              </Link>
            ))}
            <span ref={indicator} className="dashboard-nav-indicator" />
          </nav>
          <div className="dashboard-header-actions">
            <Button
              variant="outline"
              onClick={() => setCmdOpen(true)}
              className="dashboard-search"
            >
              <Search aria-hidden="true" />
              <span>Search or jump to</span>
              <kbd>Ctrl K</kbd>
            </Button>
            <Button
              onClick={() => setTestOpen(true)}
              className="dashboard-test"
            >
              Test a ticket
            </Button>
            <div className="dashboard-theme">
              <ThemeControl />
            </div>
            <DropdownMenu>
              <DropdownMenuTrigger
                className="dashboard-avatar"
                aria-label="Account menu"
              >
                <Avatar>
                  {avatarUrl && (
                    <AvatarImage
                      src={avatarUrl}
                      alt=""
                      referrerPolicy="no-referrer"
                    />
                  )}
                  <AvatarFallback>
                    {name.slice(0, 2).toUpperCase()}
                  </AvatarFallback>
                </Avatar>
              </DropdownMenuTrigger>
              <DropdownMenuContent
                align="end"
                className="dashboard-account-menu"
              >
                <DropdownMenuGroup>
                  <DropdownMenuLabel>
                    <div>{name}</div>
                    <div className="dashboard-account-email font-normal text-muted-foreground">
                      {email}
                    </div>
                  </DropdownMenuLabel>
                </DropdownMenuGroup>
                <DropdownMenuSeparator />
                <DropdownMenuItem
                  onClick={() => router.push("/dashboard/settings")}
                >
                  <Settings aria-hidden="true" />
                  Settings
                </DropdownMenuItem>
                <DropdownMenuItem
                  onClick={() => router.push("/dashboard/settings/account")}
                >
                  <UserRound aria-hidden="true" />
                  Account
                </DropdownMenuItem>
                <DropdownMenuItem
                  onClick={() =>
                    setTheme(resolvedTheme === "dark" ? "light" : "dark")
                  }
                >
                  {resolvedTheme === "dark" ? (
                    <Sun aria-hidden="true" />
                  ) : (
                    <Moon aria-hidden="true" />
                  )}
                  Theme
                </DropdownMenuItem>
                <DropdownMenuItem
                  onClick={async () => {
                    await authClient.signOut();
                    router.push("/sign-in");
                  }}
                >
                  <LogOut aria-hidden="true" />
                  Sign out
                </DropdownMenuItem>
              </DropdownMenuContent>
            </DropdownMenu>
            <Button
              variant="ghost"
              size="icon"
              className="dashboard-mobile-menu"
              aria-label="Open navigation"
              onClick={() => setMenuOpen(true)}
            >
              <Menu />
            </Button>
          </div>
        </div>
      </header>
      {subs.length > 0 && (
        <nav className="dashboard-subnav" aria-label={`${section} sections`}>
          {subs.map((item) => (
            <Link
              key={item.href}
              href={item.href}
              aria-current={pathname === item.href ? "page" : undefined}
            >
              {item.label}
            </Link>
          ))}
        </nav>
      )}
      <Sheet open={menuOpen} onOpenChange={setMenuOpen}>
        <SheetContent className="dashboard-navigation-sheet overflow-y-auto">
          <SheetHeader>
            <SheetTitle>Navigation</SheetTitle>
          </SheetHeader>
          <nav className="dashboard-mobile-links" aria-label="Mobile dashboard">
            {nav.map((item) => (
              <div key={item.href}>
                <Link href={item.href} onClick={() => setMenuOpen(false)}>
                  {item.label}
                </Link>
                {item.label in subnav &&
                  subnav[item.label as keyof typeof subnav].map((sub) => (
                    <Link
                      className="dashboard-mobile-sub"
                      key={sub.href}
                      href={sub.href}
                      onClick={() => setMenuOpen(false)}
                    >
                      {sub.label}
                    </Link>
                  ))}
              </div>
            ))}
            <div>
              <Link
                href="/dashboard/settings"
                onClick={() => setMenuOpen(false)}
              >
                Settings
              </Link>
              {subnav.Settings.slice(1).map((sub) => (
                <Link
                  className="dashboard-mobile-sub"
                  key={sub.href}
                  href={sub.href}
                  onClick={() => setMenuOpen(false)}
                >
                  {sub.label}
                </Link>
              ))}
            </div>
          </nav>
          <div className="flex items-center gap-3 px-4 pb-6">
            <Button
              onClick={() => {
                setMenuOpen(false);
                setTestOpen(true);
              }}
            >
              Test a ticket
            </Button>
            <ThemeControl />
          </div>
        </SheetContent>
      </Sheet>
      <Sheet open={testOpen} onOpenChange={setTestOpen}>
        <SheetContent className="dashboard-playground-sheet overflow-y-auto">
          <SheetHeader>
            <SheetTitle>Test a ticket</SheetTitle>
          </SheetHeader>
          <div className="px-4 pb-6">
            <PlaygroundPage embedded />
          </div>
        </SheetContent>
      </Sheet>
      <Dialog open={helpOpen} onOpenChange={setHelpOpen}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Keyboard shortcuts</DialogTitle>
            <DialogDescription>
              Move around the dashboard without changing a decision.
            </DialogDescription>
          </DialogHeader>
          <dl className="grid grid-cols-2 gap-3 text-sm">
            <dt>Search or jump</dt>
            <dd>Ctrl or Cmd + K</dd>
            <dt>Focus list search</dt>
            <dd>/</dd>
            <dt>Move through Review</dt>
            <dd>J or K</dd>
            <dt>Open a focused link</dt>
            <dd>Enter</dd>
            <dt>Close a dialog</dt>
            <dd>Esc</dd>
            <dt>Show shortcuts</dt>
            <dd>?</dd>
          </dl>
        </DialogContent>
      </Dialog>
      <CommandMenu
        open={cmdOpen}
        onOpenChange={setCmdOpen}
        onTest={() => {
          setCmdOpen(false);
          setTestOpen(true);
        }}
      />
    </>
  );
}
