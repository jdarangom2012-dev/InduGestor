import { useEffect, useState } from "react";

export type Route = "/" | "/produccion" | "/ordenes" | "/ordenes/nueva" | "/materiales" | "/calidad" | "/personal" | "/configuracion";
const known: Route[] = ["/", "/produccion", "/ordenes", "/ordenes/nueva", "/materiales", "/calidad", "/personal", "/configuracion"];

const current = (): Route => {
  const path = window.location.hash.replace(/^#/, "") || "/";
  return (known as string[]).includes(path) ? (path as Route) : "/";
};

/** Enrutador mínimo por hash, suficiente para el prototipo; se cambiará por React Router en el Sprint 00. */
export function useRoute() {
  const [route, setRoute] = useState<Route>(current);
  useEffect(() => {
    const onChange = () => {
      setRoute(current());
      window.scrollTo({ top: 0 });
      document.getElementById("main")?.focus({ preventScroll: true });
    };
    window.addEventListener("hashchange", onChange);
    return () => window.removeEventListener("hashchange", onChange);
  }, []);
  return route;
}

export const href = (route: Route) => `#${route}`;
