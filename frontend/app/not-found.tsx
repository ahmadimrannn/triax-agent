import Link from "next/link";
import { ArrowLeft } from "lucide-react";
import { Button } from "@/components/ui/button";

export default function NotFound() {
  return (
    <main
      id="main-content"
      className="flex min-h-[70vh] items-center justify-center px-6"
    >
      <div className="max-w-lg text-center">
        <p className="font-mono text-xs uppercase tracking-widest text-muted-foreground">
          404 / Page not found
        </p>
        <h1 className="mt-5 font-serif text-5xl tracking-tight">
          Let’s find your way back.
        </h1>
        <p className="mt-4 text-sm leading-6 text-muted-foreground">
          The page may have moved or the address may be incomplete.
        </p>
        <Button className="mt-8 gap-2" render={<Link href="/" />}>
          <ArrowLeft className="size-4" /> Go home
        </Button>
      </div>
    </main>
  );
}
