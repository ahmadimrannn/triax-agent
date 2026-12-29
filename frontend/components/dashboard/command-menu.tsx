"use client";

import { useEffect } from "react";
import { useRouter } from "next/navigation";
import {
  BarChart3,
  BookOpen,
  CheckCircle2,
  FlaskConical,
  Inbox,
  LayoutDashboard,
  Plug,
  Settings,
  Sliders,
  Ticket,
  Users,
} from "lucide-react";
import {
  CommandDialog,
  CommandEmpty,
  CommandGroup,
  CommandInput,
  CommandItem,
  CommandList,
} from "@/components/ui/command";

const COMMANDS = [
  { label: "Overview", href: "/dashboard", icon: LayoutDashboard, group: "Navigate" },
  { label: "Review Queue", href: "/dashboard/review", icon: Inbox, group: "Navigate" },
  { label: "Tickets", href: "/dashboard/tickets", icon: Ticket, group: "Navigate" },
  { label: "Customers", href: "/dashboard/customers", icon: Users, group: "Navigate" },
  { label: "Playground — Test a ticket", href: "/dashboard/playground", icon: FlaskConical, group: "Navigate" },
  { label: "Knowledge Base", href: "/dashboard/knowledge", icon: BookOpen, group: "Navigate" },
  { label: "Analytics", href: "/dashboard/analytics", icon: BarChart3, group: "Navigate" },
  { label: "Regression Evals", href: "/dashboard/evals", icon: CheckCircle2, group: "Navigate" },
  { label: "Shadow Report", href: "/dashboard/shadow-report", icon: BarChart3, group: "Navigate" },
  { label: "Automation Rules", href: "/dashboard/automation", icon: Sliders, group: "Configure" },
  { label: "Channels", href: "/dashboard/channels", icon: Plug, group: "Configure" },
  { label: "Data connectors", href: "/dashboard/connectors", icon: Plug, group: "Configure" },
  { label: "Workspace Settings", href: "/dashboard/settings", icon: Settings, group: "Configure" },
  { label: "Team", href: "/dashboard/settings/team", icon: Users, group: "Configure" },
  { label: "Account", href: "/dashboard/settings/account", icon: Settings, group: "Configure" },
  { label: "Integration Settings", href: "/dashboard/settings/integrations", icon: Plug, group: "Configure" },
];

export function CommandMenu({
  open,
  onOpenChange,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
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
    router.push(href);
  }

  return (
    <CommandDialog open={open} onOpenChange={onOpenChange}>
      <CommandInput placeholder="Jump to a page..." />
      <CommandList>
        <CommandEmpty>No results found.</CommandEmpty>
        <CommandGroup heading="Pages">
          {COMMANDS.map((cmd) => {
            const Icon = cmd.icon;
            return (
              <CommandItem key={cmd.href} onSelect={() => go(cmd.href)}>
                <Icon className="mr-2 size-4" aria-hidden="true" />
                <span>{cmd.label}</span>
              </CommandItem>
            );
          })}
        </CommandGroup>
      </CommandList>
    </CommandDialog>
  );
}
