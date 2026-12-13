import { CheckCircle2, CircleDashed, Clock3, OctagonAlert, TriangleAlert, Info, type LucideIcon } from "lucide-react";
import type { Tone } from "../data/mock";

export const toneText: Record<Tone, string> = {
  success: "text-success", warning: "text-warning", danger: "text-danger", info: "text-info",
  accent: "text-accent-text", energy: "text-energy", neutral: "text-muted",
};
export const toneSoft: Record<Tone, string> = {
  success: "bg-success-soft", warning: "bg-warning-soft", danger: "bg-danger-soft", info: "bg-info-soft",
  accent: "bg-accent-soft", energy: "bg-energy-soft", neutral: "bg-subtle",
};
export const toneBar: Record<Tone, string> = {
  success: "bg-success", warning: "bg-warning", danger: "bg-danger", info: "bg-info",
  accent: "bg-accent", energy: "bg-energy", neutral: "bg-line-strong",
};
const toneIcon: Record<Tone, LucideIcon> = {
  success: CheckCircle2, warning: TriangleAlert, danger: OctagonAlert, info: Info,
  accent: CircleDashed, energy: CircleDashed, neutral: Clock3,
};

/** Estado = texto + icono + color (nunca solo color). */
export function StatusBadge({ tone, children }: { tone: Tone; children: string }) {
  const Icon = toneIcon[tone];
  return (
    <span className={`inline-flex items-center gap-1.5 whitespace-nowrap rounded-full px-2.5 py-1 text-xs font-semibold ${toneSoft[tone]} ${toneText[tone]}`}>
      <Icon size={13} aria-hidden="true" />
      {children}
    </span>
  );
}
