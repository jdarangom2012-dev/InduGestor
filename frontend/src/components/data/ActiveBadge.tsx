import { StatusBadge } from "../StatusBadge";

/** Estado activo/inactivo con texto, icono y color. */
export function ActiveBadge({ active }: { active: boolean }) {
  return <StatusBadge tone={active ? "success" : "neutral"}>{active ? "Activo" : "Inactivo"}</StatusBadge>;
}
