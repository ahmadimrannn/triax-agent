"use client";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useState } from "react";
import { useTheme } from "next-themes";
import { Menu, Moon, Sun } from "lucide-react";
import {
  Sheet,
  SheetContent,
  SheetTitle,
  SheetTrigger,
} from "@/components/ui/sheet";
const links = [
  ["Product", "/product"],
  ["Integrations", "/integrations"],
  ["Security", "/security"],
  ["Pricing", "/pricing"],
];
export function MarketingNavbar() {
  const pathname = usePathname();
  const { resolvedTheme, setTheme } = useTheme();
  const [scrolled, setScrolled] = useState(false);
  const [menuOpen, setMenuOpen] = useState(false);
  useEffect(() => {
    const onScroll = () => setScrolled(window.scrollY > 8);
    onScroll();
    window.addEventListener("scroll", onScroll);
    return () => window.removeEventListener("scroll", onScroll);
  }, []);
  useEffect(() => {
    if (!resolvedTheme) return;
    const root = document.querySelector<HTMLElement>(".marketing");
    if (!root) return;
    const color = getComputedStyle(root)
      .getPropertyValue(`--m-palette-${resolvedTheme}-bg`)
      .trim();
    const tags = Array.from(
      document.querySelectorAll<HTMLMetaElement>('meta[name="theme-color"]'),
    );
    const previous = tags.map((tag) => tag.content);
    tags.forEach((tag) => {
      tag.content = color;
    });
    return () =>
      tags.forEach((tag, index) => {
        tag.content = previous[index];
      });
  }, [resolvedTheme]);
  const nav = links.map(([label, url]) => (
    <Link
      key={url}
      href={url}
      aria-current={pathname === url ? "page" : undefined}
    >
      {label}
    </Link>
  ));
  return (
    <header className={`m-header ${scrolled ? "is-scrolled" : ""}`}>
      <Link href="/" className="m-wordmark">
        triax
      </Link>
      <nav className="m-desktop-nav" aria-label="Main navigation">
        {nav}
      </nav>
      <div className="m-header-actions">
        <button
          className="m-theme"
          aria-label="Toggle theme"
          onClick={() => setTheme(resolvedTheme === "dark" ? "light" : "dark")}
        >
          <Sun className="m-sun" size={17} />
          <Moon className="m-moon" size={17} />
        </button>
        <Link className="m-signin" href="/sign-in">
          Sign in
        </Link>
        <Link className="m-button m-header-cta" href="/sign-up">
          Get started
        </Link>
        <Sheet open={menuOpen} onOpenChange={setMenuOpen}>
          <SheetTrigger className="m-menu" aria-label="Open menu">
            <Menu size={20} />
          </SheetTrigger>
          <SheetContent className="m-sheet">
            <SheetTitle className="m-sheet-title">Menu</SheetTitle>
            <nav aria-label="Mobile navigation">
              {links.map(([label, url]) => (
                <Link
                  key={url}
                  href={url}
                  aria-current={pathname === url ? "page" : undefined}
                  onClick={() => setMenuOpen(false)}
                >
                  {label}
                </Link>
              ))}
            </nav>
            <div className="m-sheet-actions">
              <Link
                href="/sign-in"
                className="m-button m-outline"
                onClick={() => setMenuOpen(false)}
              >
                Sign in
              </Link>
              <Link
                href="/sign-up"
                className="m-button"
                onClick={() => setMenuOpen(false)}
              >
                Get started
              </Link>
            </div>
          </SheetContent>
        </Sheet>
      </div>
    </header>
  );
}
