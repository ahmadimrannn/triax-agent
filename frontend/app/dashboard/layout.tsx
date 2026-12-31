import { Suspense } from "react";
import { redirect } from "next/navigation";
import { DashboardContent } from "@/components/dashboard/dashboard-content";
import { Topbar } from "@/components/dashboard/topbar";
import { auth } from "@/lib/auth/server";
import DashboardLoading from "./loading";

async function DashboardShellServer({
  children,
}: {
  children: React.ReactNode;
}) {
  const session = await auth.getSession();
  const user = session?.data?.user;

  if (!user) {
    redirect("/sign-in");
  }

  return (
    <div className="dashboard-shell">
      <Topbar userEmail={user.email} userImage={user.image} />
      <main id="main-content" className="dashboard-main">
        <DashboardContent>{children}</DashboardContent>
      </main>
    </div>
  );
}

export default function DashboardLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return (
    <Suspense
      fallback={
        <div className="p-6">
          <DashboardLoading />
        </div>
      }
    >
      <DashboardShellServer>{children}</DashboardShellServer>
    </Suspense>
  );
}
