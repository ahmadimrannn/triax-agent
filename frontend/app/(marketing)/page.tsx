import type { Metadata } from "next";
import { Home } from "@/components/marketing/site";
export const metadata: Metadata = {
  title: "Triax | Support replies that show their work",
  description:
    "Triax drafts support replies with citations and holds uncertain answers for review.",
};
export default function Page() {
  return <Home />;
}
