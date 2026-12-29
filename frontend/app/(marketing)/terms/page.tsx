export default function TermsPage() {
  return (
    <div className="mx-auto max-w-3xl space-y-6 px-6 py-20 sm:py-28">
      <p className="font-mono text-xs uppercase tracking-widest text-muted-foreground">Legal</p>
      <h1 className="font-serif text-5xl tracking-tight">Terms of Service</h1>
      <p className="text-sm text-muted-foreground">Last updated: December 2026</p>
      <div className="space-y-5 border-t pt-8 text-base leading-8 text-muted-foreground">
        <p>
          By using Triax Agent, you agree to configure and review your workspace&apos;s automation rules, always-review categories, and knowledge base documents responsibly.
        </p>
        <p>
          You retain ownership of all uploaded documentation and customer ticket data. Triax Agent is provided as-is during pilot evaluations.
        </p>
      </div>
    </div>
  );
}
