"use client";

import { useEffect } from "react";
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
  { label: "Shadow report", href: "/dashboard/shadow-report", group: "Navigate" },
  { label: "Test a ticket", href: "/dashboard/playground", group: "Navigate" },
  { label: "Knowledge Base", href: "/dashboard/knowledge", group: "Navigate" },
  { label: "Analytics", href: "/dashboard/analytics", group: "Navigate" },
  { label: "Regression Evals", href: "/dashboard/evals", group: "Navigate" },
  { label: "Automation Rules", href: "/dashboard/automation", group: "Configure" },
  { label: "Channels", href: "/dashboard/channels", group: "Configure" },
  { label: "Data connectors", href: "/dashboard/connectors", group: "Configure" },
  { label: "Workspace Settings", href: "/dashboard/settings", group: "Configure" },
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
        <CommandGroup heading="Pages">
          {COMMANDS.map((cmd) => {
            return (
              <CommandItem key={cmd.href} onSelect={() => go(cmd.href)}>
                <span>{cmd.label}</span>
              </CommandItem>
            );
          })}
        </CommandGroup>
      </CommandList>
    </CommandDialog>
  );
}
