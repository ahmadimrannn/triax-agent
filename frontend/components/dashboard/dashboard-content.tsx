"use client";

import { usePathname } from "next/navigation";
import type { ReactNode } from "react";

export function DashboardContent({ children }: { children: ReactNode }) {
  const pathname = usePathname();
  return (
    <div className="dashboard-content">
      <div key={pathname} className="dashboard-page-transition">
        {children}
      </div>
    </div>
  );
}
