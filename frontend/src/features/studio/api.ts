/** Studio and model-gateway APIs. Provisional until their OpenAPI contracts are published. */
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "@/lib/api/client";
import { useTenantKey } from "@/lib/api/queryKeys";
import type { Page } from "@/lib/api/types";
import type { AgentStatus, PersonRef } from "@/features/registry/api";

export interface ToolGrant {
  name: string;
  description: string;
  access: "read" | "write" | "external";
  approval: "approved" | "needs_approval";
  enabled: boolean;
}

export interface AgentDefinition {
  description: string;
  instructions: string;
  model: string;
  fallback: string | null;
  tools: ToolGrant[];
  input_schema: string;
}

export interface SavedCase {
  id: string;
  name: string;
  input: string;
}

export interface Draft {
  id: string;
  agent_id: string;
  name: string;
  team: string;
  owner: PersonRef;
  /** The version this draft publishes as, e.g. "v4". */
  draft_version: string;
  base_version: string | null;
  /** Optimistic-concurrency revision; saves send it back and get 409 when stale. */
  revision: number;
  definition: AgentDefinition;
  requires_approval: boolean;
  saved_cases: SavedCase[];
  updated_at: string;
  updated_by: string;
}

export interface DraftSummary {
  id: string;
  agent_id: string;
  name: string;
  team: string;
  owner: PersonRef;
  draft_version: string;
  base_version: string | null;
  status: AgentStatus;
  updated_at: string;
}

export interface ModelOption {
  id: string;
  provider: string;
  /** False when live inference is off for the tenant; runs use the deterministic local provider. */
  live: boolean;
}

export function useDrafts() {
  const key = useTenantKey();
  return useQuery({
    queryKey: key("studio", "drafts"),
    queryFn: ({ signal }) => api<Page<DraftSummary>>("/api/v1/studio/drafts", { signal }),
  });
}

export function useDraft(draftId: string) {
  const key = useTenantKey();
  return useQuery({
    queryKey: key("studio", "draft", draftId),
    queryFn: ({ signal }) =>
      api<Draft>(`/api/v1/studio/drafts/${encodeURIComponent(draftId)}`, { signal }),
    staleTime: Infinity,
  });
}

export function useCreateDraft() {
  const key = useTenantKey();
  const client = useQueryClient();
  return useMutation({
    mutationFn: (body: { name: string; team: string; description: string }) =>
      api<Draft>("/api/v1/studio/drafts", { method: "POST", body }),
    onSuccess: () => client.invalidateQueries({ queryKey: key("studio", "drafts") }),
  });
}

export function useSaveDraft(draftId: string) {
  const key = useTenantKey();
  const client = useQueryClient();
  return useMutation({
    mutationFn: (body: { revision: number; definition: AgentDefinition }) =>
      api<Draft>(`/api/v1/studio/drafts/${encodeURIComponent(draftId)}`, { method: "PUT", body }),
    onSuccess: (draft) => {
      client.setQueryData(key("studio", "draft", draftId), draft);
      void client.invalidateQueries({ queryKey: key("studio", "drafts") });
    },
  });
}

export function usePublishDraft(draftId: string) {
  const key = useTenantKey();
  const client = useQueryClient();
  return useMutation({
    mutationFn: (body: { revision: number }) =>
      api<{ version: string; digest: string; approval_request_id: string | null; draft: Draft }>(
        `/api/v1/studio/drafts/${encodeURIComponent(draftId)}/publish`,
        { method: "POST", body },
      ),
    onSuccess: (result) => {
      client.setQueryData(key("studio", "draft", draftId), result.draft);
      void client.invalidateQueries({ queryKey: key("registry") });
      void client.invalidateQueries({ queryKey: key("governance") });
    },
  });
}

export function useModels(enabled: boolean) {
  const key = useTenantKey();
  return useQuery({
    queryKey: key("model-gateway", "models"),
    queryFn: ({ signal }) => api<{ items: ModelOption[] }>("/api/v1/models", { signal }),
    enabled,
    staleTime: 5 * 60_000,
  });
}
