"use client";
import dynamic from "next/dynamic";
import {
  Component,
  createContext,
  useContext,
  useEffect,
  useState,
  type ReactNode,
} from "react";
import { createPortal } from "react-dom";
import { useTheme } from "next-themes";

const Silk = dynamic(() => import("@/components/Silk"), { ssr: false });
type Kind = "hero" | "statement" | null;
const ShaderContext = createContext<Kind>(null);
export function useShaderTarget() {
  return useContext(ShaderContext);
}
class ShaderBoundary extends Component<
  { children: ReactNode },
  { failed: boolean }
> {
  state = { failed: false };
  static getDerivedStateFromError() {
    return { failed: true };
  }
  render() {
    return this.state.failed ? null : this.props.children;
  }
}
// A single owner controls both shader effects, including when sections overlap.
export function ShaderProvider({ children }: { children: ReactNode }) {
  const [target, setTarget] = useState<Kind>(null);
  useEffect(() => {
    const hero = document.querySelector('[data-shader="hero"]');
    const statement = document.querySelector('[data-shader="statement"]');
    const reduced = matchMedia("(prefers-reduced-motion: reduce)");
    const mobile = matchMedia("(max-width: 767px)");
    const visible = new Set<Element>();
    const update = () =>
      setTarget(
        document.hidden || reduced.matches
          ? null
          : statement && visible.has(statement)
            ? mobile.matches
              ? null
              : "statement"
            : hero && visible.has(hero)
              ? "hero"
              : null,
      );
    const observer = new IntersectionObserver((entries) => {
      entries.forEach((e) =>
        e.isIntersecting ? visible.add(e.target) : visible.delete(e.target),
      );
      update();
    });
    if (hero) observer.observe(hero);
    if (statement) observer.observe(statement);
    reduced.addEventListener("change", update);
    mobile.addEventListener("change", update);
    document.addEventListener("visibilitychange", update);
    return () => {
      observer.disconnect();
      reduced.removeEventListener("change", update);
      mobile.removeEventListener("change", update);
      document.removeEventListener("visibilitychange", update);
    };
  }, []);
  return (
    <ShaderContext.Provider value={target}>{children}</ShaderContext.Provider>
  );
}
export function ShaderBackgrounds() {
  const target = useShaderTarget();
  const { resolvedTheme } = useTheme();
  const [element, setElement] = useState<HTMLElement | null>(null);
  useEffect(() => {
    const frame = requestAnimationFrame(() =>
      setElement(document.querySelector<HTMLElement>('[data-shader="hero"]')),
    );
    return () => cancelAnimationFrame(frame);
  }, []);
  if (target !== "hero" || !element || !resolvedTheme) return null;
  const styles = getComputedStyle(element);
  const token = (name: string) => styles.getPropertyValue(name).trim();
  const isLight = resolvedTheme === "light";
  return createPortal(
    <ShaderBoundary key={resolvedTheme}>
      <Silk
        className="m-hero-silk"
        color={token(isLight ? "--m-palette-light-2" : "--m-silk-edge")}
        sheenColor={token("--m-palette-light-1")}
        lightMode={isLight}
        speed={0.45}
        scale={1.1}
        rotation={0.28}
        sheen={0.35}
        depth={0.45}
        glow={0.08}
        noiseIntensity={0.4}
        ripple={0.25}
        wave={0.35}
        mouseInteraction={false}
        clickRipple={false}
        intro={false}
        dpr={
          Math.min(
            window.devicePixelRatio || 1,
            window.innerWidth < 768 ? 1 : 1.5,
          ) * 0.75
        }
      />
    </ShaderBoundary>,
    element,
  );
}
