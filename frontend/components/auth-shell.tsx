"use client";

import Link from "next/link";
import { Sparkle } from "@phosphor-icons/react";
import DotGrid from "@/components/DotGrid";
import { BorderBeam } from "@/components/ui/border-beam";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";

export function AuthShell({
  title,
  description,
  children,
}: {
  title: string;
  description: string;
  children: React.ReactNode;
}) {
  return (
    <div className="relative min-h-screen flex items-center justify-center bg-gradient-to-br from-sky-50/80 via-white to-amber-50/40 p-4 overflow-hidden">
      <div className="pointer-events-none fixed inset-0 opacity-40">
        <DotGrid dotSize={3} gap={26} baseColor="#cbd5e1" activeColor="#0284c7" proximity={100} />
      </div>

      <Card className="relative z-10 w-full max-w-md border-slate-200/90 shadow-sm bg-white/95 backdrop-blur-sm overflow-hidden">
        <BorderBeam size={180} duration={12} colorFrom="#0ea5e9" colorTo="#f59e0b" />
        <CardHeader className="space-y-2 text-center">
          <Link href="/" className="inline-flex items-center justify-center gap-2 text-slate-900 mb-1">
            <Sparkle size={22} weight="duotone" className="text-sky-600" />
            <span className="font-heading text-2xl">Triax</span>
          </Link>
          <CardTitle className="font-heading text-3xl text-slate-900">{title}</CardTitle>
          <CardDescription className="text-slate-500">{description}</CardDescription>
        </CardHeader>
        <CardContent>{children}</CardContent>
      </Card>
    </div>
  );
}
