import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { createRequire } from "node:module";
import { test } from "node:test";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import ts from "typescript";

// The frontend test runner uses Node without a JSX loader. Compile the actual
// component and supply its presentation primitives without starting Next.js.
const source = new URL("../components/dashboard/ticket-thread.tsx", import.meta.url);
const compiled = ts.transpileModule(readFileSync(source, "utf8"), {
  compilerOptions: { module: ts.ModuleKind.CommonJS, jsx: ts.JsxEmit.ReactJSX },
});
const loadModule = createRequire(source);
const componentModule = { exports: {} };
function loadDependency(name) {
  if (name === "@/components/ui/badge") return { Badge: ({ children }) => createElement("span", {}, children) };
  if (name === "@/components/ui/button") return { Button: ({ children }) => createElement("button", {}, children) };
  if (name === "@/lib/api/client") return { apiClient: {} };
  if (name === "@/lib/format") return { formatDateTime: (timestamp) => timestamp };
  return loadModule(name);
}
new Function("require", "module", "exports", compiled.outputText)(
  loadDependency, componentModule, componentModule.exports,
);

test("conversation renders ordered customer and support messages and missing historical metadata", () => {
  const { TicketThread } = componentModule.exports;
  const base = { recorded_at: "2026-12-24T18:00:00Z", admission: {}, provider_timestamp: null };
  const messages = [
    { ...base, id: "1", sender_role: "customer", direction: "inbound", sender: "Customer One",
      subject: "Billing question", body: "<script>customer text</script>" },
    { ...base, id: "2", sender_role: "system", direction: "outbound", sender: "Support Team",
      subject: "Re: Billing question", body: "Open the invoices page." },
    { ...base, id: "3", sender_role: "staff", direction: "inbound", sender: null, subject: null, body: null },
  ];
  const html = renderToStaticMarkup(createElement(TicketThread, {
    ticketId: "fixture", fallback: "", refresh() {}, page: { messages, next_before: null },
  }));
  for (const text of [
    "Customer One", "Support Team", "Billing question", "Re: Billing question", "Unknown sender",
    "No subject recorded", "Recorded 2026-12-24T18:00:00Z", "Incoming", "Outgoing", "Message text unavailable",
  ]) {
    assert.ok(html.includes(text), text);
  }
  assert.ok(html.indexOf("Customer One") < html.indexOf("Support Team"));
  assert.ok(html.includes("&lt;script&gt;customer text&lt;/script&gt;"));
  assert.ok(!html.includes("<script>"));
});
