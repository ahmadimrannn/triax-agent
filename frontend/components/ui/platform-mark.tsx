import Image from "next/image";
import { Database, Plug, Webhook } from "lucide-react";

const marks: Record<string, { label: string; asset?: string }> = {
  gmail: { label: "Gmail", asset: "/brands/gmail.ico" },
  google: { label: "Google", asset: "/brands/google.svg" },
  shopify: { label: "Shopify", asset: "/brands/shopify.svg" },
  stripe: { label: "Stripe", asset: "/brands/stripe.svg" },
  hubspot: { label: "HubSpot", asset: "/brands/hubspot.svg" },
  slack: { label: "Slack", asset: "/brands/slack.svg" },
  ship24: { label: "Ship24", asset: "/brands/ship24.svg" },
  rest: { label: "REST" },
  sql: { label: "SQL" },
  webhook: { label: "Webhook" },
};

/** Local Simple Icons assets are decorative beside their visible provider names. */
export function PlatformMark({
  provider,
  size = 20,
}: {
  provider: string;
  size?: number;
}) {
  const item = marks[provider.toLowerCase()];
  if (provider.toLowerCase() === "ship24")
    return (
      <span className="inline-flex shrink-0 items-center rounded bg-white px-1">
        <Image
          src="/brands/ship24.svg"
          alt=""
          width={Math.round(size * 2.5)}
          height={size}
          className="object-contain"
        />
      </span>
    );
  if (item?.asset)
    return (
      <Image
        src={item.asset}
        alt=""
        width={size}
        height={size}
        unoptimized={item.asset.endsWith(".ico")}
        className="shrink-0 object-contain"
      />
    );
  const Icon =
    provider.toLowerCase() === "sql"
      ? Database
      : provider.toLowerCase() === "webhook"
        ? Webhook
        : Plug;
  return (
    <Icon
      width={size}
      height={size}
      className="shrink-0 text-muted-foreground"
      aria-hidden="true"
    />
  );
}
