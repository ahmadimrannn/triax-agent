import type { Metadata } from "next";
import { Product } from "@/components/marketing/site";
export const metadata: Metadata = {
  title: "Product | Triax",
  description:
    "See how Triax splits tickets into issues and grounds each reply in evidence.",
};
export default function Page() {
  return <Product />;
}
