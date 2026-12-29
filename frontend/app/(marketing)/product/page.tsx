import Link from "next/link";
import { ArrowRight, BookOpen, FileSearch, ShieldCheck, SlidersHorizontal } from "lucide-react";
import { Button } from "@/components/ui/button";

export const metadata = { title: "Product | Triax", description: "Explore the Triax support review workflow." };

const sections = [
  { icon: FileSearch, title: "Understand each issue", text: "A ticket can contain more than one question. Triax separates issues and brings the relevant context into the review workflow." },
  { icon: BookOpen, title: "See the supporting material", text: "Review retrieved knowledge and available customer facts alongside the draft. When evidence is missing, the limitation stays visible." },
  { icon: ShieldCheck, title: "Keep people in control", text: "The gate checks defined conditions and holds replies that require review. Reviewers can edit, approve or reject individual issues." },
  { icon: SlidersHorizontal, title: "Adapt and evaluate", text: "Explore automation settings and evaluation tools before changing how your workspace handles requests." },
];
export default function ProductPage() {
  return <div className="mx-auto max-w-6xl px-5 py-20 sm:px-8 sm:py-28"><p className="font-mono text-xs uppercase tracking-widest text-muted-foreground">The product</p><h1 className="mt-5 max-w-4xl font-serif text-5xl leading-tight tracking-tight sm:text-6xl">The context to answer well, all in one place.</h1><p className="mt-6 max-w-2xl text-lg leading-8 text-muted-foreground">From the first customer message to the final decision, Triax gives your team a clearer way to work.</p><div className="mt-16 grid border-t sm:grid-cols-2">{sections.map(({icon:Icon,title,text}, index) => <section key={title} className="border-b py-8 sm:px-6 sm:first:pl-0"><div className="flex items-center justify-between"><Icon className="size-5 text-sky-700 dark:text-sky-300" /><span className="font-mono text-xs text-muted-foreground">0{index + 1}</span></div><h2 className="mt-8 text-xl font-semibold">{title}</h2><p className="mt-3 max-w-md text-sm leading-7 text-muted-foreground">{text}</p></section>)}</div><Button className="mt-10 h-11 gap-2 px-5" render={<Link href="/sign-up" />}>Explore Triax <ArrowRight className="size-4" /></Button></div>;
}
