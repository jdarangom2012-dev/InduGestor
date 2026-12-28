// Huella de la interfaz compilada (Sprint 17, decisión 3): escribe dist/build-manifest.json con
// la versión y el SHA-256 de cada archivo. La página «Versión y diagnóstico» la compara con la
// versión del servidor.
import { createHash } from "node:crypto";
import { readFileSync, readdirSync, statSync, writeFileSync } from "node:fs";
import { join, relative } from "node:path";

const root = process.argv[2] ?? "dist";
const pkg = JSON.parse(readFileSync(new URL("../package.json", import.meta.url), "utf8"));
const files = {};
function walk(dir) {
  for (const name of readdirSync(dir).sort()) {
    const full = join(dir, name);
    if (statSync(full).isDirectory()) walk(full);
    else if (name !== "build-manifest.json") files[relative(root, full).replaceAll("\\", "/")] = createHash("sha256").update(readFileSync(full)).digest("hex");
  }
}
walk(root);
const digest = createHash("sha256").update(JSON.stringify(files)).digest("hex");
writeFileSync(join(root, "build-manifest.json"), JSON.stringify({ name: pkg.name, version: pkg.version, digest, files }, null, 2));
console.log(`build-manifest.json: ${Object.keys(files).length} archivos, ${digest.slice(0, 12)}`);
