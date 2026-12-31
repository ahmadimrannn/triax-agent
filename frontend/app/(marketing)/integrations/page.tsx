import type { Metadata } from "next";
import { Integrations } from "@/components/marketing/site";
export const metadata: Metadata = {
  title: "Integrations | Triax",
  description: "Connect support channels and customer data to Triax.",
};
export default function Page() {
  return <Integrations />;
}
