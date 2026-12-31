import type { Metadata } from "next";
import { LegalPage } from "@/components/marketing/legal-pages";
import "@/components/marketing/auth-legal.css";
export const metadata: Metadata = {
  title: "Terms of Service | Triax",
  description: "Terms of Service for Triax workspaces.",
};
export default function Page() {
  return <LegalPage kind="terms" />;
}
