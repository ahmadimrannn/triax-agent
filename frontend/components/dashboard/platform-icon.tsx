/* eslint-disable @next/next/no-img-element -- Tiny local brand asset; no remote request or optimization needed. */
import { faSlack } from "@fortawesome/free-brands-svg-icons/faSlack";
import { siGmail, siHubspot, siShopify, siStripe } from "simple-icons";
import { Webhook } from "lucide-react";

type Platform =
  "shopify" | "stripe" | "hubspot" | "ship24" | "gmail" | "slack" | "webhook";
const simpleIcons = {
  shopify: siShopify,
  stripe: siStripe,
  hubspot: siHubspot,
  gmail: siGmail,
};

/** Decorative platform marks; adjacent text supplies the accessible name. */
export function PlatformIcon({ platform }: { platform: string }) {
  const name = platform.toLowerCase() as Platform;
  const icon = Object.hasOwn(simpleIcons, name)
    ? simpleIcons[name as keyof typeof simpleIcons]
    : null;
  return (
    <span className="platform-icon" data-platform={name} aria-hidden="true">
      {icon ? (
        <svg viewBox="0 0 24 24" width="21" height="21" focusable="false">
          <path d={icon.path} />
        </svg>
      ) : name === "slack" ? (
        <svg
          viewBox={`0 0 ${faSlack.icon[0]} ${faSlack.icon[1]}`}
          width="21"
          height="21"
          focusable="false"
        >
          <path d={faSlack.icon[4] as string} />
        </svg>
      ) : name === "ship24" ? (
        /* The small local brand asset needs no image optimization. */ <img
          src="/platforms/ship24.png"
          alt=""
          width={24}
          height={24}
        />
      ) : (
        <Webhook focusable="false" />
      )}
    </span>
  );
}
