/** Tipo mínimo de `process.env` para la configuración y pruebas E2E (se ejecutan en Node; el proyecto no incluye @types/node). */
declare const process: { env: Record<string, string | undefined> };
