import { useMutation } from "@tanstack/react-query";
import { Share2 } from "lucide-react";
import { Link } from "react-router";
import { StatusPill } from "@/components/ui/Badge";
import { Button, ButtonLink } from "@/components/ui/Button";
import { Panel, PanelHeader } from "@/components/ui/Panel";
import { QueryView } from "@/components/ui/QueryView";
import { InlineNotice, LoadingState } from "@/components/ui/States";
import { useApprovalRequirements } from "@/features/identity/api";
import { useAgentListing, usePublishListing, useWithdrawListing } from "@/features/marketplace/api";
import { useDraftForAgent } from "@/features/studio/api";
import { isApiError } from "@/lib/api/client";
import { errorMessage, fieldErrors } from "@/lib/api/errors";
import { useSession } from "@/lib/auth/session";
import { useCan, useModuleState } from "@/lib/capabilities/CapabilitiesProvider";
import { usePublishExternalVersion, useSetAgentVisibility, type Agent } from "../api";

function useAgentMarketplaceShare(agent: Agent) {
  const { me } = useSession();
  const canManage = useCan("marketplace.listings.manage") && Boolean(agent.access?.manage);
  const canManageVisibility = useCan("registry.agents.manage");
  const canPublishVersion = useCan("registry.versions.publish") && Boolean(agent.access?.publish);
  const canReadRequirements = useCan("identity.approvals.read");
  const canShare = canManage && (agent.visibility === "tenant" || canManageVisibility);
  const listingQuery = useAgentListing(agent.id);
  const listing = listingQuery.data;
  const isPublished = listing?.status === "published";
  const needsListing = !isPublished;
  const needsVisibility = agent.visibility !== "tenant";
  const canCreateVersion =
    canPublishVersion && agent.kind !== "native" && agent.latest_version === null;
  const canList =
    ((agent.latest_version !== null || canCreateVersion) &&
      (agent.lifecycle === "active" || agent.lifecycle === "deprecated")) ||
    (canCreateVersion && agent.lifecycle === "draft");
  const approvalRequirements = useApprovalRequirements(
    canShare && canReadRequirements && needsListing && canList,
  );
  const publish = usePublishListing();
  const publishVersion = usePublishExternalVersion();
  const setVisibility = useSetAgentVisibility();
  const withdraw = useWithdrawListing();
  const share = useMutation({
    mutationFn: async () => {
      publish.reset();
      setVisibility.reset();
      withdraw.reset();
      const current =
        canCreateVersion && me
          ? await publishVersion.mutateAsync({ agentId: agent.id, userId: me.user.id })
          : agent;
      if (needsListing) {
        await publish.mutateAsync({ agent_id: agent.id, category: listing?.category ?? "other" });
      }
      if (current.visibility !== "tenant") {
        await setVisibility.mutateAsync({ agent: current, visibility: "tenant" });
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
    canCreateVersion,
    canList,
    share,
    withdraw,
    approvalBlocked,
    approvalRequired,
    setVisibility,
  };
}

function StudioPublishLink({ agent }: { agent: Agent }) {
  const available = useModuleState("studio") === "available";
  const canRead = useCan("studio.draft.read");
  const draft = useDraftForAgent(agent.id, available && canRead);
  return available && canRead ? (
    <ButtonLink size="sm" to={draft.data ? `/studio/${draft.data.id}` : "/studio"}>
      Publish version in Studio
    </ButtonLink>
  ) : (
    <span className="text-sm text-muted">A Studio version is needed before listing.</span>
  );
}

function ListingStatus({
  current,
  agent,
  pendingApproval,
}: {
  current: ReturnType<typeof useAgentListing>["data"];
  agent: Agent;
  pendingApproval: boolean;
}) {
  const listed = current?.status === "published";
  return (
    <StatusPill tone={listed ? "ok" : pendingApproval ? "warn" : "neutral"}>
      {listed
        ? "Listed"
        : pendingApproval
          ? "Pending approval"
          : current
            ? "Withdrawn"
            : agent.latest_version === null
              ? "Not published"
              : "Not listed"}
    </StatusPill>
  );
}

function ApprovalNotice({ blocked, version }: { blocked: boolean; version: number | null }) {
  return (
    <InlineNotice tone={blocked ? "warn" : "neutral"}>
      {blocked ? "Approval needed" : "Approval required"} to list{" "}
      {version === null ? "this agent" : `v${version}`}.{" "}
      <Link to="/approvals" className="underline">
        Go to Approvals
      </Link>
    </InlineNotice>
  );
}

export function AgentShareAction({ agent }: { agent: Agent }) {
  const flow = useAgentMarketplaceShare(agent);
  if (flow.listingQuery.isError)
    return <InlineNotice tone="bad">{errorMessage(flow.listingQuery.error)}</InlineNotice>;
  if (!flow.listingQuery.isSuccess) return null;
  return (
    <div className="flex flex-col items-start gap-2">
      <ListingStatus
        current={flow.listingQuery.data}
        agent={agent}
        pendingApproval={flow.approvalBlocked}
      />
      {flow.canShare && (flow.needsListing || flow.needsVisibility) ? (
        flow.canList ? (
          <Button
            size="sm"
            icon={<Share2 aria-hidden="true" />}
            loading={flow.share.isPending}
            aria-label={
              flow.isPublished
                ? `Make ${agent.name} visible to organization`
                : `Publish ${agent.name} to marketplace`
            }
            title={
              flow.needsVisibility
                ? "Publishing makes this agent visible to your organization"
                : undefined
            }
            onClick={() => flow.share.mutate()}
          >
            {flow.isPublished ? "Make visible to organization" : "Publish to marketplace"}
          </Button>
        ) : agent.kind === "native" &&
          agent.latest_version === null &&
          agent.lifecycle !== "retired" ? (
          <StudioPublishLink agent={agent} />
        ) : null
      ) : null}
      {flow.canShare && flow.needsListing && flow.canList && flow.approvalRequired ? (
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
    canCreateVersion,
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
              <ListingStatus current={current} agent={agent} pendingApproval={approvalBlocked} />
              {canShare && (needsListing || needsVisibility) ? (
                <>
                  {!canList &&
                  agent.kind === "native" &&
                  agent.latest_version === null &&
                  agent.lifecycle !== "retired" ? (
                    <StudioPublishLink agent={agent} />
                  ) : !canList ? (
                    <p className="text-sm text-muted">
                      {agent.latest_version === null
                        ? "Publishing requires a version and permission to list this agent."
                        : "Only active or deprecated agents can be listed."}
                    </p>
                  ) : (
                    <>
                      {canCreateVersion || needsVisibility ? (
                        <p className="text-sm text-muted">
                          {canCreateVersion
                            ? "Creates an immutable Registry version from the current metadata. "
                            : null}
                          {needsVisibility
                            ? "Publishing makes this agent visible to everyone in your organization."
                            : null}
                        </p>
                      ) : null}
                      <Button
                        variant="primary"
                        loading={share.isPending}
                        disabled={withdraw.isPending}
                        onClick={() => share.mutate()}
                      >
                        {isPublished ? "Make visible to organization" : "Publish to marketplace"}
                      </Button>
                    </>
                  )}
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
              {canShare && needsListing && canList && approvalRequired ? (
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
