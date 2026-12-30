"use client";
import { useSyncExternalStore } from "react";
const query = "(min-width: 1280px)";
function subscribe(callback: () => void) { const media = window.matchMedia(query); media.addEventListener("change", callback); return () => media.removeEventListener("change", callback); }
function snapshot() { return window.matchMedia(query).matches; }
export function useWideReview() { return useSyncExternalStore(subscribe, snapshot, () => false); }
