"use client";

import Link from "next/link";
import { useState } from "react";
import { ShieldCheck } from "lucide-react";
import { Button } from "@/components/ui/button";
import {
  MobileNav,
  MobileNavHeader,
  MobileNavMenu,
  MobileNavToggle,
  Navbar,
  NavbarButton,
  NavBody,
  NavItems,
} from "@/components/ui/resizable-navbar";

const NAV_LINKS = [
  { name: "Features", link: "/#features" },
  { name: "How it works", link: "/#how-it-works" },
  { name: "Security", link: "/security" },
  { name: "Pricing", link: "/pricing" },
];

export function MarketingNavbar() {
  const [mobileOpen, setMobileOpen] = useState(false);

  return (
    <Navbar className="top-2">
      <NavBody>
        <Link href="/" className="relative z-20 flex items-center gap-2 px-2 py-1 text-foreground">
          <span className="flex size-7 items-center justify-center rounded-md bg-primary text-primary-foreground">
            <ShieldCheck className="size-4" aria-hidden="true" />
          </span>
          <span className="font-heading text-xl tracking-tight">Triax</span>
        </Link>

        <NavItems items={NAV_LINKS} />

        <div className="relative z-20 flex items-center gap-2">
          <NavbarButton href="/sign-in" variant="secondary">
            Sign in
          </NavbarButton>
          <Button size="sm" render={<Link href="/sign-up" />}>
            Start a pilot
          </Button>
        </div>
      </NavBody>

      <MobileNav>
        <MobileNavHeader>
          <Link href="/" className="flex items-center gap-2 text-foreground">
            <span className="flex size-7 items-center justify-center rounded-md bg-primary text-primary-foreground">
              <ShieldCheck className="size-4" aria-hidden="true" />
            </span>
            <span className="font-heading text-xl">Triax</span>
          </Link>
          <MobileNavToggle isOpen={mobileOpen} onClick={() => setMobileOpen(!mobileOpen)} />
        </MobileNavHeader>

        <MobileNavMenu isOpen={mobileOpen} onClose={() => setMobileOpen(false)}>
          <div className="flex w-full flex-col gap-3">
            {NAV_LINKS.map((item) => (
              <Link
                key={item.link}
                href={item.link}
                onClick={() => setMobileOpen(false)}
                className="text-sm font-medium text-foreground"
              >
                {item.name}
              </Link>
            ))}
            <div className="flex flex-col gap-2 pt-2">
              <Button variant="outline" render={<Link href="/sign-in" />} className="w-full">
                Sign in
              </Button>
              <Button render={<Link href="/sign-up" />} className="w-full">
                Start a pilot
              </Button>
            </div>
          </div>
        </MobileNavMenu>
      </MobileNav>
    </Navbar>
  );
}
