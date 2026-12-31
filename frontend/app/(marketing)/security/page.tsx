import type { Metadata } from "next";
import { Security } from "@/components/marketing/site";
export const metadata: Metadata = {
  title: "Security | Triax",
  description:
    "Learn how Triax protects customer data and checks replies before sending.",
};
export default function Page() {
  return <Security />;
}
