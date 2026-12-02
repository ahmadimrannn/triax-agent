"use client";

import { useCallback, useEffect, useState } from "react";
import { CheckCircle, PaperPlaneTilt, XCircle } from "@phosphor-icons/react";
import { DashboardShell } from "@/components/dashboard-shell";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Textarea } from "@/components/ui/textarea";
import { api } from "@/lib/api";

export default function ReviewQueuePage() {
  const [items, setItems] = useState<any[]>([]);
  const [selected, setSelected] = useState<any | null>(null);
  const [ticketText, setTicketText] = useState("");
  const [statusMsg, setStatusMsg] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const loadQueue = useCallback(async () => {
    const res = await api.getReviewQueue();
    setItems(res.items || []);
    if (res.items?.length && !selected) {
      setSelected(res.items[0]);
    } else if (!res.items?.length) {
      setSelected(null);
    }
  }, [selected]);

  useEffect(() => {
    loadQueue().catch(() => {});
  }, [loadQueue]);

  async function handleDecide(ticketId: string, action: "approve" | "reject") {
    setBusy(true);
    setStatusMsg(null);
    try {
      await api.decideReview(ticketId, action);
      setStatusMsg(`Proposal ${action === "approve" ? "approved & sent" : "rejected"}.`);
      setSelected(null);
      await loadQueue();
    } catch (err: any) {
      setStatusMsg(err.message);
    } finally {
      setBusy(false);
    }
  }

  async function handleSubmitTicket(e: React.FormEvent) {
    e.preventDefault();
    if (!ticketText.trim()) return;
    setBusy(true);
    setStatusMsg(null);
    try {
      const res = await api.submitTicket(ticketText.trim());
      setTicketText("");
      setStatusMsg(`Ticket processed (${res.gate_decision?.route || "done"}).`);
      await loadQueue();
    } catch (err: any) {
      setStatusMsg(err.message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <DashboardShell>
      <div className="space-y-6">
        <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-2">
          <div>
            <h1 className="font-heading text-3xl text-slate-900">Review Queue</h1>
            <p className="text-sm text-slate-500">Approve or reject held drafts before they reach customers.</p>
          </div>
          <Badge variant="secondary" className="w-fit bg-amber-50 text-amber-800 border-amber-200">
            {items.length} pending
          </Badge>
        </div>

        {statusMsg && (
          <Alert className="bg-white border-sky-200">
            <AlertDescription>{statusMsg}</AlertDescription>
          </Alert>
        )}

        <Card className="bg-white border-slate-200">
          <CardHeader className="pb-3">
            <CardTitle className="font-heading text-lg">Test Ticket Pipeline</CardTitle>
          </CardHeader>
          <CardContent>
            <form onSubmit={handleSubmitTicket} className="flex flex-col sm:flex-row gap-3">
              <Textarea
                value={ticketText}
                onChange={(e) => setTicketText(e.target.value)}
                placeholder="Paste a customer support ticket to run through triage → retrieval → draft → gate..."
                rows={2}
                className="flex-1"
              />
              <Button type="submit" disabled={busy} className="bg-sky-600 hover:bg-sky-700 text-white gap-2 self-end">
                <PaperPlaneTilt size={16} />
                Run
              </Button>
            </form>
          </CardContent>
        </Card>

        <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
          <Card className="bg-white border-slate-200 lg:col-span-1">
            <CardHeader className="pb-2">
              <CardTitle className="font-heading text-lg">Pending Proposals</CardTitle>
            </CardHeader>
            <CardContent className="space-y-2">
              {items.length === 0 && (
                <p className="text-sm text-slate-500 py-4">No pending proposals right now.</p>
              )}
              {items.map((item) => (
                <button
                  key={item.proposal_id}
                  onClick={() => setSelected(item)}
                  className={`w-full text-left p-3 rounded-lg border transition ${
                    selected?.proposal_id === item.proposal_id
                      ? "border-sky-500 bg-sky-50/50"
                      : "border-slate-200 hover:bg-slate-50"
                  }`}
                >
                  <div className="flex items-center gap-2 mb-1">
                    <Badge variant="outline">{item.category}</Badge>
                    <Badge variant="secondary">{item.urgency}</Badge>
                  </div>
                  <p className="text-sm text-slate-700 line-clamp-2">{item.ticket_body}</p>
                </button>
              ))}
            </CardContent>
          </Card>

          <Card className="bg-white border-slate-200 lg:col-span-2">
            <CardHeader className="pb-2">
              <CardTitle className="font-heading text-lg">Inspector</CardTitle>
            </CardHeader>
            <CardContent>
              {!selected ? (
                <p className="text-sm text-slate-500 py-8 text-center">Select a pending proposal to review.</p>
              ) : (
                <div className="space-y-5">
                  <div>
                    <p className="text-xs uppercase tracking-wide text-slate-400 mb-1">Customer Ticket</p>
                    <div className="p-3 rounded-lg bg-slate-50 border border-slate-200 text-sm text-slate-800 whitespace-pre-wrap">
                      {selected.ticket_body}
                    </div>
                  </div>

                  <div>
                    <p className="text-xs uppercase tracking-wide text-slate-400 mb-1">
                      Proposed Draft ({selected.grounding_status || "unknown"})
                    </p>
                    <div className="p-3 rounded-lg bg-sky-50/40 border border-sky-200 text-sm text-slate-900 whitespace-pre-wrap">
                      {selected.draft_text || "(empty draft — insufficient evidence)"}
                    </div>
                    {selected.uncovered_aspects && (
                      <p className="text-xs text-amber-700 mt-1.5">Uncovered: {selected.uncovered_aspects}</p>
                    )}
                  </div>

                  <div>
                    <p className="text-xs uppercase tracking-wide text-slate-400 mb-1">
                      Cited Context ({selected.retrieved_chunks?.length || 0})
                    </p>
                    <div className="space-y-2 max-h-48 overflow-y-auto">
                      {(selected.retrieved_chunks || []).map((c: any) => (
                        <div key={c.id} className="p-2.5 rounded border border-slate-200 text-xs text-slate-600 bg-white">
                          {c.chunk_text}
                        </div>
                      ))}
                      {(!selected.retrieved_chunks || selected.retrieved_chunks.length === 0) && (
                        <p className="text-xs text-slate-500">No cited chunks.</p>
                      )}
                    </div>
                  </div>

                  <div className="flex flex-wrap gap-3 pt-2">
                    <Button
                      disabled={busy}
                      onClick={() => handleDecide(selected.ticket_id, "approve")}
                      className="bg-emerald-600 hover:bg-emerald-700 text-white gap-2"
                    >
                      <CheckCircle size={18} />
                      Approve & Send
                    </Button>
                    <Button
                      disabled={busy}
                      variant="destructive"
                      onClick={() => handleDecide(selected.ticket_id, "reject")}
                      className="gap-2"
                    >
                      <XCircle size={18} />
                      Reject
                    </Button>
                  </div>
                </div>
              )}
            </CardContent>
          </Card>
        </div>
      </div>
    </DashboardShell>
  );
}
