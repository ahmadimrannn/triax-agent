"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { apiClient } from "./client";
import type { ReviewQueueItem, TenantConfig } from "./types";

export const queryKeys = {
  me: ["me"] as const,
  reviewQueue: ["reviewQueue"] as const,
  tickets: (limit = 100) => ["tickets", limit] as const,
  ticketDetail: (id: string) => ["ticketDetail", id] as const,
  documents: ["documents"] as const,
  config: ["config"] as const,
  usage: (startDate?: string, endDate?: string) => ["usage", startDate ?? "", endDate ?? ""] as const,
  evals: ["evals"] as const,
  integrations: ["integrations"] as const,
  team: ["team"] as const,
};

export function useMe() {
  return useQuery({
    queryKey: queryKeys.me,
    queryFn: apiClient.me,
  });
}

export function useReviewQueue() {
  return useQuery({
    queryKey: queryKeys.reviewQueue,
    queryFn: apiClient.getReviewQueue,
  });
}

export function useDecideReview() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ ticketId, action }: { ticketId: string; action: "approve" | "reject" }) =>
      apiClient.decideReview(ticketId, action),
    onMutate: async ({ ticketId }) => {
      await qc.cancelQueries({ queryKey: queryKeys.reviewQueue });
      const prev = qc.getQueryData<{ items: ReviewQueueItem[] }>(queryKeys.reviewQueue);
      if (prev) {
        qc.setQueryData<{ items: ReviewQueueItem[] }>(queryKeys.reviewQueue, {
          items: prev.items.filter((item) => item.ticket_id !== ticketId),
        });
      }
      return { prev };
    },
    onError: (_err, _vars, ctx) => {
      if (ctx?.prev) {
        qc.setQueryData(queryKeys.reviewQueue, ctx.prev);
      }
    },
    onSettled: () => {
      qc.invalidateQueries({ queryKey: queryKeys.reviewQueue });
      qc.invalidateQueries({ queryKey: ["tickets"] });
      qc.invalidateQueries({ queryKey: ["usage"] });
    },
  });
}

export function useTickets(limit = 100) {
  return useQuery({
    queryKey: queryKeys.tickets(limit),
    queryFn: () => apiClient.listTickets(limit),
  });
}

export function useTicketDetail(ticketId: string) {
  return useQuery({
    queryKey: queryKeys.ticketDetail(ticketId),
    queryFn: () => apiClient.getTicketDetail(ticketId),
    enabled: Boolean(ticketId),
  });
}

export function useSubmitTicket() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (ticketText: string) => apiClient.submitTicket(ticketText),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: queryKeys.reviewQueue });
      qc.invalidateQueries({ queryKey: ["tickets"] });
      qc.invalidateQueries({ queryKey: ["usage"] });
    },
  });
}

export function useDocuments() {
  return useQuery({
    queryKey: queryKeys.documents,
    queryFn: apiClient.listDocuments,
  });
}

export function useUploadDocument() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ title, file }: { title: string; file: File }) =>
      apiClient.uploadDocument(title, file),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: queryKeys.documents });
    },
  });
}

export function useUpdateDocument() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ docId, title, file }: { docId: string; title: string; file: File }) =>
      apiClient.updateDocument(docId, title, file),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: queryKeys.documents });
      qc.invalidateQueries({ queryKey: queryKeys.evals });
    },
  });
}

export function useDeleteDocument() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (docId: string) => apiClient.deleteDocument(docId),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: queryKeys.documents });
      qc.invalidateQueries({ queryKey: queryKeys.evals });
    },
  });
}

export function useConfig() {
  return useQuery({
    queryKey: queryKeys.config,
    queryFn: apiClient.getConfig,
  });
}

export function useUpdateConfig() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (cfg: TenantConfig) => apiClient.updateConfig(cfg),
    onSettled: () => {
      qc.invalidateQueries({ queryKey: queryKeys.config });
      qc.invalidateQueries({ queryKey: queryKeys.evals });
    },
  });
}

export function useUsage(startDate?: string, endDate?: string) {
  return useQuery({
    queryKey: queryKeys.usage(startDate, endDate),
    queryFn: () => apiClient.getUsage(startDate, endDate),
  });
}

export function useEvals() {
  return useQuery({
    queryKey: queryKeys.evals,
    queryFn: apiClient.listEvals,
  });
}

export function useIntegrations() {
  return useQuery({
    queryKey: queryKeys.integrations,
    queryFn: apiClient.listIntegrations,
  });
}

export function useTeam() {
  return useQuery({
    queryKey: queryKeys.team,
    queryFn: apiClient.listTeam,
  });
}
