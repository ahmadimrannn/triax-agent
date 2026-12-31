"use client";
import { useEffect, useRef, useState } from "react";
import { useTheme } from "next-themes";
import ScrollGradientReveal from "@/components/ui/scroll-gradient-reveal";
import { useShaderTarget } from "./shader-backgrounds";

export function Statement() {
  const target = useShaderTarget();
  const ref = useRef<HTMLDivElement>(null);
  const { resolvedTheme } = useTheme();
  const [colors, setColors] = useState({
    bg: "",
    fg: "",
    mid: "",
    ink: "",
    light: "",
  });
  useEffect(() => {
    if (!ref.current) return;
    const s = getComputedStyle(ref.current);
    setColors({
      bg: s.getPropertyValue("--m-bg").trim(),
      fg: s.getPropertyValue("--m-fg").trim(),
      mid: s.getPropertyValue("--m-grad2").trim(),
      ink: s.getPropertyValue("--m-palette-dark-bg").trim(),
      light: s.getPropertyValue("--m-palette-light-1").trim(),
    });
  }, [resolvedTheme]);
  return (
    <div ref={ref} data-shader="statement" className="m-statement-section">
      <div className="m-statement-motion">
        <ScrollGradientReveal
          active={target === "statement"}
          beforeColor={colors.bg}
          afterColor={colors.ink}
          gradient={[colors.mid, colors.ink]}
          beforeText="Most tickets hold more than one question."
          beforeText2="Most AI tools answer one of them and sound sure about all of them."
          afterText="Code decides what is allowed to send."
          afterText2=""
          beforeTextColor={colors.fg}
          beforeTextColor2={colors.fg}
          afterTextColor={colors.light}
          fontFamily="var(--font-geist-serif), serif"
          fontWeight={400}
          fontSize={58}
          tabletFontSize={48}
          phoneFontSize={34}
          scrollLength={2}
          label="Why Triax checks every answer"
        />
      </div>
      <div className="m-statement-static">
        <h2>
          Most tickets hold more than one question. Most AI tools answer one of
          them and sound sure about all of them.
        </h2>
        <p>Code decides what is allowed to send.</p>
      </div>
    </div>
  );
}
