"use client";
import dynamic from "next/dynamic";
import { Component, useEffect, useState, type ReactNode } from "react";
import { createPortal } from "react-dom";
import { useTheme } from "next-themes";

const Grainient = dynamic(() => import("@/components/Grainient"), { ssr: false });
const Silk = dynamic(() => import("@/components/Silk"), { ssr: false });
type Target = { kind: "hero" | "cta"; element: HTMLElement };
class ShaderBoundary extends Component<{ children: ReactNode }, { failed: boolean }> {
  state = { failed: false };
  static getDerivedStateFromError() { return { failed: true }; }
  render() { return this.state.failed ? null : this.props.children; }
}
function supportsWebGL2() {
  try {
    const gl = document.createElement("canvas").getContext("webgl2");
    if (!gl) return false;
    gl.getExtension("WEBGL_lose_context")?.loseContext();
    return true;
  } catch { return false; }
}
export function ShaderBackgrounds() {
  const { resolvedTheme } = useTheme();
  const [target, setTarget] = useState<Target | null>(null);
  useEffect(() => {
    const hero = document.querySelector<HTMLElement>('[data-shader="hero"]');
    const cta = document.querySelector<HTMLElement>('[data-shader="cta"]');
    if (!hero || !cta || !("IntersectionObserver" in window)) return;
    const desktop = window.matchMedia("(min-width: 768px)");
    const reduced = window.matchMedia("(prefers-reduced-motion: reduce)");
    const visible = new Set<Element>();
    let available = false;
    const update = () => {
      if (!desktop.matches || reduced.matches) { setTarget(null); return; }
      if (!available) available = supportsWebGL2();
      if (!available) { setTarget(null); return; }
      const element = visible.has(hero) ? hero : visible.has(cta) ? cta : null;
      setTarget(element ? { kind: element === hero ? "hero" : "cta", element } : null);
    };
    const observer = new IntersectionObserver(entries => {
      entries.forEach(entry => entry.isIntersecting ? visible.add(entry.target) : visible.delete(entry.target));
      update();
    }, { rootMargin: "200px" });
    observer.observe(hero); observer.observe(cta);
    desktop.addEventListener("change", update); reduced.addEventListener("change", update);
    return () => { observer.disconnect(); desktop.removeEventListener("change", update); reduced.removeEventListener("change", update); };
  }, []);
  if (!target || !resolvedTheme) return null;
  const styles = getComputedStyle(target.element);
  const token = (name: string) => styles.getPropertyValue(name).trim();
  const themeKey = `${target.kind}-${resolvedTheme}`;
  return createPortal(<ShaderBoundary key={themeKey}>{target.kind === "hero"
    ? <Grainient colors={[token(`--m-palette-${resolvedTheme}-bg`), token(`--m-palette-${resolvedTheme}-1`), token(`--m-palette-${resolvedTheme}-2`)]} speed={0.15} flow={0.35} grainAmount={0.08} grainAnimated={false} saturation={0.15} interactive={false} clickSwirl={false} intro={false} dpr={Math.min(window.devicePixelRatio || 1, 1.5)} />
    : <Silk color={token("--m-silk-base")} sheenColor={token("--m-silk-edge")} speed={0.35} sheen={0.18} glow={0.05} noiseIntensity={0.5} mouseInteraction={false} clickRipple={false} intro={false} dpr={Math.min(window.devicePixelRatio || 1, 1.5)} />}</ShaderBoundary>, target.element);
}
