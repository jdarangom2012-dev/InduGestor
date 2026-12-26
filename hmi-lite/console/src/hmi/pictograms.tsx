/**
 * Biblioteca fija de pictogramas de proceso (decisión 4): dibujos propios y simples en SVG que
 * usan los colores del tema. No se suben imágenes.
 */
const STROKE = { fill: "none", stroke: "var(--ig-heading)", strokeWidth: 3, strokeLinejoin: "round" as const };
const FILL = { fill: "var(--ig-subtle)", stroke: "var(--ig-heading)", strokeWidth: 3, strokeLinejoin: "round" as const };

const DRAWINGS: Record<string, { label: string; body: React.ReactNode }> = {
  mezclador: {
    label: "Mezclador",
    body: (
      <>
        <path d="M20 30 H80 V80 Q50 95 20 80 Z" {...FILL} />
        <path d="M50 10 V70 M35 60 H65 M38 72 H62" {...STROKE} />
        <rect x="42" y="4" width="16" height="10" {...FILL} />
      </>
    ),
  },
  silo: {
    label: "Silo",
    body: (
      <>
        <path d="M25 15 Q50 2 75 15 V65 L55 85 H45 L25 65 Z" {...FILL} />
        <path d="M45 85 V95 H55 V85" {...STROKE} />
      </>
    ),
  },
  tolva: {
    label: "Tolva",
    body: (
      <>
        <path d="M15 15 H85 L60 65 H40 Z" {...FILL} />
        <path d="M40 65 V85 H60 V65" {...STROKE} />
      </>
    ),
  },
  banda: {
    label: "Banda transportadora",
    body: (
      <>
        <rect x="8" y="40" width="84" height="20" rx="10" {...FILL} />
        <circle cx="18" cy="50" r="6" {...STROKE} />
        <circle cx="82" cy="50" r="6" {...STROKE} />
        <path d="M30 40 L35 25 H50 L55 40" {...STROKE} />
        <path d="M18 60 V85 M82 60 V85" {...STROKE} />
      </>
    ),
  },
  molino: {
    label: "Molino",
    body: (
      <>
        <rect x="20" y="35" width="60" height="45" rx="6" {...FILL} />
        <circle cx="50" cy="57" r="14" {...STROKE} />
        <path d="M50 43 V71 M36 57 H64" {...STROKE} />
        <path d="M38 35 L45 15 H55 L62 35" {...FILL} />
      </>
    ),
  },
  caldera: {
    label: "Caldera",
    body: (
      <>
        <rect x="20" y="25" width="60" height="60" rx="10" {...FILL} />
        <path d="M40 70 Q35 55 50 45 Q48 58 58 60 Q62 68 55 72" {...STROKE} />
        <path d="M65 25 V8 H75 V25" {...STROKE} />
      </>
    ),
  },
  ventilador: {
    label: "Ventilador",
    body: (
      <>
        <circle cx="50" cy="50" r="38" {...FILL} />
        <path d="M50 50 Q50 20 65 22 Q62 40 50 50 Q78 55 75 68 Q58 62 50 50 Q28 68 22 56 Q38 46 50 50" {...STROKE} />
      </>
    ),
  },
  bascula: {
    label: "Báscula",
    body: (
      <>
        <rect x="15" y="60" width="70" height="20" rx="4" {...FILL} />
        <path d="M30 60 V45 H70 V60" {...STROKE} />
        <rect x="38" y="66" width="24" height="8" {...STROKE} />
      </>
    ),
  },
  intercambiador: {
    label: "Intercambiador de calor",
    body: (
      <>
        <rect x="12" y="35" width="76" height="30" rx="15" {...FILL} />
        <path d="M25 50 L35 40 L45 60 L55 40 L65 60 L75 50" {...STROKE} />
        <path d="M30 35 V20 M70 65 V80" {...STROKE} />
      </>
    ),
  },
  filtro: {
    label: "Filtro",
    body: (
      <>
        <path d="M30 15 H70 V75 L60 88 H40 L30 75 Z" {...FILL} />
        <path d="M38 30 H62 M38 42 H62 M38 54 H62 M38 66 H62" {...STROKE} />
      </>
    ),
  },
  tuberia: {
    label: "Tubería",
    body: (
      <>
        <path d="M5 40 H60 Q70 40 70 50 V95 H86 V50 Q86 24 60 24 H5 Z" {...FILL} />
      </>
    ),
  },
  planta: {
    label: "Planta",
    body: (
      <>
        <path d="M10 85 V45 L30 55 V45 L50 55 V45 L70 55 V20 H85 V85 Z" {...FILL} />
        <path d="M20 70 H30 M45 70 H55 M70 70 H78" {...STROKE} />
      </>
    ),
  },
};

export const PICTOGRAM_LABELS: Record<string, string> = Object.fromEntries(
  Object.entries(DRAWINGS).map(([key, value]) => [key, value.label]),
);

export function Pictogram({ name }: { name: string }) {
  const drawing = DRAWINGS[name] ?? DRAWINGS.planta;
  return (
    <svg viewBox="0 0 100 100" className="mx-auto h-full max-h-full w-auto" role="img" aria-label={drawing.label}>
      {drawing.body}
    </svg>
  );
}
