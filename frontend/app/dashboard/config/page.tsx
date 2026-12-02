"use client";

import { useEffect, useState } from "react";
import { CheckCircle, FloppyDisk, WarningCircle } from "@phosphor-icons/react";
import { DashboardShell } from "@/components/dashboard-shell";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Slider } from "@/components/ui/slider";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { api } from "@/lib/api";

export default function ConfigPage() {
  const [cfg, setCfg] = useState<any | null>(null);
  const [categoriesText, setCategoriesText] = useState("");
  const [blockedText, setBlockedText] = useState("");
  const [evalRuns, setEvalRuns] = useState<any[]>([]);
  const [status, setStatus] = useState<{ type: "ok" | "err"; text: string } | null>(null);
  const [saving, setSaving] = useState(false);

  async function loadAll() {
    const [c, e] = await Promise.all([api.getConfig(), api.listEvals()]);
    setCfg(c);
    setCategoriesText((c.categories || []).join(", "));
    setBlockedText((c.never_auto_send_categories || []).join(", "));
    setEvalRuns(e.eval_runs || []);
  }

  useEffect(() => {
    loadAll().catch(() => {});
  }, []);

  async function handleSave(e: React.FormEvent) {
    e.preventDefault();
    if (!cfg) return;
    setSaving(true);
    setStatus(null);
    const payload = {
      ...cfg,
      categories: categoriesText.split(",").map((s) => s.trim()).filter(Boolean),
      never_auto_send_categories: blockedText.split(",").map((s) => s.trim()).filter(Boolean),
    };
    try {
      const res = await api.updateConfig(payload);
      setStatus({
        type: "ok",
        text: `Config saved! Regression eval passed (${res.eval_run.candidate_correct} correct, ${res.eval_run.candidate_wrong} wrong).`,
      });
      await loadAll();
    } catch (err: any) {
      setStatus({ type: "err", text: err.message || "Config blocked by regression eval." });
      await api.listEvals().then((e) => setEvalRuns(e.eval_runs || [])).catch(() => {});
    } finally {
      setSaving(false);
    }
  }

  return (
    <DashboardShell>
      <div className="space-y-6">
        <div>
          <h1 className="font-heading text-3xl text-slate-900">Config & Regression Evals</h1>
          <p className="text-sm text-slate-500">Changes are validated against your eval suite before going live.</p>
        </div>

        {status && (
          <Alert variant={status.type === "err" ? "destructive" : "default"} className="bg-white">
            <AlertDescription className="flex items-center gap-2">
              {status.type === "ok" ? <CheckCircle size={18} className="text-emerald-600" /> : <WarningCircle size={18} />}
              {status.text}
            </AlertDescription>
          </Alert>
        )}

        {cfg && (
          <Card className="bg-white border-slate-200">
            <CardHeader>
              <CardTitle className="font-heading text-lg">Tenant Pipeline Settings</CardTitle>
            </CardHeader>
            <CardContent>
              <form onSubmit={handleSave} className="space-y-6">
                <div className="grid grid-cols-1 md:grid-cols-3 gap-6">
                  <div className="space-y-2">
                    <Label>Auto-send max distance: {cfg.auto_send_max_distance}</Label>
                    <Slider
                      value={[cfg.auto_send_max_distance]}
                      min={0.1}
                      max={1.0}
                      step={0.05}
                      onValueChange={(v) => setCfg({ ...cfg, auto_send_max_distance: Array.isArray(v) ? v[0] : v })}
                    />
                  </div>
                  <div className="space-y-2">
                    <Label>Retrieval max distance: {cfg.retrieval_max_distance}</Label>
                    <Slider
                      value={[cfg.retrieval_max_distance]}
                      min={0.2}
                      max={1.0}
                      step={0.05}
                      onValueChange={(v) => setCfg({ ...cfg, retrieval_max_distance: Array.isArray(v) ? v[0] : v })}
                    />
                  </div>
                  <div className="space-y-2">
                    <Label>Retrieval top-K: {cfg.retrieval_top_k}</Label>
                    <Slider
                      value={[cfg.retrieval_top_k]}
                      min={1}
                      max={15}
                      step={1}
                      onValueChange={(v) => setCfg({ ...cfg, retrieval_top_k: Array.isArray(v) ? v[0] : v })}
                    />
                  </div>
                </div>

                <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                  <div className="space-y-1.5">
                    <Label>Category Taxonomy (comma-separated)</Label>
                    <Input value={categoriesText} onChange={(e) => setCategoriesText(e.target.value)} />
                  </div>
                  <div className="space-y-1.5">
                    <Label>Never Auto-Send Categories</Label>
                    <Input value={blockedText} onChange={(e) => setBlockedText(e.target.value)} />
                  </div>
                </div>

                <Button type="submit" disabled={saving} className="bg-sky-600 hover:bg-sky-700 text-white gap-2">
                  <FloppyDisk size={18} />
                  {saving ? "Running Regression Eval..." : "Validate & Save Config"}
                </Button>
              </form>
            </CardContent>
          </Card>
        )}

        <Card className="bg-white border-slate-200">
          <CardHeader>
            <CardTitle className="font-heading text-lg">Recent Eval Runs</CardTitle>
          </CardHeader>
          <CardContent>
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>Trigger</TableHead>
                  <TableHead>Status</TableHead>
                  <TableHead>Correct</TableHead>
                  <TableHead>Partial</TableHead>
                  <TableHead>Wrong</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {evalRuns.map((run) => (
                  <TableRow key={run.id}>
                    <TableCell>{run.trigger_type}</TableCell>
                    <TableCell>
                      <Badge variant={run.passed ? "secondary" : "destructive"}>
                        {run.passed ? "passed" : "blocked"}
                      </Badge>
                    </TableCell>
                    <TableCell>{run.candidate_correct}</TableCell>
                    <TableCell>{run.candidate_partial}</TableCell>
                    <TableCell>{run.candidate_wrong}</TableCell>
                  </TableRow>
                ))}
                {evalRuns.length === 0 && (
                  <TableRow>
                    <TableCell colSpan={5} className="text-center text-slate-500 py-6">
                      No eval runs recorded yet.
                    </TableCell>
                  </TableRow>
                )}
              </TableBody>
            </Table>
          </CardContent>
        </Card>
      </div>
    </DashboardShell>
  );
}
