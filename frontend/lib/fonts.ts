import { GeistSans } from "geist/font/sans";
import { GeistMono } from "geist/font/mono";
import { GeistSerif } from "geist/font/serif";

// Font sources are centralized so the design tokens remain stable if a face changes.
export const fontVariables = [GeistSans.variable, GeistSerif.variable, GeistMono.variable].join(" ");
