async function apiFetch<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers = new Headers(init.headers);
  if (!(init.body instanceof FormData) && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }

  const normalizedPath = path.startsWith("/") ? path : `/${path}`;
  const resp = await fetch(`/api/backend${normalizedPath}`, {
    ...init,
    headers,
    credentials: "include",
  });

  const data = await resp.json().catch(() => ({}));
  if (!resp.ok) {
    const err = new Error(
      typeof data?.detail === "string"
        ? data.detail
        : data?.detail?.message || `Request failed (${resp.status})`
    ) as Error & { detail?: unknown; status?: number };
    err.detail = data?.detail;
    err.status = resp.status;
    throw err;
  }
  return data as T;
}

export const api = {
  me: () => apiFetch<{ id: string; email: string; name: string; tenant_id: string; tenant_name: string }>("/auth/me"),
  getReviewQueue: () => apiFetch<{ items: any[] }>("/dashboard/review-queue"),
  decideReview: (ticketId: string, action: "approve" | "reject") =>
    apiFetch<{ ok: boolean; status: string }>(`/dashboard/review-queue/${ticketId}/decide`, {
      method: "POST",
      body: JSON.stringify({ action }),
    }),
  listTickets: () => apiFetch<{ tickets: any[] }>("/dashboard/tickets"),
  submitTicket: (ticketText: string) =>
    apiFetch<{ ticket_id: string; gate_decision: any; issues: any[] }>("/dashboard/tickets", {
      method: "POST",
      body: JSON.stringify({ ticket_text: ticketText }),
    }),
  listDocuments: () => apiFetch<{ documents: any[] }>("/dashboard/documents"),
  uploadDocument: (title: string, file: File) => {
    const fd = new FormData();
    fd.append("title", title);
    fd.append("file", file);
    return apiFetch<{ document_id: string; chunks_created: number }>("/dashboard/documents", {
      method: "POST",
      body: fd,
    });
  },
  updateDocument: (docId: string, title: string, file: File) => {
    const fd = new FormData();
    fd.append("title", title);
    fd.append("file", file);
    return apiFetch<{ document_id: string; chunks_created: number; eval_run: any }>(`/dashboard/documents/${docId}`, {
      method: "PUT",
      body: fd,
    });
  },
  deleteDocument: (docId: string) =>
    apiFetch<{ deleted: boolean; eval_run: any }>(`/dashboard/documents/${docId}`, { method: "DELETE" }),
  getConfig: () => apiFetch<any>("/dashboard/config"),
  updateConfig: (cfg: any) =>
    apiFetch<{ config: any; eval_run: any }>("/dashboard/config", {
      method: "PUT",
      body: JSON.stringify(cfg),
    }),
  getUsage: (startDate?: string, endDate?: string) => {
    const q = new URLSearchParams();
    if (startDate) q.set("start_date", startDate);
    if (endDate) q.set("end_date", endDate);
    const qs = q.toString();
    return apiFetch<any>(`/dashboard/usage${qs ? `?${qs}` : ""}`);
  },
  listEvals: () => apiFetch<{ eval_runs: any[] }>("/dashboard/evals"),
};
