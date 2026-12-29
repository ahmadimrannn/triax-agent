import { Suspense } from "react";
import { redirect } from "next/navigation";
import { connection } from "next/server";
import { AppSidebar } from "@/components/dashboard/app-sidebar";
import { Topbar } from "@/components/dashboard/topbar";
import { SidebarInset, SidebarProvider } from "@/components/ui/sidebar";
import { auth } from "@/lib/auth/server";
import DashboardLoading from "./loading";

async function DashboardShellServer({ children }: { children: React.ReactNode }) {
  // Neon Auth reads request cookies and must run after a request exists.
  await connection();
  const session = await auth.getSession();
  const user = session?.data?.user;

  if (!user) {
    redirect("/sign-in");
  }

  return (
    <SidebarProvider>
      <AppSidebar userEmail={user.email} />
      <SidebarInset>
        <Topbar />
        <main id="main-content" className="flex-1 p-4 md:p-6">
          <div className="mx-auto w-full max-w-7xl">{children}</div>
        </main>
      </SidebarInset>
    </SidebarProvider>
  );
}

export default function DashboardLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return (
    <Suspense fallback={<div className="p-6"><DashboardLoading /></div>}>
      <DashboardShellServer>{children}</DashboardShellServer>
    </Suspense>
  );
}
