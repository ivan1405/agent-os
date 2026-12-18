import { Lock, LogOut, Palette, PanelLeftClose, PanelLeftOpen } from "lucide-react";
import { NavLink, useNavigate } from "react-router";
import parserMark from "@/assets/parser-mark.svg";
import { Avatar } from "@/components/ui/Avatar";
import {
  MenuContent,
  MenuItem,
  MenuLabel,
  MenuRadioGroup,
  MenuRadioItem,
  MenuRoot,
  MenuSeparator,
  MenuTrigger,
} from "@/components/ui/Menu";
import { cn } from "@/components/ui/cn";
import { useToast } from "@/components/ui/Toast";
import { errorMessage } from "@/lib/api/errors";
import { useSession } from "@/lib/auth/session";
import { MODULE_STATE_LABEL } from "@/lib/capabilities/state";
import { useTheme } from "@/styles/ThemeProvider";
import { THEMES, isThemeId } from "@/styles/themes";
import type { FeatureModule } from "../featureModule";
import { navIcon } from "./icons";
import { TenantSwitcher } from "./TenantSwitcher";
import { useNavModel } from "./useNavModel";

export function Sidebar({
  modules,
  collapsed = false,
  onToggleCollapsed,
  onNavigate,
}: {
  modules: readonly FeatureModule[];
  collapsed?: boolean;
  onToggleCollapsed?: () => void;
  onNavigate?: () => void;
}) {
  const { query, groups } = useNavModel(modules);

  return (
    <div className="flex h-full min-h-0 flex-col bg-nav-bg text-nav-fg">
      <div
        className={cn(
          "flex items-center gap-2.5 pt-4 pb-3.5",
          collapsed ? "justify-center px-2" : "px-4",
        )}
      >
        <img src={parserMark} alt="" className="size-[26px] shrink-0" />
        {collapsed ? null : (
          <span className="flex min-w-0 flex-1 items-baseline gap-1.5">
            <b className="text-[15px] font-semibold tracking-[-0.01em] text-nav-active-fg">
              Agent OS
            </b>
            <span className="text-[11px] font-medium text-nav-muted">by Parser</span>
          </span>
        )}
        {onToggleCollapsed && !collapsed ? (
          <button
            type="button"
            onClick={onToggleCollapsed}
            aria-label="Collapse sidebar"
            title="Collapse sidebar"
            className="grid size-7 place-items-center rounded-md text-nav-muted hover:bg-nav-hover hover:text-nav-active-fg focus-visible:outline-nav-focus"
          >
            <PanelLeftClose aria-hidden="true" className="size-4" />
          </button>
        ) : null}
      </div>

      <div className={cn("pb-3", collapsed ? "px-2" : "px-3")}>
        <TenantSwitcher collapsed={collapsed} />
      </div>

      <nav
        aria-label="Main"
        className={cn("min-h-0 flex-1 overflow-y-auto pb-4", collapsed ? "px-2" : "px-3")}
      >
        {query.isPending ? (
          <div aria-hidden="true" className="flex flex-col gap-2 pt-3">
            {Array.from({ length: 7 }, (_, i) => (
              <span key={i} className="h-7 animate-pulse rounded-md bg-nav-hover" />
            ))}
          </div>
        ) : null}
        {query.isError && !query.data ? (
          <div
            role="alert"
            className="mt-3 rounded-md border border-nav-line p-2.5 text-xs text-nav-muted"
          >
            Navigation could not load.{" "}
            <button type="button" className="underline" onClick={() => void query.refetch()}>
              Retry
            </button>
          </div>
        ) : null}
        {groups.map(({ group, items }) => (
          <div key={group} className="pt-3">
            <h2
              className={cn(
                "px-2.5 pb-1.5 text-2xs font-semibold tracking-[0.08em] text-nav-muted uppercase",
                collapsed && "sr-only",
              )}
            >
              {group}
            </h2>
            <ul className="flex flex-col gap-px">
              {items.map((item) => {
                const Icon = navIcon(item.icon);
                const locked = item.state !== "available";
                return (
                  <li key={item.path}>
                    <NavLink
                      to={item.path}
                      onClick={onNavigate}
                      title={collapsed ? item.label : undefined}
                      className={({ isActive }) =>
                        cn(
                          "relative flex items-center gap-2.5 rounded-md text-[13.5px] focus-visible:outline-nav-focus",
                          collapsed ? "justify-center px-0 py-2" : "px-2.5 py-[7px]",
                          isActive
                            ? "bg-nav-active-bg font-medium text-nav-active-fg shadow-[inset_0_0_0_1px_var(--nav-active-ring)]"
                            : "text-nav-fg hover:bg-nav-hover hover:text-nav-active-fg",
                          isActive &&
                            "before:absolute before:top-1.5 before:bottom-1.5 before:-left-3 before:w-[3px] before:rounded-r-sm before:bg-nav-active-bar",
                          locked && "text-nav-muted",
                        )
                      }
                    >
                      <Icon aria-hidden="true" className="size-[17px] shrink-0 opacity-90" />
                      <span className={cn("min-w-0 flex-1 truncate", collapsed && "sr-only")}>
                        {item.label}
                      </span>
                      {locked ? (
                        <>
                          <Lock
                            aria-hidden="true"
                            className={cn("size-3.5 shrink-0", collapsed && "hidden")}
                          />
                          <span className="sr-only">({MODULE_STATE_LABEL[item.state]})</span>
                        </>
                      ) : null}
                    </NavLink>
                  </li>
                );
              })}
            </ul>
          </div>
        ))}
      </nav>

      {collapsed && onToggleCollapsed ? (
        <div className="flex justify-center pb-2">
          <button
            type="button"
            onClick={onToggleCollapsed}
            aria-label="Expand sidebar"
            title="Expand sidebar"
            className="grid size-8 place-items-center rounded-md text-nav-muted hover:bg-nav-hover hover:text-nav-active-fg focus-visible:outline-nav-focus"
          >
            <PanelLeftOpen aria-hidden="true" className="size-4" />
          </button>
        </div>
      ) : null}
      <UserMenu collapsed={collapsed} />
    </div>
  );
}

function UserMenu({ collapsed }: { collapsed: boolean }) {
  const { me, signOut } = useSession();
  const { theme, setTheme } = useTheme();
  const navigate = useNavigate();
  const toast = useToast();
  if (!me) return null;
  return (
    <div className={cn("border-t border-nav-line py-3", collapsed ? "px-2" : "px-3")}>
      <MenuRoot>
        <MenuTrigger
          aria-label={`Account: ${me.user.name}`}
          className={cn(
            "flex w-full items-center gap-2.5 rounded-md text-left hover:bg-nav-hover focus-visible:outline-nav-focus",
            collapsed ? "justify-center p-1" : "px-1.5 py-1.5",
          )}
        >
          <Avatar
            name={me.user.name}
            className="size-7 border-nav-line bg-nav-hover text-nav-active-fg"
          />
          {collapsed ? null : (
            <span className="min-w-0 flex-1 leading-tight">
              <b className="block truncate text-[13px] font-medium text-nav-active-fg">
                {me.user.name}
              </b>
              <span className="block truncate text-[11.5px] text-nav-muted">{me.user.email}</span>
            </span>
          )}
        </MenuTrigger>
        <MenuContent side="top" align="start">
          <MenuLabel>
            <span className="flex items-center gap-1.5">
              <Palette aria-hidden="true" className="size-3.5" /> Theme
            </span>
          </MenuLabel>
          <MenuRadioGroup
            value={theme.id}
            onValueChange={(value) => isThemeId(value) && setTheme(value)}
          >
            {THEMES.map((option) => (
              <MenuRadioItem key={option.id} value={option.id}>
                <span>
                  {option.name}
                  <span className="block text-xs text-muted">{option.description}</span>
                </span>
              </MenuRadioItem>
            ))}
          </MenuRadioGroup>
          <MenuSeparator />
          <MenuItem
            onSelect={() => {
              void signOut()
                .then(() => navigate("/sign-in", { replace: true }))
                .catch((error: unknown) =>
                  toast.error(`You're still signed in. ${errorMessage(error)}`),
                );
            }}
          >
            <LogOut aria-hidden="true" /> Sign out
          </MenuItem>
        </MenuContent>
      </MenuRoot>
    </div>
  );
}
