import type { Viewport } from "next";
import { MarketingFooter } from "@/components/marketing/marketing-footer";
import { MarketingNavbar } from "@/components/marketing/marketing-navbar";
import { AppTransition } from "@/components/app-transition";
import "@/components/marketing/marketing.css";
export const viewport: Viewport = {
  themeColor: [
    { media: "(prefers-color-scheme: light)", color: "#FAFAF9" },
    { media: "(prefers-color-scheme: dark)", color: "#0A0A0A" },
  ],
};
export default function MarketingLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return (
    <div className="marketing">
      <MarketingNavbar />
      <main id="main-content">
        <AppTransition>{children}</AppTransition>
      </main>
      <MarketingFooter />
    </div>
  );
}
