import Link from "next/link";
import { ShieldCheck } from "lucide-react";

export function MarketingFooter() {
  return (
    <footer className="border-t bg-brand-secondary text-brand-secondary-foreground">
      <div className="mx-auto grid max-w-6xl grid-cols-1 gap-8 px-6 py-12 md:grid-cols-4">
        <div className="space-y-3">
          <div className="flex items-center gap-2">
            <span className="flex size-7 items-center justify-center rounded-md bg-primary text-primary-foreground">
              <ShieldCheck className="size-4" aria-hidden="true" />
            </span>
            <span className="font-heading text-xl">Triax</span>
          </div>
          <p className="text-xs leading-relaxed opacity-75">
            Confidence-gated AI customer support. Accurate replies when verified, human review when not.
          </p>
        </div>

        <div className="space-y-2 text-xs">
          <h3 className="font-semibold uppercase tracking-wider opacity-70">Product</h3>
          <ul className="space-y-1.5 opacity-85">
            <li><Link href="/#features" className="hover:underline">Features</Link></li>
            <li><Link href="/#how-it-works" className="hover:underline">How it works</Link></li>
            <li><Link href="/pricing" className="hover:underline">Pricing</Link></li>
          </ul>
        </div>

        <div className="space-y-2 text-xs">
          <h3 className="font-semibold uppercase tracking-wider opacity-70">Trust</h3>
          <ul className="space-y-1.5 opacity-85">
            <li><Link href="/security" className="hover:underline">Security &amp; isolation</Link></li>
            <li><Link href="/sign-in" className="hover:underline">Sign in</Link></li>
            <li><Link href="/sign-up" className="hover:underline">Start a pilot</Link></li>
          </ul>
        </div>

        <div className="space-y-2 text-xs">
          <h3 className="font-semibold uppercase tracking-wider opacity-70">Legal</h3>
          <ul className="space-y-1.5 opacity-85">
            <li><Link href="/privacy" className="hover:underline">Privacy Policy</Link></li>
            <li><Link href="/terms" className="hover:underline">Terms of Service</Link></li>
          </ul>
        </div>
      </div>

      <div className="border-t border-white/10 px-6 py-5 text-center text-xs opacity-65">
        © 2026 Triax Agent. All rights reserved.
      </div>
    </footer>
  );
}
