"use client";

import { useEffect, useState } from "react";
import { ArrowsClockwise, Trash, UploadSimple } from "@phosphor-icons/react";
import { DashboardShell } from "@/components/dashboard-shell";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { api } from "@/lib/api";

export default function KnowledgeBasePage() {
  const [docs, setDocs] = useState<any[]>([]);
  const [title, setTitle] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const [message, setMessage] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function refresh() {
    const res = await api.listDocuments();
    setDocs(res.documents || []);
  }

  useEffect(() => {
    refresh().catch(() => {});
  }, []);

  async function handleUpload(e: React.FormEvent) {
    e.preventDefault();
    if (!file || !title.trim()) return;
    setBusy(true);
    setMessage(null);
    try {
      const res = await api.uploadDocument(title.trim(), file);
      setTitle("");
      setFile(null);
      setMessage(`Uploaded! Created ${res.chunks_created} embedded chunk(s).`);
      await refresh();
    } catch (err: any) {
      setMessage(err.message);
    } finally {
      setBusy(false);
    }
  }

  async function handleReembed(doc: any, newFile: File) {
    setBusy(true);
    setMessage(null);
    try {
      const res = await api.updateDocument(doc.id, doc.title, newFile);
      setMessage(
        `Re-embedded "${doc.title}" (${res.chunks_created} chunks). Eval regression: ${
          res.eval_run?.passed ? "passed" : "warning"
        }.`
      );
      await refresh();
    } catch (err: any) {
      setMessage(err.message);
    } finally {
      setBusy(false);
    }
  }

  async function handleDelete(docId: string) {
    setBusy(true);
    setMessage(null);
    try {
      await api.deleteDocument(docId);
      setMessage("Document and all its chunks deleted.");
      await refresh();
    } catch (err: any) {
      setMessage(err.message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <DashboardShell>
      <div className="space-y-6">
        <div>
          <h1 className="font-heading text-3xl text-slate-900">Knowledge Base</h1>
          <p className="text-sm text-slate-500">Upload, re-embed, and delete tenant documentation.</p>
        </div>

        {message && (
          <Alert className="bg-white border-sky-200">
            <AlertDescription>{message}</AlertDescription>
          </Alert>
        )}

        <Card className="bg-white border-slate-200">
          <CardHeader>
            <CardTitle className="font-heading text-lg">Upload Document</CardTitle>
          </CardHeader>
          <CardContent>
            <form onSubmit={handleUpload} className="grid grid-cols-1 md:grid-cols-3 gap-4 items-end">
              <div className="space-y-1.5">
                <Label htmlFor="doc-title">Title</Label>
                <Input
                  id="doc-title"
                  value={title}
                  onChange={(e) => setTitle(e.target.value)}
                  placeholder="Billing & Rate Limit Guide"
                  required
                />
              </div>
              <div className="space-y-1.5">
                <Label htmlFor="doc-file">File (.txt, .pdf, .docx)</Label>
                <Input
                  id="doc-file"
                  type="file"
                  accept=".txt,.pdf,.docx"
                  onChange={(e) => setFile(e.target.files?.[0] || null)}
                  required
                />
              </div>
              <Button type="submit" disabled={busy} className="bg-sky-600 hover:bg-sky-700 text-white gap-2">
                <UploadSimple size={18} />
                Upload & Embed
              </Button>
            </form>
          </CardContent>
        </Card>

        <Card className="bg-white border-slate-200">
          <CardHeader>
            <CardTitle className="font-heading text-lg">Indexed Documents ({docs.length})</CardTitle>
          </CardHeader>
          <CardContent>
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>Title</TableHead>
                  <TableHead>Chunks</TableHead>
                  <TableHead className="text-right">Actions</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {docs.map((doc) => (
                  <TableRow key={doc.id}>
                    <TableCell className="font-medium text-slate-900">{doc.title}</TableCell>
                    <TableCell>
                      <Badge variant="secondary">{doc.chunk_count}</Badge>
                    </TableCell>
                    <TableCell className="text-right space-x-2">
                      <input
                        id={`reembed-${doc.id}`}
                        type="file"
                        accept=".txt,.pdf,.docx"
                        className="hidden"
                        onChange={(e) => {
                          const f = e.target.files?.[0];
                          if (f) handleReembed(doc, f);
                        }}
                      />
                      <Button
                        type="button"
                        variant="outline"
                        size="sm"
                        disabled={busy}
                        onClick={() => document.getElementById(`reembed-${doc.id}`)?.click()}
                        className="gap-1.5"
                      >
                        <ArrowsClockwise size={15} />
                        Re-embed
                      </Button>
                      <Button
                        variant="ghost"
                        size="sm"
                        disabled={busy}
                        onClick={() => handleDelete(doc.id)}
                        className="text-red-600 hover:text-red-700 hover:bg-red-50"
                      >
                        <Trash size={16} />
                      </Button>
                    </TableCell>
                  </TableRow>
                ))}
                {docs.length === 0 && (
                  <TableRow>
                    <TableCell colSpan={3} className="text-center text-slate-500 py-6">
                      No documents uploaded yet.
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
