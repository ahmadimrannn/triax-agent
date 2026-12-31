"use client";

import { useEffect, useState } from "react";
import { useMe, useReviewQueue } from "@/lib/api/queries";
import { useRouter } from "next/navigation";
import {
  CommandDialog,
  CommandEmpty,
  CommandGroup,
  CommandInput,
  CommandItem,
  CommandList,
} from "@/components/ui/command";

const COMMANDS = [
  { label: "Overview", href: "/dashboard", group: "Navigate" },
  { label: "Review Queue", href: "/dashboard/review", group: "Navigate" },
  { label: "Tickets", href: "/dashboard/tickets", group: "Navigate" },
  { label: "Customers", href: "/dashboard/customers", group: "Navigate" },
  {
    label: "Shadow report",
    href: "/dashboard/shadow-report",
    group: "Navigate",
  },
  { label: "Test a ticket", href: "/dashboard/playground", group: "Navigate" },
  { label: "Knowledge Base", href: "/dashboard/knowledge", group: "Navigate" },
  { label: "Analytics", href: "/dashboard/analytics", group: "Navigate" },
  { label: "Regression Evals", href: "/dashboard/evals", group: "Navigate" },
  {
    label: "Automation Rules",
    href: "/dashboard/automation",
    group: "Configure",
  },
  { label: "Channels", href: "/dashboard/channels", group: "Configure" },
  {
    label: "Data connectors",
    href: "/dashboard/connectors",
    group: "Configure",
  },
  {
    label: "Workspace Settings",
    href: "/dashboard/settings",
    group: "Configure",
  },
];

export function CommandMenu({
  open,
  onOpenChange,
  onTest,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  onTest?: () => void;
}) {
  const router = useRouter();
  const queue = useReviewQueue();
  const { data: me } = useMe();
  const [recent, setRecent] = useState<string[]>([]);
  const [recentTenant, setRecentTenant] = useState<string | null>(null);

  useEffect(() => {
    if (!open || !me?.tenant_id) return;
    try {
      const saved = JSON.parse(
        localStorage.getItem(`triax-recent-tickets:${me.tenant_id}`) || "[]",
      );
      // Refresh the recent list when the palette opens.
      // eslint-disable-next-line react-hooks/set-state-in-effect
      setRecent(
        Array.isArray(saved)
          ? saved
              .filter((item): item is string => typeof item === "string")
              .slice(0, 5)
          : [],
      );
      setRecentTenant(me.tenant_id);
    } catch {
      setRecent([]);
      setRecentTenant(me.tenant_id);
    }
  }, [open, me?.tenant_id]);

  useEffect(() => {
    function onKeyDown(e: KeyboardEvent) {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        onOpenChange(!open);
      }
    }
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [open, onOpenChange]);

  function go(href: string) {
    onOpenChange(false);
    if (href === "/dashboard/playground" && onTest) onTest();
    else router.push(href);
  }

  return (
    <CommandDialog open={open} onOpenChange={onOpenChange}>
      <CommandInput placeholder="Jump to a page..." />
      <CommandList>
        <CommandEmpty>No results found.</CommandEmpty>
        <CommandGroup heading="Go to">
          {COMMANDS.filter((cmd) => cmd.href !== "/dashboard/playground").map(
            (cmd) => {
              return (
                <CommandItem key={cmd.href} onSelect={() => go(cmd.href)}>
                  <span>{cmd.label}</span>
                </CommandItem>
              );
            },
          )}
        </CommandGroup>
        <CommandGroup heading="Actions">
          <CommandItem onSelect={() => go("/dashboard/playground")}>
            Test a ticket
          </CommandItem>
          <CommandItem onSelect={() => go("/dashboard/knowledge")}>
            Upload document
          </CommandItem>
          {queue.data?.items.length ? (
            <CommandItem
              onSelect={() => {
                const oldest = [...queue.data.items].sort(
                  (a, b) => Date.parse(a.created_at) - Date.parse(b.created_at),
                )[0];
                go(
                  `/dashboard/review?ticket=${encodeURIComponent(oldest.ticket_id)}`,
                );
              }}
            >
              Open oldest waiting reply
            </CommandItem>
          ) : null}
        </CommandGroup>
        {recentTenant === me?.tenant_id && recent.length > 0 && (
          <CommandGroup heading="Recent tickets">
            {recent.map((id) => (
              <CommandItem
                key={id}
                onSelect={() =>
                  go(`/dashboard/tickets/${encodeURIComponent(id)}`)
                }
              >
                {id}
              </CommandItem>
            ))}
          </CommandGroup>
        )}
      </CommandList>
    </CommandDialog>
  );
}
