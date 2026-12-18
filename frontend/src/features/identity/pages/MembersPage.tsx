import { PageFrame } from "@/app/shell/PageFrame";
import { Person } from "@/components/ui/Avatar";
import { StatusPill } from "@/components/ui/Badge";
import { Select } from "@/components/ui/Form";
import { PageHeader } from "@/components/ui/PageHeader";
import { Panel, PanelFooter } from "@/components/ui/Panel";
import { QueryView } from "@/components/ui/QueryView";
import { EmptyState, PermissionDenied } from "@/components/ui/States";
import { Table, TD, TH, TR } from "@/components/ui/Table";
import { useToast } from "@/components/ui/Toast";
import { ApiError } from "@/lib/api/client";
import { useSession } from "@/lib/auth/session";
import type { Role } from "@/lib/auth/types";
import { useCan } from "@/lib/capabilities/CapabilitiesProvider";
import { formatDate, formatRelative } from "@/lib/format";
import { useChangeRole, useMembers } from "../api";

const ROLES: { value: Role; label: string }[] = [
  { value: "viewer", label: "Viewer" },
  { value: "builder", label: "Builder" },
  { value: "admin", label: "Admin" },
];

export function MembersPage() {
  const canRead = useCan("identity.members.read");
  if (!canRead) {
    return (
      <PageFrame title="Members">
        <PageHeader title="Members" />
        <PermissionDenied what="member management" />
      </PageFrame>
    );
  }
  return <MembersView />;
}

function MembersView() {
  const members = useMembers();
  const canWrite = useCan("identity.members.write");
  const change = useChangeRole();
  const toast = useToast();
  const { me } = useSession();

  return (
    <PageFrame title="Members">
      <PageHeader
        title="Members"
        description={`People with access to ${me?.active_tenant?.name ?? "this tenant"} and what they can do.`}
      />
      <Panel>
        <QueryView
          query={members}
          moduleName="Identity"
          isEmpty={(d) => d.items.length === 0}
          empty={<EmptyState title="No members yet" />}
        >
          {(data) => (
            <>
              <Table label="Members">
                <thead>
                  <tr>
                    <TH>Name</TH>
                    <TH>Role</TH>
                    <TH className="hidden md:table-cell">Joined</TH>
                    <TH>Last active</TH>
                  </tr>
                </thead>
                <tbody>
                  {data.items.map((m) => {
                    const self = m.user_id === me?.user.id;
                    return (
                      <TR key={m.user_id}>
                        <TD>
                          <Person name={m.name} detail={m.email} />
                        </TD>
                        <TD>
                          {canWrite && !self ? (
                            <Select
                              aria-label={`Role for ${m.name}`}
                              value={m.role}
                              className="w-32"
                              disabled={change.isPending}
                              onChange={(e) =>
                                change.mutate(
                                  { userId: m.user_id, role: e.target.value as Role },
                                  {
                                    onSuccess: (updated) =>
                                      toast.success(`${updated.name} is now ${updated.role}.`),
                                    onError: (err) =>
                                      toast.error(
                                        err instanceof ApiError
                                          ? err.message
                                          : "Couldn't change the role.",
                                      ),
                                  },
                                )
                              }
                            >
                              {ROLES.map((r) => (
                                <option key={r.value} value={r.value}>
                                  {r.label}
                                </option>
                              ))}
                            </Select>
                          ) : (
                            <span className="inline-flex items-center gap-2">
                              <StatusPill tone={m.role === "admin" ? "accent" : "neutral"}>
                                {ROLES.find((r) => r.value === m.role)?.label}
                              </StatusPill>
                              {self ? <span className="text-xs text-muted">You</span> : null}
                            </span>
                          )}
                        </TD>
                        <TD className="hidden md:table-cell">{formatDate(m.joined_at)}</TD>
                        <TD>
                          {m.last_active_at ? (
                            formatRelative(m.last_active_at)
                          ) : (
                            <span className="text-muted">Never</span>
                          )}
                        </TD>
                      </TR>
                    );
                  })}
                </tbody>
              </Table>
              <PanelFooter>
                {data.items.length} members · roles: viewers read, builders create and run agents,
                admins manage members and approvals
              </PanelFooter>
            </>
          )}
        </QueryView>
      </Panel>
    </PageFrame>
  );
}
