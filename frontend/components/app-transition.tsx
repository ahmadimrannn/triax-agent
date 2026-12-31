"use client";

import { usePathname } from "next/navigation";
import type { ReactNode } from "react";

export function AppTransition({ children }: { children: ReactNode }) {
  const pathname = usePathname();
  return (
    <div key={pathname} className="app-page-transition">
      {children}
    </div>
  );
}
