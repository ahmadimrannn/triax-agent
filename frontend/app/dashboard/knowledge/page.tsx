"use client";

import { useCallback, useMemo, useRef, useState } from "react";
import type { ColumnDef } from "@tanstack/react-table";
import {
  BookOpen,
  FileText,
  UploadCloud,
  CheckCircle2,
  MoreHorizontal,
  RefreshCw,
  Trash2,
  AlertTriangle,
} from "lucide-react";
import { toast } from "sonner";
import { DataTable } from "@/components/dashboard/data-table";
import { EmptyState } from "@/components/dashboard/empty-state";
import { ErrorState } from "@/components/dashboard/error-state";
import { PageHeader } from "@/components/dashboard/page-header";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from "@/components/ui/alert-dialog";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { Field, FieldLabel } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import {
  useDeleteDocument,
  useDocuments,
  useUpdateDocument,
  useUploadDocument,
} from "@/lib/api/queries";
import type { EvalRun, KnowledgeDocument } from "@/lib/api/types";
import { cn } from "@/lib/utils";
import { formatRelativeTime } from "@/lib/format";

export default function KnowledgePage() {
  const docs = useDocuments();
  const uploadMutation = useUploadDocument();
  const updateMutation = useUpdateDocument();
  const deleteMutation = useDeleteDocument();

  const [title, setTitle] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const [dragOver, setDragOver] = useState(false);
  const [uploadError, setUploadError] = useState<string | null>(null);
  const [lastEval, setLastEval] = useState<{
    label: string;
    evalRun: EvalRun;
  } | null>(null);
  const [deleteTarget, setDeleteTarget] = useState<KnowledgeDocument | null>(
    null,
  );
  const fileInputRef = useRef<HTMLInputElement | null>(null);

  async function handleUpload(e: React.FormEvent) {
    e.preventDefault();
    if (!file || !title.trim()) return;
    setUploadError(null);
    try {
      const res = await uploadMutation.mutateAsync({
        title: title.trim(),
        file,
      });
      toast.success(
        `Uploaded "${title.trim()}" (${res.chunks_created} chunks).`,
      );
      setTitle("");
      setFile(null);
      if (fileInputRef.current) fileInputRef.current.value = "";
    } catch (err) {
      const message = err instanceof Error ? err.message : "Upload failed.";
      setUploadError(message);
      toast.error(message);
    }
  }

  const handleReplace = useCallback(
    async (doc: KnowledgeDocument, newFile: File) => {
      try {
        const res = await updateMutation.mutateAsync({
          docId: doc.id,
          title: doc.title,
          file: newFile,
        });
        setLastEval({
          label: `Re-embedded "${doc.title}"`,
          evalRun: res.eval_run,
        });
        toast.success(`Updated "${doc.title}" (${res.chunks_created} chunks).`);
      } catch (err) {
        toast.error(err instanceof Error ? err.message : "Re-embed failed.");
      }
    },
    [updateMutation],
  );

  async function handleConfirmDelete() {
    if (!deleteTarget) return;
    try {
      const res = await deleteMutation.mutateAsync(deleteTarget.id);
      setLastEval({
        label: `Deleted "${deleteTarget.title}"`,
        evalRun: res.eval_run,
      });
      toast.success("Document and all its chunks deleted.");
      setDeleteTarget(null);
    } catch (err) {
      toast.error(err instanceof Error ? err.message : "Delete failed.");
    }
  }

  const columns = useMemo<ColumnDef<KnowledgeDocument>[]>(
    () => [
      {
        accessorKey: "title",
        header: "Title",
        cell: ({ row }) => (
          <span className="knowledge-document-title">
            <FileText aria-hidden="true" />
            {row.original.title}
          </span>
        ),
      },
      {
        accessorKey: "source",
        header: "Source",
        cell: ({ row }) => (
          <span className="text-muted-foreground">{row.original.source}</span>
        ),
      },
      {
        accessorKey: "created_at",
        header: "Uploaded",
        cell: ({ row }) =>
          row.original.created_at ? (
            <span title={new Date(row.original.created_at).toLocaleString()}>
              {formatRelativeTime(row.original.created_at)}
            </span>
          ) : (
            "Unknown"
          ),
      },
      {
        accessorKey: "chunk_count",
        header: "Chunks",
        cell: ({ row }) => (
          <span className="tabular-nums">{row.original.chunk_count}</span>
        ),
      },
      {
        id: "actions",
        header: "",
        cell: ({ row }) => {
          const doc = row.original;
          return (
            <div className="flex justify-end">
              <input
                id={`replace-${doc.id}`}
                type="file"
                accept=".txt,.pdf,.docx"
                className="sr-only"
                onChange={(e) => {
                  const f = e.target.files?.[0];
                  if (f) handleReplace(doc, f);
                }}
              />
              <DropdownMenu>
                <DropdownMenuTrigger
                  render={
                    <Button
                      variant="ghost"
                      size="icon-sm"
                      aria-label={`Actions for ${doc.title}`}
                    />
                  }
                >
                  <MoreHorizontal className="size-4" />
                </DropdownMenuTrigger>
                <DropdownMenuContent align="end">
                  <DropdownMenuItem
                    onClick={() =>
                      document.getElementById(`replace-${doc.id}`)?.click()
                    }
                  >
                    <RefreshCw className="mr-2 size-4" aria-hidden="true" />
                    Replace file
                  </DropdownMenuItem>
                  <DropdownMenuItem
                    variant="destructive"
                    onClick={() => setDeleteTarget(doc)}
                  >
                    <Trash2 className="mr-2 size-4" aria-hidden="true" />
                    Delete document
                  </DropdownMenuItem>
                </DropdownMenuContent>
              </DropdownMenu>
            </div>
          );
        },
      },
    ],
    [handleReplace],
  );

  return (
    <div className="space-y-6">
      <PageHeader
        title="Knowledge"
        description={
          docs.data
            ? `${docs.data.documents.length.toLocaleString()} documents, ${docs.data.documents.reduce((total, doc) => total + doc.chunk_count, 0).toLocaleString()} chunks.`
            : "Manage the documents used to draft replies."
        }
      />

      {lastEval && (
        <Alert
          variant={lastEval.evalRun?.passed ? "default" : "destructive"}
          className="bg-card"
        >
          {lastEval.evalRun?.passed ? (
            <CheckCircle2
              className="size-4 text-status-success"
              aria-hidden="true"
            />
          ) : (
            <AlertTriangle className="size-4" aria-hidden="true" />
          )}
          <AlertTitle>{lastEval.label}</AlertTitle>
          <AlertDescription className="text-xs">
            Regression check{" "}
            {lastEval.evalRun?.passed ? "passed" : "flagged a regression"}:{" "}
            {lastEval.evalRun?.candidate_correct ?? 0} correct,{" "}
            {lastEval.evalRun?.candidate_partial ?? 0} partial,{" "}
            {lastEval.evalRun?.candidate_wrong ?? 0} wrong.
          </AlertDescription>
        </Alert>
      )}

      <div className="knowledge-layout">
        <Card className="knowledge-upload">
          <CardHeader>
            <CardTitle className="text-base">Upload document</CardTitle>
            <CardDescription>
              Supports .txt, .pdf, and .docx files.
            </CardDescription>
          </CardHeader>
          <CardContent>
            <form onSubmit={handleUpload} className="space-y-4">
              <div className="space-y-4">
                <Field>
                  <div
                    onDragOver={(e) => {
                      e.preventDefault();
                      setDragOver(true);
                    }}
                    onDragLeave={() => setDragOver(false)}
                    onDrop={(e) => {
                      e.preventDefault();
                      setDragOver(false);
                      const dropped = e.dataTransfer.files?.[0];
                      if (dropped) {
                        setFile(dropped);
                        if (!title)
                          setTitle(dropped.name.replace(/\.[^.]+$/, ""));
                      }
                    }}
                    className={cn(
                      "knowledge-dropzone",
                      dragOver
                        ? "border-primary bg-primary/5"
                        : "border-border",
                    )}
                  >
                    <UploadCloud
                      aria-hidden="true"
                      className="knowledge-drop-icon"
                    />
                    <p>
                      {file ? file.name : "Drop a file here or"}{" "}
                      <FieldLabel
                        htmlFor="doc-file"
                        className="knowledge-browse"
                      >
                        {file ? "Change file" : "browse"}
                      </FieldLabel>
                    </p>
                    <span className="text-xs text-muted-foreground">
                      TXT, PDF or DOCX
                    </span>
                    <Input
                      ref={fileInputRef}
                      id="doc-file"
                      type="file"
                      accept=".txt,.pdf,.docx"
                      className="sr-only"
                      onChange={(e) => {
                        const f = e.target.files?.[0] ?? null;
                        setFile(f);
                        if (f && !title)
                          setTitle(f.name.replace(/\.[^.]+$/, ""));
                      }}
                      required={!file}
                    />
                  </div>
                </Field>

                <Field>
                  <FieldLabel htmlFor="doc-title">Document title</FieldLabel>
                  <Input
                    id="doc-title"
                    value={title}
                    onChange={(e) => setTitle(e.target.value)}
                    placeholder="e.g. Billing & Refund Policy"
                    required
                  />
                </Field>
              </div>

              {uploadMutation.isPending && (
                <p role="status" className="text-sm text-muted-foreground">
                  Uploading and indexing {file?.name}
                </p>
              )}
              {uploadError && (
                <p role="alert" className="text-sm text-destructive">
                  {uploadError}
                </p>
              )}
              <Button
                type="submit"
                disabled={uploadMutation.isPending || !file || !title.trim()}
                className="w-full gap-2"
              >
                {uploadMutation.isPending ? "Embedding..." : "Upload & embed"}
              </Button>
            </form>
          </CardContent>
        </Card>

        <div className="min-w-0 space-y-4">
          {docs.isError && (
            <ErrorState
              message={docs.error.message}
              onRetry={() => docs.refetch()}
            />
          )}

          {docs.isPending ? (
            <Skeleton className="h-64 rounded-xl" />
          ) : !docs.data?.documents?.length ? (
            <EmptyState
              icon={BookOpen}
              title="No documents yet"
              description="Upload your first help article or policy PDF so Triax can cite it."
            />
          ) : (
            <DataTable
              columns={columns}
              data={docs.data.documents}
              searchPlaceholder="Filter documents..."
              caption="Indexed knowledge base documents"
            />
          )}
        </div>
      </div>

      <AlertDialog
        open={Boolean(deleteTarget)}
        onOpenChange={(o) => !o && setDeleteTarget(null)}
      >
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>
              Delete &ldquo;{deleteTarget?.title}&rdquo;?
            </AlertDialogTitle>
            <AlertDialogDescription>
              This permanently removes the document and all{" "}
              {deleteTarget?.chunk_count ?? 0} embedded chunks, and runs a
              regression check.
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>Cancel</AlertDialogCancel>
            <AlertDialogAction
              onClick={handleConfirmDelete}
              className="bg-destructive text-primary-foreground hover:bg-destructive/90"
            >
              {deleteMutation.isPending ? "Deleting..." : "Delete"}
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </div>
  );
}
