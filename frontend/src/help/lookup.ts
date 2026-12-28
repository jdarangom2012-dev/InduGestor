/**
 * Textos de ayuda de la aplicación. La única fuente son los tres JSON de esta carpeta:
 *
 * - pantallas.json: ayuda de cada pantalla (botón «?» y F1), por ruta.
 * - campos.json: controles y filtros, por prefijo de ruta y etiqueta visible.
 * - acciones.json: botones, por prefijo de ruta y texto visible.
 *
 * El manual del usuario se arma con los mismos archivos: un cambio aquí llega a la aplicación y al
 * manual. `coverage.test.ts` falla si aparece un campo o una pantalla sin texto.
 */
import actions from "./acciones.json";
import fields from "./campos.json";
import screens from "./pantallas.json";

export type ScreenHelp = { titulo: string; puntos: string[] };
type Texts = Record<string, Record<string, string>>;

export const SCREENS: Record<string, ScreenHelp> = screens;
export const FIELDS: Texts = fields;
export const ACTIONS: Texts = actions;

/** Prefijos que aplican a la ruta, del más específico al general. */
function scopes(route: string): string[] {
  const parts = route.split("/").filter(Boolean);
  return [...(parts.length === 0 ? ["/"] : parts.map((_, i) => `/${parts.slice(0, parts.length - i).join("/")}`)), "*"];
}

/** Etiquetas por probar: la visible y luego sin «(opcional)», «(kg)» ni el número final. */
function candidates(label: string): string[] {
  const text = label.replace(/\s+/g, " ").replace(/[\s*:]+$/, "").trim();
  const plain = text.replace(/\s*\([^()]*(\([^()]*\)[^()]*)*\)\s*$/, "").replace(/[\s*:]+$/, "");
  return [...new Set([text, plain, plain.replace(/\s+\d+$/, "")])].filter(Boolean);
}

function find(texts: Texts, route: string, label: string): string | null {
  for (const scope of scopes(route)) {
    for (const key of candidates(label)) {
      const text = texts[scope]?.[key];
      if (text) return text;
    }
  }
  return null;
}

/** Texto de un campo o filtro según la pantalla y su etiqueta visible. */
export const helpText = (route: string, label: string) => find(FIELDS, route, label);
/** Texto de un botón según la pantalla y su texto visible. */
export const actionText = (route: string, label: string) => find(ACTIONS, route, label);

export function screenHelp(route: string): ScreenHelp | null {
  for (const scope of scopes(route)) if (SCREENS[scope]) return SCREENS[scope];
  return null;
}

const fold = (text: string) => text.normalize("NFD").replace(/\p{M}/gu, "").toLowerCase();

export type SearchResult = { route: string; screen: ScreenHelp; matches: [label: string, text: string][] };

/** Pantallas, campos y botones cuyo texto contiene todas las palabras buscadas (sin tildes). */
export function searchHelp(query: string): SearchResult[] {
  const words = fold(query).split(/\s+/).filter(Boolean);
  if (words.length === 0) return [];
  const hit = (...texts: string[]) => {
    const text = fold(texts.join(" "));
    return words.every((word) => text.includes(word));
  };
  return Object.entries(SCREENS).flatMap(([route, screen]) => {
    const matches = [FIELDS, ACTIONS].flatMap((texts) => Object.entries(texts[route] ?? {}).filter(([label, text]) => hit(label, text)));
    return matches.length > 0 || hit(screen.titulo, ...screen.puntos) ? [{ route, screen, matches }] : [];
  });
}
