import {
  Activity,
  Blocks,
  ChartColumn,
  CirclePlay,
  FlaskConical,
  Import,
  Library,
  PencilRuler,
  RadioTower,
  ShieldCheck,
  Store,
  Users,
  Wallet,
  type LucideIcon,
} from "lucide-react";

export const NAV_ICONS: Record<string, LucideIcon> = {
  registry: Library,
  marketplace: Store,
  studio: PencilRuler,
  evaluations: FlaskConical,
  runs: CirclePlay,
  ingestion: Import,
  usage: ChartColumn,
  activity: Activity,
  approvals: ShieldCheck,
  budgets: Wallet,
  channels: RadioTower,
  modules: Blocks,
  members: Users,
};

export function navIcon(name: string): LucideIcon {
  return NAV_ICONS[name] ?? Blocks;
}
