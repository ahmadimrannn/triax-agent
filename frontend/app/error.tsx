"use client";

import { useEffect } from "react";
import { Button } from "@/components/ui/button";

export default function ErrorPage({
  error,
  reset,
}: {
  error: Error & { digest?: string };
  reset: () => void;
}) {
  useEffect(() => {
    console.error("Page render failed", error.digest ?? "unknown");
  }, [error]);
  return (
    <main
      id="main-content"
      className="flex min-h-[70vh] items-center justify-center px-6"
    >
      <div className="max-w-lg text-center">
        <p className="font-mono text-xs uppercase tracking-widest text-muted-foreground">
          Something went wrong
        </p>
        <h1 className="mt-5 font-serif text-5xl tracking-tight">
          Let’s try that again.
        </h1>
        <p className="mt-4 text-sm leading-6 text-muted-foreground">
          This page could not be displayed. You can retry without changing your
          workspace.
        </p>
        <Button className="mt-8" onClick={reset}>
          Try again
        </Button>
      </div>
    </main>
  );
}
