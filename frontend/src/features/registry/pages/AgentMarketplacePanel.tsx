import { useMutation } from "@tanstack/react-query";
import { Share2 } from "lucide-react";
import { Link } from "react-router";
import { StatusPill } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { Panel, PanelHeader } from "@/components/ui/Panel";
import { QueryView } from "@/components/ui/QueryView";
import { InlineNotice, LoadingState } from "@/components/ui/States";
import { useApprovalRequirements } from "@/features/identity/api";
import { useAgentListing, usePublishListing, useWithdrawListing } from "@/features/marketplace/api";
import { isApiError } from "@/lib/api/client";
import { errorMessage, fieldErrors } from "@/lib/api/errors";
import { useCan } from "@/lib/capabilities/CapabilitiesProvider";
import { useSetAgentVisibility, type Agent } from "../api";

function useAgentMarketplaceShare(agent: Agent) {
  const canManage = useCan("marketplace.listings.manage");
  const canManageVisibility = useCan("registry.agents.manage");
  const canReadRequirements = useCan("identity.approvals.read");
  const canShare = canManage && (agent.visibility === "tenant" || canManageVisibility);
  const listingQuery = useAgentListing(agent.id);
  const listing = listingQuery.data;
  const isPublished = listing?.status === "published";
  const needsListing = !isPublished;
  const needsVisibility = agent.visibility !== "tenant";
  const hasVersion = agent.latest_version !== null;
  const canList = hasVersion && (agent.lifecycle === "active" || agent.lifecycle === "deprecated");
  const approvalRequirements = useApprovalRequirements(
    canShare && canReadRequirements && needsListing && canList,
  );
  const publish = usePublishListing();
  const setVisibility = useSetAgentVisibility();
  const withdraw = useWithdrawListing();
  const share = useMutation({
    mutationFn: async () => {
      publish.reset();
      setVisibility.reset();
      withdraw.reset();
      if (needsListing) {
        await publish.mutateAsync({ agent_id: agent.id, category: listing?.category ?? "other" });
      }
      if (needsVisibility) {
        await setVisibility.mutateAsync({ agent, visibility: "tenant" });
      }
    },
  });
  const approvalBlocked =
    isApiError(publish.error, "forbidden") && Boolean(fieldErrors(publish.error).approval);
  const approvalRequired =
    approvalBlocked || approvalRequirements.data?.required_actions.includes("agent.list");

  return {
    canManage,
    canShare,
    listingQuery,
    isPublished,
    needsListing,
    needsVisibility,
    hasVersion,
    canList,
    share,
    withdraw,
    approvalBlocked,
    approvalRequired,
    setVisibility,
  };
}

function ApprovalNotice({ blocked, version }: { blocked: boolean; version: number | null }) {
  return (
    <InlineNotice tone={blocked ? "warn" : "neutral"}>
      {blocked ? "Approval needed" : "Approval required"} to list v{version}.{" "}
      <Link to="/approvals" className="underline">
        Go to Approvals
      </Link>
    </InlineNotice>
  );
}

export function AgentShareAction({ agent }: { agent: Agent }) {
  const flow = useAgentMarketplaceShare(agent);
  if (flow.isPublished && !flow.needsVisibility) return <StatusPill tone="ok">Shared</StatusPill>;
  if (!flow.canShare) return null;
  if (flow.listingQuery.isError)
    return <InlineNotice tone="bad">{errorMessage(flow.listingQuery.error)}</InlineNotice>;
  return (
    <div className="flex flex-col items-start gap-2">
      <Button
        size="sm"
        icon={<Share2 aria-hidden="true" />}
        loading={flow.share.isPending}
        disabled={!flow.canList || !flow.listingQuery.isSuccess}
        aria-label={`Share ${agent.name} to marketplace`}
        title={
          !flow.canList
            ? "Publish an active or deprecated agent version before sharing."
            : flow.needsVisibility
              ? "Share to Marketplace and make visible to your organization"
              : "Share to Marketplace"
        }
        onClick={() => flow.share.mutate()}
      >
        Share
      </Button>
      {flow.needsListing && flow.canList && flow.approvalRequired ? (
        <ApprovalNotice blocked={flow.approvalBlocked} version={agent.latest_version} />
      ) : null}
      {flow.share.isError && !flow.approvalBlocked ? (
        <InlineNotice tone="bad">
          {flow.setVisibility.isError ? "The listing exists, but visibility wasn't changed. " : ""}
          {errorMessage(flow.share.error)}
        </InlineNotice>
      ) : null}
    </div>
  );
}

export function AgentMarketplacePanel({ agent }: { agent: Agent }) {
  const {
    canManage,
    canShare,
    listingQuery,
    isPublished,
    needsListing,
    needsVisibility,
    hasVersion,
    canList,
    share,
    withdraw,
    approvalBlocked,
    approvalRequired,
    setVisibility,
  } = useAgentMarketplaceShare(agent);
  return (
    <Panel aria-labelledby="agent-marketplace">
      <PanelHeader id="agent-marketplace" title="Marketplace" />
      <div className="flex flex-col items-start gap-3 p-4">
        <QueryView
          query={listingQuery}
          moduleName="Marketplace"
          loading={<LoadingState label="Loading listing" rows={1} />}
          compact
        >
          {(current) => (
            <>
              <StatusPill tone={isPublished ? "ok" : "neutral"}>
                {isPublished ? "Published" : current ? "Withdrawn" : "Not listed"}
              </StatusPill>
              {canShare && (needsListing || needsVisibility) ? (
                <>
                  {!canList ? (
                    <p className="text-sm text-muted">
                      {!hasVersion
                        ? "Publish an agent version before sharing it to the marketplace."
                        : "Only active or deprecated agents can be listed."}
                    </p>
                  ) : needsVisibility ? (
                    <p className="text-sm text-muted">
                      Sharing makes this agent visible to everyone in your organization.
                    </p>
                  ) : null}
                  <Button
                    variant="primary"
                    loading={share.isPending}
                    disabled={!canList || withdraw.isPending}
                    onClick={() => share.mutate()}
                  >
                    Share to marketplace
                  </Button>
                </>
              ) : null}
              {canManage && isPublished && current ? (
                <Button
                  loading={withdraw.isPending}
                  disabled={share.isPending}
                  onClick={() => {
                    share.reset();
                    withdraw.mutate(current.id);
                  }}
                >
                  Withdraw
                </Button>
              ) : null}
              {needsListing && canList && approvalRequired ? (
                <ApprovalNotice blocked={approvalBlocked} version={agent.latest_version} />
              ) : null}
              {share.isError && !approvalBlocked ? (
                <InlineNotice tone="bad">
                  {setVisibility.isError
                    ? "The listing exists, but visibility wasn't changed. "
                    : ""}
                  {errorMessage(share.error)}
                </InlineNotice>
              ) : null}
              {withdraw.isError ? (
                <InlineNotice tone="bad">{errorMessage(withdraw.error)}</InlineNotice>
              ) : null}
            </>
          )}
        </QueryView>
      </div>
    </Panel>
  );
}
