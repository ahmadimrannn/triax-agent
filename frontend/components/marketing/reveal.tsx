"use client";
import { useEffect, useRef } from "react";

export function Reveal({ children }: { children: React.ReactNode }) {
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const container = ref.current;
    if (
      !container ||
      !("IntersectionObserver" in window) ||
      window.matchMedia("(prefers-reduced-motion: reduce)").matches
    )
      return;
    const targets = Array.from(container.children) as HTMLElement[];
    const observer = new IntersectionObserver(
      (entries) => {
        for (const entry of entries)
          if (entry.isIntersecting) {
            entry.target.classList.remove("m-reveal-pending");
            observer.unobserve(entry.target);
          }
      },
      { threshold: 0.05 },
    );
    targets.forEach((target, index) => {
      target.style.setProperty("--m-reveal-delay", `${index * 60}ms`);
      if (target.getBoundingClientRect().top >= window.innerHeight)
        target.classList.add("m-reveal-pending");
      observer.observe(target);
    });
    return () => observer.disconnect();
  }, []);
  return (
    <div ref={ref} className="m-section-inner m-reveal">
      {children}
    </div>
  );
}
