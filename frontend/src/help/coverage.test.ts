/// <reference types="vite/client" />
/**
 * La ayuda no puede quedar atrás del programa: cada pantalla, campo, filtro y botón
 * debe tener texto en los JSON de esta carpeta. Si esta prueba falla, agrega el texto que falta.
 */
import ts from "typescript";
import { describe, expect, it } from "vitest";
import { ENTITIES } from "../pages/organization/entities";
import { ROUTES } from "../router";
import { ACTIONS, actionText, FIELDS, helpText, screenHelp, SCREENS } from "./lookup";

const sources = import.meta.glob<string>(["../pages/**/*.tsx", "../components/*.tsx", "!../**/*.test.tsx"], { query: "?raw", import: "default", eager: true });

/** Pantallas de cada archivo: basta que el texto exista en una. Un archivo nuevo sin entrada hace fallar la prueba. */
const WHERE: [pattern: RegExp, routes: string[]][] = [
  [/pages\/Login/, ["/login"]], [/pages\/ForgotPassword/, ["/recuperar"]], [/pages\/ChangePassword/, ["/cambiar-clave"]],
  [/pages\/(ResetPassword|Activate|AuthLayout)/, ["/restablecer", "/activar"]], [/NewPasswordFields/, ["/cambiar-clave", "/restablecer", "/activar"]],
  [/pages\/Profile/, ["/perfil"]], [/pages\/Settings/, ["/configuracion"]], [/pages\/SystemStatus/, ["/sistema"]],
  [/pages\/(Dashboard|Placeholder)/, ["/"]], [/components\//, ["/"]],
  [/organization\//, ["/maestros/organizacion"]],
  [/security\/(Users|AssignmentFields)/, ["/seguridad/usuarios"]], [/security\/Roles/, ["/seguridad/roles"]], [/security\/Assignment/, ["/seguridad/asignaciones"]],
  [/security\/Sessions/, ["/seguridad/sesiones"]], [/security\/Audit/, ["/seguridad/auditoria"]], [/security\/common/, ["/seguridad"]],
  [/catalog\/Categories/, ["/catalogos/categorias-materiales", "/catalogos/categorias-productos"]], [/catalog\/Items/, ["/catalogos/materiales", "/catalogos/productos"]],
  [/catalog\/Units/, ["/catalogos/unidades"]], [/catalog\/Imports/, ["/catalogos/importaciones"]], [/catalog\/Search/, ["/catalogos/busqueda"]],
  [/catalog\/ThirdParties/, ["/catalogos/terceros"]], [/catalog\/common/, ["/catalogos"]],
  [/assets\/EquipmentTypes/, ["/recursos/tipos"]], [/assets\/Equipment/, ["/recursos/equipos"]], [/assets\/Nodes/, ["/recursos/nodos"]],
  [/assets\/Devices/, ["/recursos/dispositivos"]], [/assets\/Signals/, ["/recursos/senales"]], [/assets\/Associations/, ["/recursos/asociaciones"]],
  [/assets\/Configuration/, ["/recursos/configuracion"]], [/assets\/EdgeSync/, ["/recursos/sincronizacion"]], [/assets\/(common|Issues|Diagnostics)/, ["/recursos/diagnostico"]],
  [/recipes\/RecipeTypes/, ["/recetas/tipos"]], [/recipes\/Recipes/, ["/recetas"]], [/recipes\/Eligible/, ["/recetas/elegibles"]],
  [/recipes\//, ["/recetas/version", "/recetas/comparar"]],
  [/orders\/OrderForm/, ["/ordenes/nueva", "/ordenes/detalle"]], [/orders\/OrderDetail/, ["/ordenes/detalle"]], [/orders\/Orders/, ["/ordenes"]],
  [/orders\/Targets/, ["/ordenes/destinos"]], [/execution\/Reasons/, ["/produccion/causas"]],
  [/orders\/Planning/, ["/ordenes/cola", "/ordenes/conflictos", "/ordenes/secuencias"]], [/orders\/Imports/, ["/ordenes/importaciones"]],
  [/orders\/Profiles/, ["/ordenes/perfiles", "/ordenes/equivalencias"]], [/orders\/common/, ["/ordenes"]],
  [/execution\//, ["/produccion"]], [/inventory\/Consumption/, ["/produccion"]],
  [/inventory\//, ["/materiales", "/materiales/movimientos", "/materiales/ubicaciones", "/materiales/lotes", "/materiales/trazabilidad"]],
  [/quality\/Plans/, ["/calidad/planes", "/calidad/plan"]], [/quality\/Rules/, ["/calidad/secuencias", "/calidad/limpiezas", "/calidad/no-conformidades"]],
  [/quality\//, ["/calidad", "/calidad/inspecciones", "/calidad/inspeccion", "/calidad/lote"]],
  [/downtime\/Oee/, ["/oee"]], [/downtime\/Reasons/, ["/paros/causas"]], [/downtime\/Calendar/, ["/paros/calendario"]], [/downtime\//, ["/paros"]],
  [/integrations\//, ["/integraciones"]],
  [/reporting\/Notifications/, ["/notificaciones"]], [/reporting\/Operations/, ["/operacion"]], [/reporting\/Reports/, ["/reportes"]], [/reporting\//, ["/tableros", "/"]],
  [/release\/Version/, ["/version"]], [/release\//, ["/piloto", "/piloto/ronda", "/piloto/problemas"]],
];

const FIELD_TAGS = new Set(["Field", "F", "Switch", "FilterSelect", "SearchField", "DayFilter", "Label", "label"]);

/** Texto literal al principio de una plantilla o de una expresión condicional; null si es un dato. */
function literals(node: ts.Node | undefined): string[] {
  if (!node) return [];
  if (ts.isStringLiteralLike(node)) return [node.text];
  if (ts.isJsxExpression(node)) return literals(node.expression);
  if (ts.isTemplateExpression(node)) return node.head.text.trim() ? [node.head.text.replace(/\s*\([^)]*$/, "").trim()] : [];
  if (ts.isConditionalExpression(node)) return [...literals(node.whenTrue), ...literals(node.whenFalse)];
  return [];
}

/** Primer texto visible dentro de un elemento. */
function firstText(node: ts.JsxElement): string | null {
  for (const child of node.children) {
    if (ts.isJsxText(child) && child.text.trim()) return child.text.replace(/\s+/g, " ").trim();
    if (ts.isJsxElement(child) && !/^select$/i.test(child.openingElement.tagName.getText())) {
      const text = firstText(child);
      if (text) return text;
    }
    // Un dato antes que cualquier texto: la etiqueta no es fija.
    if (ts.isJsxExpression(child) && child.expression && !/^ids?$/.test(child.expression.getText())) return null;
  }
  return null;
}

/** Textos fijos que puede mostrar un botón, sin los de espera («Guardando…»). */
function buttonTexts(node: ts.Node): string[] {
  if (ts.isJsxText(node)) return [node.text];
  if (ts.isStringLiteralLike(node)) return [node.text];
  if (ts.isJsxExpression(node)) return node.expression ? buttonTexts(node.expression) : [];
  if (ts.isParenthesizedExpression(node)) return buttonTexts(node.expression);
  if (ts.isConditionalExpression(node)) return [...buttonTexts(node.whenTrue), ...buttonTexts(node.whenFalse)];
  if (ts.isBinaryExpression(node) && node.operatorToken.kind === ts.SyntaxKind.AmpersandAmpersandToken) return buttonTexts(node.right);
  if (ts.isJsxElement(node) || ts.isJsxFragment(node)) {
    const children = node.children.filter((child) => !ts.isJsxText(child) || child.text.trim());
    // Texto fijo junto a un dato («Nuevo {tipo}»): el texto completo no se conoce aquí.
    const dynamic = children.some((c) => ts.isJsxExpression(c) && c.expression && !buttonTexts(c).length);
    return dynamic ? [] : children.flatMap(buttonTexts);
  }
  return [];
}
const fixedTexts = (node: ts.Node) => buttonTexts(node).map((t) => t.replace(/\s+/g, " ").trim()).filter((t) => /\p{L}{2}/u.test(t) && !t.endsWith("…"));

function scan(code: string) {
  const file = ts.createSourceFile("x.tsx", code, ts.ScriptTarget.Latest, true, ts.ScriptKind.TSX);
  const fields: string[] = [];
  const buttons: string[] = [];
  const visit = (node: ts.Node) => {
    const opening = ts.isJsxElement(node) ? node.openingElement : ts.isJsxSelfClosingElement(node) ? node : null;
    if (opening) {
      const tag = opening.tagName.getText();
      const attribute = opening.attributes.properties.find((a): a is ts.JsxAttribute => ts.isJsxAttribute(a) && ["label", "text"].includes(a.name.getText()));
      if (/^button$/i.test(tag) && ts.isJsxElement(node)) buttons.push(...fixedTexts(node));
      const submit = opening.attributes.properties.find((a): a is ts.JsxAttribute => ts.isJsxAttribute(a) && ["submitLabel", "confirmLabel"].includes(a.name.getText()));
      if (submit?.initializer) buttons.push(...fixedTexts(submit.initializer));
      if (tag === "TouchButton") buttons.push(...literals(attribute?.initializer));
      else if (FIELD_TAGS.has(tag) && attribute) fields.push(...literals(attribute.initializer));
      else if (tag === "label" && ts.isJsxElement(node)) {
        const text = firstText(node);
        if (text) fields.push(text);
      } else if (tag === "SearchField") fields.push("Buscar");
    }
    ts.forEachChild(node, visit);
  };
  visit(file);
  return { fields: [...new Set(fields)], buttons: [...new Set(buttons)] };
}

const routesOf = (path: string) => WHERE.find(([pattern]) => pattern.test(path))?.[1];

describe("cobertura de la ayuda", () => {
  it("cada pantalla tiene su propia ayuda", () => {
    expect(ROUTES.filter((route) => !SCREENS[route])).toEqual([]);
    expect(screenHelp("/calidad/plan")?.titulo).toBe("Plan de calidad");
  });

  it("cada campo, filtro y botón tiene texto", () => {
    const missing: string[] = [];
    for (const [path, code] of Object.entries(sources)) {
      const { fields, buttons } = scan(code);
      if (fields.length + buttons.length === 0) continue;
      const routes = routesOf(path);
      if (!routes) {
        missing.push(`${path}: falta en WHERE`);
        continue;
      }
      for (const label of fields) if (!routes.some((route) => helpText(route, label))) missing.push(`${path}: campo «${label}»`);
      for (const label of buttons) if (!routes.some((route) => actionText(route, label))) missing.push(`${path}: botón «${label}»`);
    }
    for (const entity of Object.values(ENTITIES)) {
      for (const field of entity.fields) if (!helpText(entity.route, field.label)) missing.push(`${entity.route}: campo «${field.label}»`);
    }
    expect(missing).toEqual([]);
  });

  it("los textos son breves y sus prefijos existen", () => {
    const isScope = (scope: string) => scope === "*" || ROUTES.some((route) => route === scope || route.startsWith(`${scope}/`));
    for (const texts of [FIELDS, ACTIONS]) {
      expect(Object.keys(texts).filter((scope) => !isScope(scope))).toEqual([]);
      const all = Object.values(texts).flatMap((group) => Object.values(group));
      expect(all.filter((text) => text.length > 170 || !/[.»]$/.test(text))).toEqual([]);
    }
  });
});
