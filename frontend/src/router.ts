import { useEffect, useState } from "react";

export type Route =
  | "/" | "/produccion" | "/ordenes" | "/ordenes/nueva" | "/materiales" | "/calidad" | "/personal" | "/configuracion"
  | "/sistema" | "/cambiar-clave" | "/login" | "/recuperar" | "/restablecer";
const known: Route[] = [
  "/", "/produccion", "/ordenes", "/ordenes/nueva", "/materiales", "/calidad", "/personal", "/configuracion",
  "/sistema", "/cambiar-clave", "/login", "/recuperar", "/restablecer",
];
export const publicRoutes: Route[] = ["/login", "/recuperar", "/restablecer"];

const parse = () => {
  const [path, query = ""] = window.location.hash.replace(/^#/, "").split("?");
  const route = ((known as string[]).includes(path || "/") ? path || "/" : "/") as Route;
  return { route, params: new URLSearchParams(query) };
};

/** Enrutador mínimo por hash, suficiente para el prototipo. */
export function useRoute() {
  const [state, setState] = useState(parse);
  useEffect(() => {
    const onChange = () => {
      setState(parse());
      window.scrollTo({ top: 0 });
      document.getElementById("main")?.focus({ preventScroll: true });
    };
    window.addEventListener("hashchange", onChange);
    return () => window.removeEventListener("hashchange", onChange);
  }, []);
  return state;
}

export const href = (route: Route) => `#${route}`;
