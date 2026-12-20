import { Check, ChevronsUpDown } from "lucide-react";
import { useEffect, useRef } from "react";
import { useNavigate, useParams } from "react-router";
import { MenuContent, MenuItem, MenuLabel, MenuRoot, MenuTrigger } from "@/components/ui/Menu";
import { LoadingState } from "@/components/ui/States";
import { useToast } from "@/components/ui/Toast";
import { cn } from "@/components/ui/cn";
import { useSession } from "@/lib/auth/session";

function TenantMark({ name, className }: { name: string; className?: string }) {
  return (
    <span
      aria-hidden="true"
      className={cn(
        "grid size-[26px] shrink-0 place-items-center rounded-md bg-tenant-mark text-[11px] font-bold text-tenant-mark-fg",
        className,
      )}
    >
      {name.slice(0, 1).toUpperCase()}
    </span>
  );
}

/** Switching tenants re-issues the session and clears every cached query. */
export function TenantSwitcher({ collapsed }: { collapsed?: boolean }) {
  const { me } = useSession();
  const navigate = useNavigate();
  if (!me) return null;
  const active = me.tenant;
  const label = active?.name ?? "Platform";
  const detail = active ? `Organization · ${active.role}` : "Platform operator";

  const trigger = (
    <MenuTrigger
      aria-label={`Organization: ${label}. Switch organization`}
      disabled={me.memberships.length < 2 && Boolean(active)}
      className={cn(
        "flex w-full items-center gap-2.5 rounded-md border border-nav-line bg-nav-hover text-left text-nav-fg disabled:cursor-default",
        collapsed ? "justify-center p-1.5" : "px-2.5 py-2",
      )}
    >
      <TenantMark name={label} />
      {collapsed ? null : (
        <>
          <span className="min-w-0 flex-1 leading-tight">
            <b className="block truncate text-[13px] font-semibold text-nav-active-fg">{label}</b>
            <span className="block truncate text-[11.5px] text-nav-muted">{detail}</span>
          </span>
          {me.memberships.length > 1 || !active ? (
            <ChevronsUpDown aria-hidden="true" className="size-4 text-nav-muted" />
          ) : null}
        </>
      )}
    </MenuTrigger>
  );

  return (
    <MenuRoot>
      {trigger}
      <MenuContent align="start" side={collapsed ? "right" : "bottom"}>
        <MenuLabel>Switch organization</MenuLabel>
        {me.memberships.length === 0 ? (
          <MenuItem disabled>No organization memberships</MenuItem>
        ) : null}
        {me.memberships.map((membership) => {
          const isActive = membership.id === active?.id;
          return (
            <MenuItem
              key={membership.id}
              onSelect={() => {
                if (isActive) return;
                // Navigating first lets an unsaved-changes guard ask before the session changes.
                navigate(`/switch-tenant/${encodeURIComponent(membership.id)}`, {
                  replace: true,
                });
              }}
            >
              <TenantMark name={membership.name} className="size-5 text-[10px]" />
              <span className="flex-1">
                {membership.name}
                <span className="block text-xs text-muted capitalize">{membership.role}</span>
              </span>
              {isActive ? <Check aria-label="Current organization" /> : null}
            </MenuItem>
          );
        })}
      </MenuContent>
    </MenuRoot>
  );
}

/** Route that performs the switch, then lands on the new tenant's home page. */
export function SwitchTenantPage() {
  const { tenantId = "" } = useParams();
  const { me, switchTenant } = useSession();
  const navigate = useNavigate();
  const toast = useToast();
  const started = useRef(false);
  useEffect(() => {
    if (started.current) return;
    started.current = true;
    const name = me?.memberships.find((m) => m.id === tenantId)?.name ?? "organization";
    void switchTenant(tenantId)
      .then(() => toast.success(`Switched to ${name}`))
      .catch(() => toast.error("Could not switch organization. Try again."))
      .finally(() => navigate("/", { replace: true }));
  }, [me, navigate, switchTenant, tenantId, toast]);
  return <LoadingState label="Switching organization" />;
}
