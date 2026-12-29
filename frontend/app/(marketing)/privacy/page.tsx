export default function PrivacyPage() {
  return (
    <div className="mx-auto max-w-3xl space-y-6 px-6 py-20 sm:py-28">
      <p className="font-mono text-xs uppercase tracking-widest text-muted-foreground">Legal</p>
      <h1 className="font-serif text-5xl tracking-tight">Privacy Policy</h1>
      <p className="text-sm text-muted-foreground">Last updated: December 2026</p>
      <div className="space-y-5 border-t pt-8 text-base leading-8 text-muted-foreground">
        <p>
          Triax Agent processes support tickets and workspace documentation strictly on behalf of each customer workspace (tenant).
        </p>
        <p>
          Workspace data is isolated by tenant_id in our database and vector store. We do not use one workspace&apos;s documents or tickets to answer another workspace&apos;s customers.
        </p>
        <p>
          Channel integrations (such as Gmail or Slack) store encrypted credentials solely to ingest support messages and send approved replies.
        </p>
      </div>
    </div>
  );
}
