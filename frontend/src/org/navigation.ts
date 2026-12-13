import { Building2, Clock3, Factory, GitBranch, LayoutGrid, MapPin, Workflow } from "lucide-react";
import type { Route } from "../router";

/** Maestros › Organización: entradas del menú lateral y de la navegación interna. */
export const ORG_NAV: { label: string; route: Route; icon: typeof Factory }[] = [
  { label: "Vista jerárquica", route: "/maestros/organizacion", icon: GitBranch },
  { label: "Empresas", route: "/maestros/organizacion/empresas", icon: Building2 },
  { label: "Sedes", route: "/maestros/organizacion/sedes", icon: MapPin },
  { label: "Plantas", route: "/maestros/organizacion/plantas", icon: Factory },
  { label: "Áreas", route: "/maestros/organizacion/areas", icon: LayoutGrid },
  { label: "Líneas de producción", route: "/maestros/organizacion/lineas", icon: Workflow },
  { label: "Turnos", route: "/maestros/organizacion/turnos", icon: Clock3 },
];
