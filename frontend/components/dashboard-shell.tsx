"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { Books, ChartBar, SignOut, Sliders, Sparkle, Tray, WarningCircle } from "@phosphor-icons/react";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { Separator } from "@/components/ui/separator";
import { api } from "@/lib/api";
import { authClient } from "@/lib/auth/client";

const NAV_ITEMS = [
  { href: "/dashboard", label: "Review Queue", icon: Tray },
  { href: "/dashboard/knowledge-base", label: "Knowledge Base", icon: Books },
  { href: "/dashboard/config", label: "Config & Evals", icon: Sliders },
  { href: "/dashboard/usage", label: "Usage & Billing", icon: ChartBar },
];

export function DashboardShell({ children }: { children: React.ReactNode }) {
  const pathname = usePathname();
  const router = useRouter();
  const { data: session, isPending } = authClient.useSession();
  const [admin, setAdmin] = useState<{ email: string; name: string; tenant_name: string } | null>(null);
  const [backendError, setBackendError] = useState<string | null>(null);

  useEffect(() => {
    if (isPending) return;
    if (!session?.user) {
      router.replace("/sign-in");
      return;
    }
    setBackendError(null);
    api
      .me()
      .then(setAdmin)
      .catch((err) => {
        setBackendError(err?.message || "Could not connect to backend API.");
      });
  }, [session, isPending, router]);

  async function handleLogout() {
    await authClient.signOut();
    router.push("/sign-in");
  }

  if (isPending || !session?.user) {
    return (
      <div className="min-h-screen flex items-center justify-center bg-slate-50 text-sm text-slate-500">
        Verifying session...
      </div>
    );
  }

  return (
    <div className="min-h-screen flex flex-col md:flex-row bg-slate-50/60">
      <aside className="w-full md:w-64 bg-white border-b md:border-b-0 md:border-r border-slate-200 p-4 flex flex-col justify-between">
        <div>
          <div className="flex items-center justify-between md:justify-start gap-2 px-2 py-1">
            <Link href="/" className="flex items-center gap-2 text-slate-900">
              <Sparkle size={20} weight="duotone" className="text-sky-600" />
              <span className="font-heading text-xl tracking-tight">Triax</span>
            </Link>
            <div className="flex items-center gap-2">
              {admin && (
                <Badge variant="secondary" className="bg-sky-50 text-sky-700 border-sky-200">
                  {admin.tenant_name || "Tenant"}
                </Badge>
              )}
              <Button variant="ghost" size="sm" onClick={handleLogout} className="md:hidden text-slate-600">
                <SignOut size={18} />
              </Button>
            </div>
          </div>
          <Separator className="my-3" />
          <nav className="flex md:flex-col gap-1 overflow-x-auto pb-1 md:pb-0">
            {NAV_ITEMS.map((item) => {
              const Icon = item.icon;
              const active = pathname === item.href;
              return (
                <Link key={item.href} href={item.href}>
                  <Button
                    variant={active ? "secondary" : "ghost"}
                    className={`w-full justify-start gap-2.5 whitespace-nowrap ${
                      active ? "bg-sky-50 text-sky-800 hover:bg-sky-100" : "text-slate-600"
                    }`}
                  >
                    <Icon size={18} weight={active ? "duotone" : "regular"} />
                    {item.label}
                  </Button>
                </Link>
              );
            })}
          </nav>
        </div>

        <div className="hidden md:block pt-4 border-t border-slate-100">
          <div className="px-2 pb-2 text-xs text-slate-500 truncate">
            {admin?.email || session.user.email}
          </div>
          <Button variant="ghost" onClick={handleLogout} className="w-full justify-start gap-2 text-slate-600">
            <SignOut size={18} />
            Sign out
          </Button>
        </div>
      </aside>

      <main className="flex-1 p-4 md:p-8 max-w-6xl w-full mx-auto">
        {backendError && (
          <Alert variant="destructive" className="mb-4 bg-white">
            <AlertDescription className="flex items-center gap-2">
              <WarningCircle size={18} />
              <span>Backend API error: {backendError}</span>
            </AlertDescription>
          </Alert>
        )}
        {children}
      </main>
    </div>
  );
}
