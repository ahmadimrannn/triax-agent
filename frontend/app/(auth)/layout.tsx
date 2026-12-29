import Link from "next/link";
import { ArrowLeft, CheckCircle2 } from "lucide-react";

export default function AuthLayout({ children }: { children: React.ReactNode }) {
  return <div className="grid min-h-screen lg:grid-cols-2">
    <main id="main-content" className="flex flex-col px-6 py-8 sm:px-12">
      <Link href="/" className="w-fit text-xl font-semibold tracking-tight">triax<span className="text-sky-600">.</span></Link>
      <div className="flex flex-1 items-center justify-center py-12"><div className="w-full max-w-md">{children}<Link href="/" className="mt-6 inline-flex items-center gap-2 text-sm text-muted-foreground hover:text-foreground"><ArrowLeft className="size-4" /> Back to home</Link></div></div>
    </main>
    <aside className="hidden flex-col justify-between border-l bg-muted/35 p-12 lg:flex">
      <p className="font-mono text-xs uppercase tracking-widest text-muted-foreground">A calmer way to support</p>
      <div className="max-w-lg"><p className="font-serif text-5xl leading-tight tracking-tight">Good answers begin with good context.</p><p className="mt-6 max-w-md text-base leading-7 text-muted-foreground">Bring your customer conversations and sources together in a workspace designed for thoughtful decisions.</p>
        <div className="mt-12 rounded-xl border bg-card p-6"><p className="text-xs uppercase tracking-widest text-muted-foreground">Example / Review</p><p className="mt-4 text-sm leading-6">“Your order has shipped and is on its way.”</p><div className="mt-5 flex items-center gap-2 text-xs text-emerald-700 dark:text-emerald-300"><CheckCircle2 className="size-4" /> Source available for review</div></div>
      </div><p className="text-xs text-muted-foreground">Illustrative example · no message is sent</p>
    </aside>
  </div>;
}
