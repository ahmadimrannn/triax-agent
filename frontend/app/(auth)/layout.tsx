import { AppTransition } from "@/components/app-transition";
import Link from "next/link";
import { ShieldCheck } from "lucide-react";

export default function AuthLayout({ children }: { children: React.ReactNode }) {
  return (
    <div className="auth-shell flex min-h-screen flex-col items-center justify-center bg-muted/30 p-4">
      <Link href="/" className="mb-6 flex items-center gap-2 text-foreground">
        <span className="flex size-8 items-center justify-center rounded-lg bg-primary text-primary-foreground">
          <ShieldCheck className="size-4" aria-hidden="true" />
        </span>
        <span className="font-heading text-2xl tracking-tight">Triax</span>
      </Link>
      <main id="main-content" className="w-full max-w-md">
        <AppTransition>{children}</AppTransition>
      </main>
    </div>
  );
}
