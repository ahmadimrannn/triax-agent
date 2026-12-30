import { AppTransition } from "@/components/app-transition";
import { MarketingFooter } from "@/components/marketing/marketing-footer";
import { MarketingNavbar } from "@/components/marketing/marketing-navbar";

export default function MarketingLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return (
    <div className="marketing-shell flex min-h-screen flex-col bg-background text-foreground">
      <MarketingNavbar />
      <main id="main-content" className="flex-1">
        <AppTransition>{children}</AppTransition>
      </main>
      <MarketingFooter />
    </div>
  );
}
