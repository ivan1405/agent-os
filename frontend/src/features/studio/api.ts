/** Studio API on contracts/http/studio/v1 (generated types). */
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, idempotencyKey } from "@/lib/api/client";
import type { studio } from "@/lib/api/generated";
import { useTenantKey } from "@/lib/api/queryKeys";
import type { Page } from "@/lib/api/types";

type S = studio.components["schemas"];
export type Draft = S["Draft"];
export type DraftSummary = S["DraftSummary"];
export type DraftCreate = S["DraftCreate"];
export type DraftPatch = S["DraftPatch"];
export type StudioOptions = S["Options"];
export type Publication = S["Publication"];
export type DraftVisibility = Draft["visibility"];

/** The studio's ETag for a draft is its revision in quotes. */
const ifMatch = (revision: number) => ({ "If-Match": `"${revision}"` });

export function useStudioOptions() {
  const key = useTenantKey();
  return useQuery({
    queryKey: key("studio", "options"),
    queryFn: ({ signal }) => api<StudioOptions>("/api/v1/studio/options", { signal }),
    staleTime: 5 * 60_000,
  });
}

function useDraftPage<T>(select: (page: Page<DraftSummary>) => T, enabled = true) {
  const key = useTenantKey();
  return useQuery({
    queryKey: key("studio", "drafts"),
    queryFn: ({ signal }) =>
      api<Page<DraftSummary>>("/api/v1/studio/drafts", { query: { limit: 100 }, signal }),
    select,
    enabled,
  });
}

const whole = (page: Page<DraftSummary>) => page;

export function useDrafts() {
  return useDraftPage(whole);
}

/** The draft that publishes an agent, if the caller can see it. */
export function useDraftForAgent(agentId: string, enabled = true) {
  return useDraftPage((page) => page.items.find((d) => d.agent_id === agentId) ?? null, enabled);
}

export function useDraft(draftId: string) {
  const key = useTenantKey();
  return useQuery({
    queryKey: key("studio", "draft", draftId),
    queryFn: ({ signal }) =>
      api<Draft>(`/api/v1/studio/drafts/${encodeURIComponent(draftId)}`, { signal }),
  });
}

export function useCreateDraft() {
  const key = useTenantKey();
  const client = useQueryClient();
  return useMutation({
    mutationFn: (body: DraftCreate) =>
      api<Draft>("/api/v1/studio/drafts", { method: "POST", body }),
    onSuccess: () => client.invalidateQueries({ queryKey: key("studio", "drafts") }),
  });
}

export function useSaveDraft(draftId: string) {
  const key = useTenantKey();
  const client = useQueryClient();
  return useMutation({
    mutationFn: ({ revision, patch }: { revision: number; patch: DraftPatch }) =>
      api<Draft>(`/api/v1/studio/drafts/${encodeURIComponent(draftId)}`, {
        method: "PATCH",
        body: patch,
        headers: ifMatch(revision),
      }),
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
    mutationFn: ({ revision }: { revision: number }) =>
      api<Publication>(`/api/v1/studio/drafts/${encodeURIComponent(draftId)}/publish`, {
        method: "POST",
        headers: { ...ifMatch(revision), "Idempotency-Key": idempotencyKey() },
      }),
    onSuccess: () =>
      Promise.all([
        client.invalidateQueries({ queryKey: key("studio") }),
        client.invalidateQueries({ queryKey: key("registry") }),
      ]),
  });
}

export function useDraftVersions(draftId: string, enabled = true) {
  const key = useTenantKey();
  return useQuery({
    queryKey: key("studio", "versions", draftId),
    queryFn: ({ signal }) =>
      api<Page<Publication>>(`/api/v1/studio/drafts/${encodeURIComponent(draftId)}/versions`, {
        query: { limit: 100 },
        signal,
      }),
    enabled,
  });
}
