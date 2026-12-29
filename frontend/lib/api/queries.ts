"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { apiClient } from "./client";
import type { TenantConfig } from "./types";

export const queryKeys = {
  me: ["me"] as const,
  reviewQueue: ["reviewQueue"] as const,
  reviewPreview: (ticketId: string) => ["reviewPreview", ticketId] as const,
  tickets: (limit = 100, status?: string) => ["tickets", limit, status ?? "all"] as const,
  ticketDetail: (id: string) => ["ticketDetail", id] as const,
  documents: ["documents"] as const,
  config: ["config"] as const,
  usage: (startDate?: string, endDate?: string) => ["usage", startDate ?? "", endDate ?? ""] as const,
  evals: ["evals"] as const,
  integrations: ["integrations"] as const,
  slackStatus: ["slackStatus"] as const,
  team: ["team"] as const,
};

export function useMe() {
  return useQuery({
    queryKey: queryKeys.me,
    queryFn: apiClient.me,
  });
}

export function useReviewQueue(options?: { enabled?: boolean }) {
  return useQuery({
    queryKey: queryKeys.reviewQueue,
    queryFn: apiClient.getReviewQueue,
    staleTime: 0,
    refetchOnWindowFocus: true,
    enabled: options?.enabled ?? true,
  });
}

export function useReviewPreview(ticketId: string | undefined) {
  return useQuery({
    queryKey: queryKeys.reviewPreview(ticketId ?? ""),
    queryFn: () => apiClient.getReviewPreview(ticketId!),
    enabled: Boolean(ticketId),
  });
}

export function useDecideReview() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({
      ticketId,
      issue_id,
      action,
      edited_text,
      reject_reason,
      review_ref,
    }: {
      ticketId: string;
      issue_id: string;
      action: "approve" | "reject";
      edited_text?: string;
      reject_reason?: string;
      review_ref?: string;
    }) => apiClient.decideReview(ticketId, { issue_id, action, edited_text, reject_reason, review_ref }),
    onSettled: (_data, _err, vars) => {
      qc.invalidateQueries({ queryKey: queryKeys.reviewQueue });
      qc.invalidateQueries({ queryKey: queryKeys.reviewPreview(vars.ticketId) });
      qc.invalidateQueries({ queryKey: ["tickets"] });
      qc.invalidateQueries({ queryKey: ["usage"] });
    },
  });
}

export function useTickets(limit = 100, status?: string) {
  return useQuery({
    queryKey: queryKeys.tickets(limit, status),
    queryFn: () => apiClient.listTickets(limit, status),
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
    mutationFn: ({cfg, confirmation}: {cfg: TenantConfig; confirmation?: string}) => apiClient.updateConfig(cfg, confirmation),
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

export function useSlackStatus() {
  return useQuery({
    queryKey: queryKeys.slackStatus,
    queryFn: apiClient.slackStatus,
  });
}

export function useSlackConnect() {
  return useMutation({
    mutationFn: apiClient.slackConnect,
  });
}

export function useSlackDisconnect() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: apiClient.slackDisconnect,
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: queryKeys.slackStatus });
      qc.invalidateQueries({ queryKey: queryKeys.integrations });
    },
  });
}

export function useSlackSettingsUpdate() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: apiClient.slackUpdateSettings,
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: queryKeys.slackStatus });
      qc.invalidateQueries({ queryKey: queryKeys.integrations });
    },
  });
}

export function useSlackTestReviewChannel() {
  return useMutation({
    mutationFn: apiClient.slackTestReviewChannel,
  });
}

export function useTeam() {
  return useQuery({
    queryKey: queryKeys.team,
    queryFn: apiClient.listTeam,
  });
}
