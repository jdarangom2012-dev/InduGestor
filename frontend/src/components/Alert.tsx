import type { ReactNode } from "react";
import { AlertCircle, CheckCircle2, type LucideIcon } from "lucide-react";

export function Alert({ tone, icon, children }: { tone: "danger" | "success"; icon?: LucideIcon; children: ReactNode }) {
  const Icon = icon ?? (tone === "danger" ? AlertCircle : CheckCircle2);
  const styles = tone === "danger" ? "border-danger/40 bg-danger-soft text-danger" : "border-success/40 bg-success-soft text-success";
  return (
    <div role={tone === "danger" ? "alert" : "status"} className={`flex items-start gap-2.5 rounded-xl border px-4 py-3 text-sm font-medium ${styles}`}>
      <Icon size={18} className="mt-px shrink-0" aria-hidden="true" />
      <div>{children}</div>
    </div>
  );
}
