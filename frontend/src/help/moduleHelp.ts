import type { Route } from "../router";

/** Ayuda corta por módulo (Sprint 17): qué es la pantalla y lo esencial para usarla. */
export type HelpEntry = { title: string; points: string[] };

const HELP: [prefix: string, entry: HelpEntry][] = [
  ["/piloto", { title: "Piloto", points: [
    "Una ronda prueba la versión instalada en una planta con escenarios por rol.",
    "Registra cada escenario como aprobado, fallido o bloqueado, siempre con evidencia; vale el último registro.",
    "Las incidencias van de S1 (detiene la operación) a S4 (cosmética) y guardan su línea de tiempo.",
    "El go exige todos los escenarios aprobados y ninguna S1 o S2 abierta; lo firma el administrador corporativo y el acta no se modifica.",
  ] }],
  ["/version", { title: "Versión y diagnóstico", points: [
    "Muestra la versión instalada, su manifiesto (migraciones e interfaz) y la compatibilidad con PostgreSQL y HMI Lite.",
    "Un respaldo solo cuenta cuando se restauró y verificó en un servidor alterno.",
    "El diagnóstico descargable sirve para soporte y nunca incluye contraseñas, claves ni direcciones.",
  ] }],
  ["/operacion", { title: "Operación del sistema", points: [
    "Salud de la base, colas, nodos edge y comandos periódicos, sin secretos.",
    "El mantenimiento seguro solo ofrece acciones de una lista cerrada, con vista previa, motivo y confirmación.",
  ] }],
  ["/tableros", { title: "Tableros", points: [
    "Indicadores de tu alcance por empresa, planta, línea y periodo.",
    "Los filtros quedan en la dirección: puedes compartir la vista.",
  ] }],
  ["/reportes", { title: "Reportes", points: [
    "Los reportes se generan en segundo plano; te llega una notificación cuando están listos.",
    "Solo traen filas de las plantas que puedes ver.",
  ] }],
  ["/integraciones", { title: "Integraciones", points: [
    "Mensajes con ERP, SCADA y archivos, con llave y firma.",
    "Un mensaje que no se pudo procesar queda en dead-letter con su motivo: nada se pierde.",
  ] }],
  ["/produccion", { title: "Producción", points: [
    "La terminal de la línea: tomar la orden liberada, iniciar, declarar bueno y rechazo, pausar con causa y cerrar.",
    "Una corrección nunca borra la declaración original: queda enlazada con motivo.",
  ] }],
  ["/ordenes", { title: "Órdenes", points: [
    "Crear, liberar, retener, dividir o reprogramar órdenes con receta aprobada.",
    "La importación analiza el archivo primero y solo confirma las filas válidas.",
  ] }],
  ["/materiales", { title: "Materiales", points: [
    "Saldos, movimientos, lotes y ubicaciones de inventario.",
    "Trazabilidad hacia atrás (qué se consumió) y hacia adelante (dónde se usó un lote).",
  ] }],
  ["/calidad", { title: "Calidad", points: [
    "Inspecciones en proceso según el plan de calidad del producto.",
    "Una medición fuera de rango abre la no conformidad; la liberación del lote queda registrada.",
  ] }],
  ["/paros", { title: "Paros", points: [
    "Registra y clasifica los paros por causa; el calendario productivo define el tiempo disponible.",
  ] }],
  ["/oee", { title: "OEE", points: [
    "Disponibilidad × rendimiento × calidad, calculado desde lo declarado, los paros y las velocidades ideales.",
  ] }],
  ["/recetas", { title: "Recetas", points: [
    "Las recetas son de la empresa: se diseñan en borrador, se envían y se aprueban.",
    "Compara versiones para ver los cambios de componentes y cantidades.",
  ] }],
  ["/recursos", { title: "Recursos industriales", points: [
    "Equipos, nodos edge, dispositivos y señales lógicas de la planta.",
    "Valida y publica la configuración; el diagnóstico muestra lo que falta antes de publicar.",
  ] }],
  ["/catalogos", { title: "Catálogos", points: [
    "Unidades, categorías, materiales, productos y terceros de la empresa.",
  ] }],
  ["/maestros", { title: "Organización", points: [
    "Empresas, sedes, plantas, áreas, líneas y turnos.",
  ] }],
  ["/seguridad", { title: "Seguridad", points: [
    "Usuarios, roles y asignaciones por empresa o planta; sesiones y auditoría.",
    "Los permisos se dan con un rol en un alcance, nunca directamente al usuario.",
  ] }],
  ["/notificaciones", { title: "Notificaciones", points: [
    "Avisos de tu alcance; elige cuáles quieres también por correo.",
  ] }],
];

export function helpFor(route: Route): HelpEntry | null {
  if (route === "/") return { title: "Resumen", points: ["Vista general de tu planta activa. Elige la planta en el selector superior."] };
  return HELP.find(([prefix]) => route.startsWith(prefix))?.[1] ?? null;
}
