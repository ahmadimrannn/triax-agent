"use client";
import { motion, useReducedMotion } from "motion/react";
import { useRef, useState, type ReactNode, type PointerEvent } from "react";
export function GradientFrame({
  children,
  className = "",
}: {
  children: ReactNode;
  className?: string;
}) {
  const ref = useRef<HTMLDivElement>(null);
  const reduced = useReducedMotion();
  const [entered, setEntered] = useState(false);
  function move(event: PointerEvent<HTMLDivElement>) {
    const box = event.currentTarget.getBoundingClientRect();
    ref.current?.style.setProperty("--spot-x", `${event.clientX - box.left}px`);
    ref.current?.style.setProperty("--spot-y", `${event.clientY - box.top}px`);
  }
  return (
    <motion.div
      ref={ref}
      className={`m-frame ${entered ? "m-frame-active" : ""} ${className}`}
      onPointerMove={move}
      onViewportEnter={() => setEntered(true)}
      initial={reduced ? false : { opacity: 0, y: 18 }}
      whileInView={{ opacity: 1, y: 0 }}
      viewport={{ once: true, amount: 0.08 }}
      transition={{ duration: 0.7, ease: "easeOut" }}
    >
      <div className="m-frame-inner">{children}</div>
    </motion.div>
  );
}
