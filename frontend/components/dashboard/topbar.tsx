"use client";

import { useState } from "react";
import { usePathname } from "next/navigation";
import { Search } from "lucide-react";
import { Badge } from "@/components/ui/badge";
import {
  Breadcrumb,
  BreadcrumbItem,
  BreadcrumbLink,
  BreadcrumbList,
  BreadcrumbPage,
  BreadcrumbSeparator,
} from "@/components/ui/breadcrumb";
import { Button } from "@/components/ui/button";
import { Kbd } from "@/components/ui/kbd";
import { Separator } from "@/components/ui/separator";
import { SidebarTrigger } from "@/components/ui/sidebar";
import { useMe } from "@/lib/api/queries";
import { CommandMenu } from "./command-menu";

const LABELS: Record<string, string> = {
  dashboard: "Overview",
  review: "Review Queue",
  tickets: "Tickets",
  customers: "Customers",
  playground: "Playground",
  knowledge: "Knowledge Base",
  analytics: "Analytics",
  evals: "Evals",
  "shadow-report": "Shadow Report",
  automation: "Automation Rules",
  channels: "Channels",
  connectors: "Data connectors",
  settings: "Settings",
  integrations: "Integrations",
  team: "Team",
  account: "Account",
};

export function Topbar() {
  const pathname = usePathname();
  const [cmdOpen, setCmdOpen] = useState(false);
  const { data: me } = useMe();

  const segments = pathname.split("/").filter(Boolean);
  const last = segments[segments.length - 1] || "dashboard";
  const parent = segments[segments.length - 2];
  const detailLabel = parent === "tickets" ? "Ticket" : parent === "customers" ? "Customer" : null;
  const pageTitle = LABELS[last] ?? (detailLabel && last.length > 12 ? `${detailLabel} ${last.slice(0, 8)}` : last);

  return (
    <>
      <header className="sticky top-0 z-20 flex h-14 shrink-0 items-center justify-between gap-2 border-b bg-background/95 px-4 backdrop-blur-sm">
        <div className="flex items-center gap-2">
          <SidebarTrigger className="-ml-1" aria-label="Toggle sidebar" />
          <Separator orientation="vertical" className="mr-2 h-4" />
          <Breadcrumb>
            <BreadcrumbList>
              <BreadcrumbItem className="hidden sm:inline-flex">
                <BreadcrumbLink href="/dashboard">Triax</BreadcrumbLink>
              </BreadcrumbItem>
              <BreadcrumbSeparator className="hidden sm:inline-flex" />
              <BreadcrumbItem>
                <BreadcrumbPage>{pageTitle}</BreadcrumbPage>
              </BreadcrumbItem>
            </BreadcrumbList>
          </Breadcrumb>
        </div>

        <div className="flex items-center gap-2">
          {me?.tenant_name && (
            <Badge variant="secondary" className="hidden sm:inline-flex">
              {me.tenant_name}
            </Badge>
          )}
          <Button
            variant="outline"
            size="sm"
            onClick={() => setCmdOpen(true)}
            className="gap-2 text-muted-foreground"
            aria-label="Open command menu"
          >
            <Search className="size-3.5" aria-hidden="true" />
            <span className="hidden md:inline">Jump to...</span>
            <Kbd className="hidden sm:inline-flex">⌘K</Kbd>
          </Button>
        </div>
      </header>
      <CommandMenu open={cmdOpen} onOpenChange={setCmdOpen} />
    </>
  );
}
