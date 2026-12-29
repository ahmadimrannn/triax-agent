import Link from "next/link";

export function MarketingFooter() {
  return <footer className="border-t bg-background">
    <div className="mx-auto grid max-w-6xl gap-10 px-5 py-14 sm:px-8 md:grid-cols-4">
      <div className="md:col-span-2"><Link href="/" className="text-xl font-semibold tracking-tight">triax<span className="text-sky-600">.</span></Link><p className="mt-4 max-w-xs text-sm leading-6 text-muted-foreground">Thoughtful support starts with better context.</p></div>
      <div className="space-y-3 text-sm"><p className="text-xs font-medium uppercase tracking-wider text-muted-foreground">Explore</p><p><Link href="/product">Product</Link></p><p><Link href="/integrations">Integrations</Link></p><p><Link href="/security">Security</Link></p><p><Link href="/pricing">Pricing</Link></p></div>
      <div className="space-y-3 text-sm"><p className="text-xs font-medium uppercase tracking-wider text-muted-foreground">Account &amp; legal</p><p><Link href="/sign-in">Sign in</Link></p><p><Link href="/privacy">Privacy</Link></p><p><Link href="/terms">Terms</Link></p></div>
    </div>
    <div className="mx-auto flex max-w-6xl flex-wrap justify-between gap-3 border-t px-5 py-5 text-xs text-muted-foreground sm:px-8"><span>© Triax</span><span>Copyright 2023 Slack Technologies, LLC.</span></div>
  </footer>;
}
