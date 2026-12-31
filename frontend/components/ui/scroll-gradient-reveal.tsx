"use client";

import * as React from "react";
import { useEffect, useRef, useState } from "react";

/**
 * Scroll Gradient Reveal by Cycloto (https://cycloto.com)
 *
 * A scroll-driven "rising hill" gradient. The section starts as one calm
 * solid colour. As you scroll, a soft hill of colour rises from the bottom of
 * the screen: its edge is a smooth blurred band of your gradient colours and
 * its inside is the "after" colour. One scroll-wheel click shows a faint glow;
 * keep scrolling and the hill grows until it fills the screen. The screen
 * stays pinned (sticky) meanwhile, with optional text before and after.
 *
 * Drawn with WebGL (with film grain against colour banding). Without WebGL it
 * falls back to a simple colour fade. No dependencies besides React.
 */

type TextPosition =
  "top-left" | "top-center" | "center" | "bottom-left" | "bottom-center";

export interface ScrollGradientRevealProps {
  /** Colour before the reveal. Any CSS colour. */
  beforeColor?: string;
  /** The coloured edge of the hill, from light to dark (up to 6 colours). */
  gradient?: string[];
  /** Colour after the reveal (inside the hill). */
  afterColor?: string;
  /** How many screens of scrolling the reveal lasts (1.5 or more). */
  scrollLength?: number;
  /** Hill height (0 = flat, 1.5 = very tall). */
  waveHeight?: number;
  /** Hill width (0.05 = narrow spike, 1 = wide dome). */
  waveWidth?: number;
  /** Hill position: 0 = left edge, 0.5 = middle, 1 = right edge. */
  wavePosition?: number;
  /** How wide the coloured edge is (0.05–1). */
  softness?: number;
  /** Film grain, also hides colour banding (0–20). */
  grain?: number;
  /** How gently it follows your scrolling (0 = instantly, 0.95 = very floaty). */
  smoothness?: number;

  /** Two lines shown before the reveal (leave both empty to hide). */
  beforeText?: string;
  beforeText2?: string;
  beforeTextColor?: string;
  beforeTextColor2?: string;
  beforePosition?: TextPosition;
  /** Two lines shown once the reveal is complete (leave both empty to hide). */
  afterText?: string;
  afterText2?: string;
  afterTextColor?: string;
  afterTextColor2?: string;
  afterPosition?: TextPosition;

  /** Text size in px: 1200px wide or more, 810–1199px, and below 810px. */
  fontSize?: number;
  tabletFontSize?: number;
  phoneFontSize?: number;
  fontWeight?: number;
  /** Defaults to your site's font. */
  fontFamily?: string;
  letterSpacing?: string;
  lineHeight?: string | number;

  /** Accessible name of the section. */
  label?: string;
  className?: string;
  active?: boolean;
  style?: React.CSSProperties;
}

const MAX_COLORS = 8; // before + up to 6 gradient colours + after

const clamp01 = (v: number) => Math.min(1, Math.max(0, v));
function smooth(a: number, b: number, v: number) {
  const t = clamp01((v - a) / (b - a));
  return t * t * (3 - 2 * t);
}
// The gradient uses the first 85% of the scroll; the last 15% is a calm hold
// on the after colour so the after text can be read.
const revealOf = (raw: number) => clamp01(raw / 0.85);

// Turn any CSS colour into [r, g, b] numbers between 0 and 1.
let colorCtx: CanvasRenderingContext2D | null = null;
function toRGB(input: string): [number, number, number] {
  let str = String(input || "black").trim();
  if (!colorCtx) colorCtx = document.createElement("canvas").getContext("2d");
  if (colorCtx) {
    colorCtx.fillStyle = "black";
    colorCtx.fillStyle = str;
    str = String(colorCtx.fillStyle);
  }
  if (str[0] === "#") {
    const n = parseInt(str.slice(1, 7), 16);
    return [((n >> 16) & 255) / 255, ((n >> 8) & 255) / 255, (n & 255) / 255];
  }
  const nums = str.match(/[\d.]+/g);
  if (nums && nums.length >= 3)
    return [+nums[0] / 255, +nums[1] / 255, +nums[2] / 255];
  return [0, 0, 0];
}

// ---------- WebGL ----------

const VERT =
  "attribute vec2 aPos; void main(){ gl_Position = vec4(aPos, 0.0, 1.0); }";
const FRAG = `
precision highp float;
uniform vec2 uRes;
uniform float uP;
uniform vec3 uCol[${MAX_COLORS}];
uniform float uCount;
uniform float uAmp;
uniform float uWidth;
uniform float uCenter;
uniform float uBand;
uniform float uGrain;
float hash(vec2 p){ return fract(sin(dot(p, vec2(12.9898, 78.233))) * 43758.5453); }
// Walk through the colour list: 0 = before colour, 1 = after colour.
vec3 ramp(float t){
  float seg = t * (uCount - 1.0);
  vec3 c = uCol[0];
  for (int i = 1; i < ${MAX_COLORS}; i++) {
    if (float(i) < uCount) {
      float k = clamp(seg - float(i - 1), 0.0, 1.0);
      c = mix(c, uCol[i], k);
    }
  }
  return c;
}
void main(){
  vec2 uv = gl_FragCoord.xy / uRes;
  float p = clamp(uP, 0.0, 1.0);
  // The hill grows quickly at first (one scroll click shows a glow)...
  float g = clamp(p / 0.5, 0.0, 1.0);
  float grow = 1.0 - (1.0 - g) * (1.0 - g);
  // ...while the whole thing rises slowly, then faster, to cover the screen.
  float rise = p * p * (3.0 - 2.0 * p);
  rise = pow(rise, 1.35);
  // On tall (portrait) screens, widen the hill so it doesn't look like a spike.
  float aspect = uRes.x / uRes.y;
  float w = uWidth * clamp(1.6 / aspect, 1.0, 1.9);
  float a = (uv.x - uCenter) / max(w, 0.01);
  float bell = exp(-a * a);
  float edge = rise * (1.0 + uBand + 0.02) + uAmp * grow * bell;
  float t = clamp((edge - uv.y) / max(uBand, 0.001), 0.0, 1.0);
  t = t * t * (3.0 - 2.0 * t);
  vec3 col = ramp(t);
  col += (hash(gl_FragCoord.xy + fract(uP * 97.0)) - 0.5) * (uGrain / 255.0);
  gl_FragColor = vec4(col, 1.0);
}
`;

interface GLState {
  gl: WebGLRenderingContext;
  prog: WebGLProgram;
  vs: WebGLShader;
  fs: WebGLShader;
  buf: WebGLBuffer;
  u: Record<string, WebGLUniformLocation | null>;
}

function compile(gl: WebGLRenderingContext, type: number, src: string) {
  const sh = gl.createShader(type);
  if (!sh) return null;
  gl.shaderSource(sh, src);
  gl.compileShader(sh);
  if (!gl.getShaderParameter(sh, gl.COMPILE_STATUS)) {
    gl.deleteShader(sh);
    return null;
  }
  return sh;
}

// Frees everything the GPU holds. Safe with missing parts.
function freeGL(
  gl: WebGLRenderingContext,
  p: {
    prog?: WebGLProgram | null;
    vs?: WebGLShader | null;
    fs?: WebGLShader | null;
    buf?: WebGLBuffer | null;
  },
) {
  if (gl.isContextLost()) return;
  gl.useProgram(null);
  if (p.prog) {
    if (p.vs) gl.detachShader(p.prog, p.vs);
    if (p.fs) gl.detachShader(p.prog, p.fs);
    gl.deleteProgram(p.prog);
  }
  if (p.vs) gl.deleteShader(p.vs);
  if (p.fs) gl.deleteShader(p.fs);
  if (p.buf) gl.deleteBuffer(p.buf);
}

function initGL(canvas: HTMLCanvasElement): GLState | null {
  const gl = canvas.getContext("webgl", {
    antialias: false,
    alpha: false,
    premultipliedAlpha: false,
  });
  if (!gl) return null;
  const vs = compile(gl, gl.VERTEX_SHADER, VERT);
  const fs = compile(gl, gl.FRAGMENT_SHADER, FRAG);
  const prog = vs && fs ? gl.createProgram() : null;
  if (!vs || !fs || !prog) {
    freeGL(gl, { vs, fs, prog });
    return null;
  }
  gl.attachShader(prog, vs);
  gl.attachShader(prog, fs);
  gl.linkProgram(prog);
  if (!gl.getProgramParameter(prog, gl.LINK_STATUS)) {
    freeGL(gl, { vs, fs, prog });
    return null;
  }
  gl.useProgram(prog);
  const buf = gl.createBuffer();
  if (!buf) {
    freeGL(gl, { vs, fs, prog });
    return null;
  }
  gl.bindBuffer(gl.ARRAY_BUFFER, buf);
  // One big triangle that covers the screen.
  gl.bufferData(
    gl.ARRAY_BUFFER,
    new Float32Array([-1, -1, 3, -1, -1, 3]),
    gl.STATIC_DRAW,
  );
  const loc = gl.getAttribLocation(prog, "aPos");
  gl.enableVertexAttribArray(loc);
  gl.vertexAttribPointer(loc, 2, gl.FLOAT, false, 0, 0);
  const u: Record<string, WebGLUniformLocation | null> = {};
  [
    "uRes",
    "uP",
    "uCol",
    "uCount",
    "uAmp",
    "uWidth",
    "uCenter",
    "uBand",
    "uGrain",
  ].forEach((n) => (u[n] = gl.getUniformLocation(prog, n)));
  return { gl, prog, vs, fs, buf, u };
}

// Where a text block sits, and the base transform that centres it.
function placement(pos: TextPosition) {
  const isCenter = pos === "center";
  const isTop = pos.startsWith("top");
  const midX = isCenter || pos.endsWith("center");
  const pad = "clamp(20px, 3.5vw, 48px)";
  const style: React.CSSProperties = {
    left: midX ? "50%" : pad,
    right: midX ? "auto" : pad,
    top: isCenter ? "50%" : isTop ? pad : "auto",
    bottom: !isCenter && !isTop ? pad : "auto",
    textAlign: midX ? "center" : "left",
    maxWidth: midX ? "90%" : undefined,
    width: midX ? "max-content" : undefined,
  };
  const base = `translate(${midX ? "-50%" : "0"}, ${isCenter ? "-50%" : "0"})`;
  return { style, base };
}

export function ScrollGradientReveal({
  beforeColor = "white",
  gradient = [],
  afterColor = "black",
  scrollLength = 3,
  waveHeight = 0.6,
  waveWidth = 0.25,
  wavePosition = 0.5,
  softness = 0.38,
  grain = 4,
  smoothness = 0.12,
  beforeText = "Scroll to",
  beforeText2 = "reveal the glow",
  beforeTextColor = "black",
  beforeTextColor2 = "black",
  beforePosition = "center",
  afterText = "Something new",
  afterText2 = "is rising",
  afterTextColor = "white",
  afterTextColor2 = "white",
  afterPosition = "center",
  fontSize = 56,
  tabletFontSize = 48,
  phoneFontSize = 34,
  fontWeight = 600,
  fontFamily,
  letterSpacing = "-0.06em",
  lineHeight = 1.05,
  label = "Scroll gradient reveal",
  className = "",
  active = false,
  style,
}: ScrollGradientRevealProps) {
  const trackRef = useRef<HTMLDivElement>(null);
  const stageRef = useRef<HTMLDivElement>(null);
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const fadeRef = useRef<HTMLDivElement>(null);
  const beforeRef = useRef<HTMLDivElement>(null);
  const afterRef = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(1200);
  const [noGL, setNoGL] = useState(false);

  const colorList = [
    beforeColor,
    ...gradient.filter(Boolean).slice(0, MAX_COLORS - 2),
    afterColor,
  ];
  const colorKey = colorList.join("|");
  const before = placement(beforePosition);
  const after = placement(afterPosition);

  // Everything the frame loop reads, refreshed on every render.
  const settings = {
    colorKey,
    colorList,
    waveHeight,
    waveWidth,
    wavePosition,
    softness,
    grain,
    smoothness,
    beforeBase: before.base,
    afterBase: after.base,
  };
  const settingsRef = useRef(settings);
  useEffect(() => {
    settingsRef.current = settings;
  });
  const redrawRef = useRef<(() => void) | null>(null);
  useEffect(() => {
    if (redrawRef.current) redrawRef.current();
  });

  useEffect(() => {
    const track = trackRef.current;
    const stage = stageRef.current;
    const canvas = canvasRef.current;
    if (!track || !stage) return;

    let gl = active && canvas ? initGL(canvas) : null;
    setNoGL(!gl);
    let shown = 0; // progress currently drawn
    let target = 0; // progress the scroll position asks for
    let raf = 0;
    let visible = true;
    let colorsFor = "";
    let colors = new Float32Array(MAX_COLORS * 3);
    const mq = window.matchMedia
      ? window.matchMedia("(prefers-reduced-motion: reduce)")
      : null;

    const draw = () => {
      const s = settingsRef.current;
      const reveal = revealOf(shown);
      if (!gl && fadeRef.current)
        fadeRef.current.style.opacity = String(reveal);
      if (!gl) return;
      if (colorsFor !== s.colorKey) {
        colors = new Float32Array(MAX_COLORS * 3);
        s.colorList.forEach((c, i) => colors.set(toRGB(c), i * 3));
        colorsFor = s.colorKey;
      }
      if (!canvas) return;
      const dpr =
        Math.min(
          window.devicePixelRatio || 1,
          window.innerWidth < 768 ? 1 : 1.5,
        ) * 0.75;
      const w = Math.max(1, Math.round(canvas.clientWidth * dpr));
      const h = Math.max(1, Math.round(canvas.clientHeight * dpr));
      if (canvas.width !== w || canvas.height !== h) {
        canvas.width = w;
        canvas.height = h;
      }
      const { gl: c, u } = gl;
      c.viewport(0, 0, w, h);
      c.uniform2f(u.uRes, w, h);
      c.uniform1f(u.uP, reveal);
      c.uniform3fv(u.uCol, colors);
      c.uniform1f(u.uCount, s.colorList.length);
      c.uniform1f(u.uAmp, s.waveHeight);
      c.uniform1f(u.uWidth, s.waveWidth);
      c.uniform1f(u.uCenter, s.wavePosition);
      c.uniform1f(u.uBand, Math.max(0.02, s.softness));
      c.uniform1f(u.uGrain, s.grain);
      c.drawArrays(c.TRIANGLES, 0, 3);
    };

    // Fade and slide the two text blocks.
    const place = (
      el: HTMLDivElement | null,
      base: string,
      opacity: number,
      shift: number,
      blur: number,
    ) => {
      if (!el) return;
      el.style.opacity = String(opacity);
      el.style.transform = `${base} translateY(${shift}px)`;
      el.style.filter = blur > 0.05 ? `blur(${blur}px)` : "none";
    };
    const moveText = () => {
      const s = settingsRef.current;
      const reveal = revealOf(shown);
      const out = smooth(0.12, 0.45, reveal);
      const inn = smooth(0.78, 1.0, reveal);
      place(beforeRef.current, s.beforeBase, 1 - out, -out * 24, out * 6);
      place(afterRef.current, s.afterBase, inn, (1 - inn) * 24, (1 - inn) * 6);
    };

    // How far through the section the page has scrolled.
    const read = () => {
      const rect = track.getBoundingClientRect();
      const total = rect.height - stage.offsetHeight;
      target = total > 0 ? clamp01(-rect.top / total) : 0;
    };
    const tick = () => {
      raf = 0;
      // Ease the drawn value toward the real scroll value.
      const k =
        mq && mq.matches
          ? 1
          : 1 - clamp01(settingsRef.current.smoothness) * 0.9;
      const diff = target - shown;
      shown = Math.abs(diff) < 0.0005 ? target : shown + diff * k;
      draw();
      moveText();
      if (shown !== target) raf = requestAnimationFrame(tick);
    };
    const kick = () => {
      if (!visible || document.hidden) return;
      read();
      if (!raf) raf = requestAnimationFrame(tick);
    };
    redrawRef.current = () => {
      draw();
      moveText();
    };

    // Only do work while the section is on screen.
    let io: IntersectionObserver | null = null;
    if (typeof IntersectionObserver !== "undefined") {
      io = new IntersectionObserver(([e]) => {
        visible = e.isIntersecting;
        if (visible) kick();
      });
      io.observe(track);
    }
    let ro: ResizeObserver | null = null;
    if (typeof ResizeObserver !== "undefined") {
      ro = new ResizeObserver(() => {
        setWidth(stage.getBoundingClientRect().width || 1200);
        draw();
        kick();
      });
      ro.observe(stage);
    }
    const onLost = (e: Event) => {
      e.preventDefault();
      gl = null;
      setNoGL(true);
    };
    canvas?.addEventListener("webglcontextlost", onLost);
    document.addEventListener("visibilitychange", kick);
    window.addEventListener("scroll", kick, { passive: true });
    window.addEventListener("resize", kick);
    read();
    shown = target;
    tick();

    return () => {
      redrawRef.current = null;
      window.removeEventListener("scroll", kick);
      window.removeEventListener("resize", kick);
      canvas?.removeEventListener("webglcontextlost", onLost);
      document.removeEventListener("visibilitychange", kick);
      if (io) io.disconnect();
      if (ro) ro.disconnect();
      if (raf) cancelAnimationFrame(raf);
      if (gl) {
        freeGL(gl.gl, gl);
        gl.gl.getExtension("WEBGL_lose_context")?.loseContext();
      }
      gl = null;
    };
  }, [active]);

  const size =
    width >= 1200 ? fontSize : width >= 810 ? tabletFontSize : phoneFontSize;
  const textStyle: React.CSSProperties = {
    fontSize: size,
    fontWeight,
    fontFamily,
    letterSpacing,
    lineHeight,
  };
  const showBefore = !!(beforeText || beforeText2);
  const showAfter = !!(afterText || afterText2);

  return (
    <section
      aria-label={label}
      className={"relative block w-full " + className}
      style={style}
    >
      <div
        ref={trackRef}
        className="relative w-full"
        style={{ height: `${Math.max(1.5, scrollLength) * 100}vh` }}
      >
        {/* 100lvh = full screen height even when a phone's address bar hides */}
        <div
          ref={stageRef}
          className="sticky top-0 h-screen w-full overflow-hidden [height:100lvh]"
          style={{ background: beforeColor }}
        >
          {active && (
            <canvas
              ref={canvasRef}
              aria-hidden="true"
              className="absolute inset-0 block h-full w-full"
              style={{ display: noGL ? "none" : "block" }}
            />
          )}
          {/* Fallback without WebGL: a plain fade to the after colour. */}
          <div
            ref={fadeRef}
            aria-hidden="true"
            className="absolute inset-0"
            style={{
              background: `radial-gradient(ellipse at 50% 100%, ${gradient[0] || afterColor}, ${afterColor} 72%)`,
              opacity: 0,
              display: noGL ? "block" : "none",
            }}
          />
          {showBefore && (
            <div
              ref={beforeRef}
              className="pointer-events-none absolute will-change-[opacity,transform]"
              style={{ ...before.style, ...textStyle, transform: before.base }}
            >
              {beforeText && (
                <p className="m-0" style={{ color: beforeTextColor }}>
                  {beforeText}
                </p>
              )}
              {beforeText2 && (
                <p className="m-0" style={{ color: beforeTextColor2 }}>
                  {beforeText2}
                </p>
              )}
            </div>
          )}
          {showAfter && (
            <div
              ref={afterRef}
              className="pointer-events-none absolute will-change-[opacity,transform]"
              style={{
                ...after.style,
                ...textStyle,
                transform: after.base,
                opacity: 0,
              }}
            >
              {afterText && (
                <p className="m-0" style={{ color: afterTextColor }}>
                  {afterText}
                </p>
              )}
              {afterText2 && (
                <p className="m-0" style={{ color: afterTextColor2 }}>
                  {afterText2}
                </p>
              )}
            </div>
          )}
        </div>
      </div>
    </section>
  );
}

export default ScrollGradientReveal;
