import Image from "next/image";
import Link from "next/link";
export function MarketingFooter() {
  return (
    <footer className="m-footer-landscape">
      <div className="m-footer-photo" aria-hidden="true">
        <Image
          src="/marketing-forest.webp"
          alt=""
          fill
          sizes="100vw"
          quality={75}
        />
      </div>
      <div className="m-container m-footer">
        <div className="m-footer-main">
          <div>
            <Link className="m-wordmark" href="/">
              triax
            </Link>
            <p>Support replies that show their work.</p>
          </div>
          <div>
            <span>Product</span>
            <Link href="/product">Product</Link>
            <Link href="/integrations">Integrations</Link>
            <Link href="/security">Security</Link>
            <Link href="/pricing">Pricing</Link>
          </div>
          <div>
            <span>Company</span>
            <Link href="/sign-in">Sign in</Link>
            <Link href="/privacy">Privacy</Link>
            <Link href="/terms">Terms</Link>
          </div>
        </div>
        <div className="m-footer-wordmark" aria-hidden="true">
          triax
        </div>
        <div className="m-footer-bottom">
          <span>© 2026 Triax</span>
          <span>
            Gmail, Slack, Shopify, Stripe, HubSpot and Ship24 are trademarks of
            their respective owners.
          </span>
        </div>
      </div>
    </footer>
  );
}
