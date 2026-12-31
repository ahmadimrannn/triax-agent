import type { Metadata } from "next";
import Link from "next/link";
import { ThemeToggle } from "@/components/marketing/theme-toggle";
import { Mockup } from "@/components/marketing/site";
import { AppTransition } from "@/components/app-transition";
import "@/components/marketing/marketing.css";
import "@/components/marketing/auth-legal.css";
export const metadata: Metadata = { robots: { index: false, follow: false } };
export default function AuthLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return (
    <div className="marketing auth-shell">
      <main id="main-content" className="auth-main">
        <header className="auth-header">
          <Link href="/" className="m-wordmark">
            triax
          </Link>
          <ThemeToggle />
        </header>
        <div className="auth-form-wrap">
          <div className="auth-content">
            <AppTransition>{children}</AppTransition>
          </div>
        </div>
      </main>
      <aside className="auth-aside">
        <div>
          <h2>Support replies that show their work.</h2>
          <Mockup type="review" />
        </div>
      </aside>
    </div>
  );
}
