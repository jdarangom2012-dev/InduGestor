// Datos de demostración. Se reemplazarán por la API de Django (/api/v1).
export type Tone = "success" | "warning" | "danger" | "info" | "accent" | "energy" | "neutral";

export const metrics = [
  { label: "Producción del turno", value: "24.860", unit: "kg", delta: "+8,4%", deltaTone: "success", tone: "accent", icon: "package" },
  { label: "OEE promedio", value: "86,7", unit: "%", delta: "+2,1%", deltaTone: "success", tone: "info", icon: "gauge" },
  { label: "Órdenes activas", value: "6", unit: "de 9", delta: "3 próximas", deltaTone: "neutral", tone: "energy", icon: "activity" },
  { label: "Alertas abiertas", value: "3", unit: "eventos", delta: "1 prioritaria", deltaTone: "danger", tone: "danger", icon: "alert" },
] as const;

export type OrderStatus = "En proceso" | "Por liberar" | "Programada" | "Detenida";
export const orders: { code: string; product: string; line: string; progress: number; batches: [number, number]; status: OrderStatus }[] = [
  { code: "OP-2027-0148", product: "Producto A-104", line: "Línea 01", progress: 78, batches: [6, 12], status: "En proceso" },
  { code: "OP-2027-0149", product: "Producto B-220", line: "Línea 02", progress: 46, batches: [3, 10], status: "En proceso" },
  { code: "OP-2027-0150", product: "Producto C-018", line: "Línea 03", progress: 100, batches: [8, 8], status: "Por liberar" },
  { code: "OP-2027-0151", product: "Producto A-108", line: "Línea 01", progress: 0, batches: [0, 6], status: "Programada" },
];

export const lines: { name: string; state: string; value: number; tone: Tone }[] = [
  { name: "Línea 01", state: "Produciendo", value: 86, tone: "success" },
  { name: "Línea 02", state: "Produciendo", value: 74, tone: "success" },
  { name: "Línea 03", state: "Cambio de producto", value: 42, tone: "warning" },
  { name: "Línea 04", state: "Detenida", value: 0, tone: "danger" },
];

// kg por hora de las últimas 12 horas (la hora más reciente al final).
export const hourlyKg = [1680, 2320, 2080, 2760, 2560, 3280, 3040, 3520, 3240, 3760, 3440, 3640];

export const products = ["Producto A-104", "Producto A-108", "Producto B-220", "Producto C-018"];
export const productionLines = ["Línea 01", "Línea 02", "Línea 03", "Línea 04"];
export const plants = [
  { id: "bog", name: "Planta Principal", city: "Bogotá · Colombia" },
  { id: "med", name: "Planta Norte", city: "Medellín · Colombia" },
];

// Batches (lotes de fabricación) del turno. En la base anterior: prd_lotes.
// "Habilitado" = batch que se está ejecutando actualmente (definición del equipo de planta).
export const batchSummary = {
  processed: 18, // terminados en el turno
  planned: 32, // programados para el turno
  blocked: 2, // en espera: falta material, aprobación o equipo
  avgCycleMin: 24,
  targetCycleMin: 22,
};

export const runningBatches = [
  { order: "OP-2027-0148", line: "Línea 01", step: "Dosificación", stepIndex: 3, steps: 5, of: "7 de 12" },
  { order: "OP-2027-0149", line: "Línea 02", step: "Mezcla", stepIndex: 2, steps: 5, of: "4 de 10" },
];
