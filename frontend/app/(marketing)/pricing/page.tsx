import type { Metadata } from "next";
import { Pricing } from "@/components/marketing/site";
export const metadata: Metadata = {
  title: "Pricing | Triax",
  description: "Explore the Triax early access support workflow.",
};
export default function Page() {
  return <Pricing />;
}
