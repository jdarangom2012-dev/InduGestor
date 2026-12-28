import { useEffect, useState } from "react";

export type Route =
  | "/" | "/produccion" | "/ordenes" | "/ordenes/nueva" | "/materiales" | "/calidad" | "/personal" | "/configuracion"
  | "/sistema" | "/cambiar-clave" | "/login" | "/recuperar" | "/restablecer"
  | "/maestros/organizacion" | "/maestros/organizacion/empresas" | "/maestros/organizacion/sedes"
  | "/maestros/organizacion/plantas" | "/maestros/organizacion/areas" | "/maestros/organizacion/lineas"
  | "/maestros/organizacion/turnos"
  | "/perfil" | "/activar" | "/seguridad/usuarios" | "/seguridad/roles" | "/seguridad/asignaciones"
  | "/seguridad/sesiones" | "/seguridad/auditoria"
  | "/catalogos/unidades" | "/catalogos/categorias-materiales" | "/catalogos/categorias-productos"
  | "/catalogos/materiales" | "/catalogos/productos" | "/catalogos/importaciones" | "/catalogos/busqueda"
  | "/recursos/equipos" | "/recursos/tipos" | "/recursos/nodos" | "/recursos/dispositivos" | "/recursos/senales" | "/recursos/asociaciones" | "/recursos/configuracion" | "/recursos/diagnostico" | "/recursos/sincronizacion"
  | "/recetas" | "/recetas/tipos" | "/recetas/version" | "/recetas/comparar" | "/recetas/elegibles"
  | "/ordenes/detalle" | "/ordenes/cola" | "/ordenes/conflictos" | "/ordenes/importaciones" | "/ordenes/importaciones/lote" | "/ordenes/perfiles" | "/ordenes/equivalencias" | "/ordenes/secuencias" | "/ordenes/destinos"
  | "/produccion/ejecucion" | "/produccion/lotes" | "/produccion/causas"
  | "/materiales/movimientos" | "/materiales/ubicaciones" | "/materiales/lotes" | "/materiales/trazabilidad" | "/catalogos/terceros"
  | "/calidad/inspecciones" | "/calidad/inspeccion" | "/calidad/lote" | "/calidad/planes" | "/calidad/plan" | "/calidad/no-conformidades"
  | "/calidad/secuencias" | "/calidad/limpiezas"
  | "/paros" | "/paros/causas" | "/paros/calendario" | "/oee" | "/oee/snapshots" | "/oee/velocidades"
  | "/integraciones"
  | "/tableros" | "/reportes" | "/operacion" | "/notificaciones"
  | "/version" | "/piloto" | "/piloto/ronda" | "/piloto/problemas";
export const ROUTES: Route[] = [
  "/", "/produccion", "/ordenes", "/ordenes/nueva", "/materiales", "/calidad", "/personal", "/configuracion",
  "/sistema", "/cambiar-clave", "/login", "/recuperar", "/restablecer",
  "/maestros/organizacion", "/maestros/organizacion/empresas", "/maestros/organizacion/sedes",
  "/maestros/organizacion/plantas", "/maestros/organizacion/areas", "/maestros/organizacion/lineas",
  "/maestros/organizacion/turnos",
  "/perfil", "/activar", "/seguridad/usuarios", "/seguridad/roles", "/seguridad/asignaciones",
  "/seguridad/sesiones", "/seguridad/auditoria",
  "/catalogos/unidades", "/catalogos/categorias-materiales", "/catalogos/categorias-productos",
  "/catalogos/materiales", "/catalogos/productos", "/catalogos/importaciones", "/catalogos/busqueda",
  "/recursos/equipos", "/recursos/tipos", "/recursos/nodos", "/recursos/dispositivos", "/recursos/senales", "/recursos/asociaciones", "/recursos/configuracion", "/recursos/diagnostico", "/recursos/sincronizacion",
  "/recetas", "/recetas/tipos", "/recetas/version", "/recetas/comparar", "/recetas/elegibles",
  "/ordenes/detalle", "/ordenes/cola", "/ordenes/conflictos", "/ordenes/importaciones", "/ordenes/importaciones/lote", "/ordenes/perfiles", "/ordenes/equivalencias", "/ordenes/secuencias", "/ordenes/destinos",
  "/produccion/ejecucion", "/produccion/lotes", "/produccion/causas",
  "/materiales/movimientos", "/materiales/ubicaciones", "/materiales/lotes", "/materiales/trazabilidad", "/catalogos/terceros",
  "/calidad/inspecciones", "/calidad/inspeccion", "/calidad/lote", "/calidad/planes", "/calidad/plan", "/calidad/no-conformidades",
  "/calidad/secuencias", "/calidad/limpiezas",
  "/paros", "/paros/causas", "/paros/calendario", "/oee", "/oee/snapshots", "/oee/velocidades",
  "/integraciones",
  "/tableros", "/reportes", "/operacion", "/notificaciones",
  "/version", "/piloto", "/piloto/ronda", "/piloto/problemas",
];
export const isRoute = (path: string): path is Route => (ROUTES as string[]).includes(path);
export const publicRoutes: Route[] = ["/login", "/recuperar", "/restablecer", "/activar"];

const parse = () => {
  const [path, query = ""] = window.location.hash.replace(/^#/, "").split("?");
  const route = ((ROUTES as string[]).includes(path || "/") ? path || "/" : "/") as Route;
  return { route, params: new URLSearchParams(query) };
};

/** Enrutador mínimo por hash. Los filtros viven en la consulta (#/ruta?clave=valor) para compartir y recuperar vistas. */
export function useRoute() {
  const [state, setState] = useState(parse);
  useEffect(() => {
    let previous = parse().route;
    const onChange = () => {
      const next = parse();
      setState(next);
      // Solo un cambio de pantalla mueve el foco; cambiar filtros conserva el foco del usuario.
      if (next.route !== previous) {
        window.scrollTo({ top: 0 });
        document.getElementById("main")?.focus({ preventScroll: true });
      }
      previous = next.route;
    };
    window.addEventListener("hashchange", onChange);
    return () => window.removeEventListener("hashchange", onChange);
  }, []);
  return state;
}

export const href = (route: Route, params?: Record<string, string | null | undefined>) => {
  const query = new URLSearchParams();
  for (const [key, value] of Object.entries(params ?? {})) if (value) query.set(key, value);
  const text = query.toString();
  return `#${route}${text ? `?${text}` : ""}`;
};

/**
 * Cambia parámetros de la URL actual. `replace` evita llenar el historial (p. ej. al escribir en la búsqueda).
 * Un valor vacío o null elimina el parámetro.
 */
export function updateParams(changes: Record<string, string | null | undefined>, options: { replace?: boolean } = {}) {
  const { route, params } = parse();
  for (const [key, value] of Object.entries(changes)) {
    if (value === null || value === undefined || value === "") params.delete(key);
    else params.set(key, value);
  }
  const text = params.toString();
  const target = `#${route}${text ? `?${text}` : ""}`;
  if (options.replace) {
    window.history.replaceState(window.history.state, "", target);
    window.dispatchEvent(new HashChangeEvent("hashchange"));
  } else {
    window.location.hash = target;
  }
}
