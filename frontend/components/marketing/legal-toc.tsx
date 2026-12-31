"use client";
import { useEffect, useState } from "react";
export type LegalSection = { id: string; title: string; number: number };
export function LegalToc({ sections }: { sections: LegalSection[] }) {
  const [active, setActive] = useState(sections[0]?.id || "");
  useEffect(() => {
    if (!("IntersectionObserver" in window)) return;
    const visible = new Set<string>();
    const observer = new IntersectionObserver(
      (entries) => {
        entries.forEach((entry) =>
          entry.isIntersecting
            ? visible.add(entry.target.id)
            : visible.delete(entry.target.id),
        );
        const first = sections.find((section) => visible.has(section.id));
        if (first) setActive(first.id);
      },
      { rootMargin: "-96px 0px -65% 0px" },
    );
    sections.forEach((section) => {
      const element = document.getElementById(section.id);
      if (element) observer.observe(element);
    });
    return () => observer.disconnect();
  }, [sections]);
  const links = sections.map((section) => (
    <a
      href={`#${section.id}`}
      key={section.id}
      aria-current={active === section.id ? "location" : undefined}
    >
      {section.number}. {section.title}
    </a>
  ));
  return (
    <nav className="legal-toc" aria-label="On this page">
      <div className="legal-toc-desktop">{links}</div>
      <details className="legal-toc-mobile">
        <summary>On this page</summary>
        <div>{links}</div>
      </details>
    </nav>
  );
}
