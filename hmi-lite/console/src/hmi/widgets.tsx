import { useEffect, useState, type ReactNode } from "react";
import {
  ALARM_STATE,
  QUALITY,
  SEVERITY,
  api,
  formatValue,
  type AlarmSnapshot,
  type Scalar,
  type Severity,
  type Tone,
  type TrendResult,
  type Value,
  type Widget,
  type WritableTag,
} from "../api";
import { Badge } from "../ui";
import { Pictogram } from "./pictograms";

export const toneVar: Record<Tone, string> = {
  success: "var(--ig-success)",
  warning: "var(--ig-warning)",
  danger: "var(--ig-danger)",
  info: "var(--ig-info)",
  accent: "var(--ig-accent)",
  neutral: "var(--ig-muted)",
};

export interface WidgetContext {
  values: Record<string, Value>;
  alarms: AlarmSnapshot | null;
  /** El canal está cortado: todo valor se muestra como viejo. */
  stale: boolean;
  /** En el editor no se piden tendencias al nodo. */
  design?: boolean;
  /** Sprint 14: tags con política publicada, por id. Sin política, el widget queda en solo lectura. */
  writable?: Record<string, WritableTag>;
  /** Abre el diálogo de comando; el nodo decide si se permite. */
  onCommand?: (tag: WritableTag, value?: Scalar) => void;
}

const SIZE = { sm: "text-sm", md: "text-base", lg: "text-xl", xl: "text-3xl" } as const;
const ALIGN = { start: "text-left", center: "text-center", end: "text-right" } as const;
const SEVERITY_ORDER: Severity[] = ["critical", "high", "medium", "low"];

function prop<T>(widget: Widget, key: string, fallback: T): T {
  const value = widget.props?.[key];
  return value === undefined || value === null || value === "" ? fallback : (value as T);
}

function binding(widget: Widget, key: string): string | undefined {
  const value = widget.bindings?.[key];
  return typeof value === "string" ? value : undefined;
}

/** Calidad que la pantalla debe advertir: mala, vieja, sin datos o canal cortado. */
function qualityNote(value: Value | undefined, ctx: WidgetContext): ReactNode {
  if (ctx.design) return null;
  if (ctx.stale) return <Badge tone="neutral">Viejo</Badge>;
  if (!value) return <Badge tone="neutral">Sin datos</Badge>;
  if (value.quality === "good") return null;
  return <Badge tone={QUALITY[value.quality].tone}>{QUALITY[value.quality].label}</Badge>;
}

function usable(value: Value | undefined, stale: boolean): boolean {
  return !!value && !stale && (value.quality === "good" || value.quality === "uncertain");
}

/** ¿Se muestra el widget? Solo depende de un tag sí/no (decisión 6). */
export function isVisible(widget: Widget, ctx: WidgetContext): boolean {
  if (!widget.visibility || ctx.design) return true;
  const value = ctx.values[widget.visibility.tag];
  if (!value || typeof value.value !== "boolean") return false;
  return value.value === (widget.visibility.equals ?? true);
}

function Frame({ label, note, children }: { label?: string; note?: ReactNode; children: ReactNode }) {
  return (
    <div className="flex h-full flex-col overflow-hidden rounded-lg border border-line bg-card p-2">
      {(label || note) && (
        <div className="mb-1 flex items-center justify-between gap-1">
          {label && <span className="truncate text-xs font-semibold text-heading">{label}</span>}
          {note}
        </div>
      )}
      <div className="min-h-0 flex-1">{children}</div>
    </div>
  );
}

/** Valor corto para widgets gráficos: un decimal y la unidad. */
function shortValue(value: Value | undefined): string {
  if (!value || value.value === null) return "—";
  if (typeof value.value !== "number") return formatValue(value.value, value.unit);
  const text = value.value.toLocaleString("es-CO", { maximumFractionDigits: 1 });
  return value.unit ? `${text} ${value.unit}` : text;
}

function numberOf(value: Value | undefined): number | null {
  if (!value || typeof value.value !== "number") return null;
  return value.value;
}

function Level({ widget, ctx, tagKey, vertical }: { widget: Widget; ctx: WidgetContext; tagKey: string; vertical: boolean }) {
  const value = ctx.values[binding(widget, tagKey) ?? ""];
  const min = Number(prop(widget, "min", 0));
  const max = Number(prop(widget, "max", 100));
  const number = numberOf(value);
  const ratio = number === null ? 0 : Math.min(1, Math.max(0, (number - min) / (max - min || 1)));
  const ok = usable(value, ctx.stale);
  const text = shortValue(value);
  const fill = ok ? "var(--ig-accent)" : "var(--ig-line-strong)";
  return (
    <Frame label={prop(widget, "label", "")} note={qualityNote(value, ctx)}>
      <div className={`flex h-full ${vertical ? "flex-row items-end gap-2" : "flex-col justify-center gap-1"}`}>
        <div
          role="meter"
          aria-valuemin={min}
          aria-valuemax={max}
          aria-valuenow={number ?? undefined}
          aria-label={prop(widget, "label", "Nivel")}
          className={`relative overflow-hidden rounded bg-subtle ${vertical ? "h-full w-8" : "h-5 w-full"}`}
        >
          <div
            className="absolute bottom-0 left-0"
            style={vertical ? { height: `${ratio * 100}%`, width: "100%", background: fill } : { width: `${ratio * 100}%`, height: "100%", background: fill }}
          />
        </div>
        <span className="whitespace-nowrap font-technical text-sm text-fg">{text}</span>
      </div>
    </Frame>
  );
}

function Tank({ widget, ctx }: { widget: Widget; ctx: WidgetContext }) {
  const value = ctx.values[binding(widget, "level") ?? ""];
  const min = Number(prop(widget, "min", 0));
  const max = Number(prop(widget, "max", 100));
  const number = numberOf(value);
  const ratio = number === null ? 0 : Math.min(1, Math.max(0, (number - min) / (max - min || 1)));
  const ok = usable(value, ctx.stale);
  const top = 12 + (1 - ratio) * 76;
  return (
    <Frame label={prop(widget, "label", "")} note={qualityNote(value, ctx)}>
      <div className="flex h-full items-center gap-2">
        <svg viewBox="0 0 60 100" className="h-full max-h-full w-auto" role="img"
          aria-label={`${prop(widget, "label", "Tanque")}: ${value ? shortValue(value) : "sin dato"}`}>
          <path d="M6 12 Q30 0 54 12 V88 Q30 100 6 88 Z" fill="var(--ig-subtle)" stroke="var(--ig-line-strong)" strokeWidth="2" />
          <clipPath id={`tank-${widget.id}`}><path d="M6 12 Q30 0 54 12 V88 Q30 100 6 88 Z" /></clipPath>
          <rect x="0" y={top} width="60" height={100 - top} clipPath={`url(#tank-${widget.id})`}
            fill={ok ? "var(--ig-accent)" : "var(--ig-line-strong)"} opacity="0.85" />
        </svg>
        <span className="whitespace-nowrap font-technical text-lg text-fg">{shortValue(value)}</span>
      </div>
    </Frame>
  );
}

const EQUIPMENT: Record<string, { on: string; off: string; key: string }> = {
  motor: { on: "En marcha", off: "Detenido", key: "running" },
  pump: { on: "En marcha", off: "Detenida", key: "running" },
  valve: { on: "Abierta", off: "Cerrada", key: "open" },
};

function EquipmentSymbol({ type, color }: { type: string; color: string }) {
  if (type === "valve") {
    return (
      <svg viewBox="0 0 60 40" className="h-full w-auto" aria-hidden="true">
        <path d="M4 6 L30 20 L4 34 Z M56 6 L30 20 L56 34 Z" fill={color} stroke="var(--ig-fg)" strokeWidth="1.5" />
        <path d="M30 20 V4 M22 4 H38" stroke="var(--ig-fg)" strokeWidth="2" />
      </svg>
    );
  }
  if (type === "pump") {
    return (
      <svg viewBox="0 0 60 60" className="h-full w-auto" aria-hidden="true">
        <circle cx="30" cy="30" r="22" fill={color} stroke="var(--ig-fg)" strokeWidth="2" />
        <path d="M30 8 L52 30 L30 52" fill="none" stroke="var(--ig-fg)" strokeWidth="2" />
      </svg>
    );
  }
  return (
    <svg viewBox="0 0 60 60" className="h-full w-auto" aria-hidden="true">
      <circle cx="30" cy="30" r="22" fill={color} stroke="var(--ig-fg)" strokeWidth="2" />
      <text x="30" y="37" textAnchor="middle" fontSize="20" fontWeight="700" fill="var(--ig-fg)">M</text>
    </svg>
  );
}

function Equipment({ widget, ctx }: { widget: Widget; ctx: WidgetContext }) {
  const spec = EQUIPMENT[widget.type];
  const state = ctx.values[binding(widget, spec.key) ?? ""];
  const faultTag = binding(widget, "fault");
  const fault = faultTag ? ctx.values[faultTag] : undefined;
  let tone: Tone = "neutral";
  let text = "Sin dato";
  if (usable(state, ctx.stale)) {
    if (usable(fault, ctx.stale) && fault!.value === true) {
      tone = "danger";
      text = "Falla";
    } else if (state!.value === true) {
      tone = "success";
      text = spec.on;
    } else {
      tone = "neutral";
      text = spec.off;
    }
  }
  return (
    <Frame label={prop(widget, "label", "")} note={qualityNote(state, ctx)}>
      <div className="flex h-full items-center gap-2">
        <div className="h-full max-h-16 min-h-8"><EquipmentSymbol type={widget.type} color={toneVar[tone]} /></div>
        <Badge tone={tone}>{text}</Badge>
      </div>
    </Frame>
  );
}

function ValueWidget({ widget, ctx }: { widget: Widget; ctx: WidgetContext }) {
  const value = ctx.values[binding(widget, "tag") ?? ""];
  const decimals = Number(prop(widget, "decimals", 1));
  let text = "—";
  if (value && value.value !== null) {
    text = typeof value.value === "number"
      ? `${value.value.toLocaleString("es-CO", { minimumFractionDigits: decimals, maximumFractionDigits: decimals })}${value.unit ? ` ${value.unit}` : ""}`
      : formatValue(value.value, value.unit);
  }
  return (
    <Frame label={prop(widget, "label", value?.tag_code ?? "")} note={qualityNote(value, ctx)}>
      <p className={`font-technical text-2xl ${usable(value, ctx.stale) ? "text-fg" : "text-muted"}`}>{text}</p>
    </Frame>
  );
}

/** Por qué un widget de escritura no se puede usar ahora (o null si se puede). */
function blocked(tag: WritableTag | undefined, ctx: WidgetContext): string | null {
  if (ctx.design) return "Vista de diseño";
  if (!tag) return "Solo lectura: sin política publicada";
  if (!tag.can_request) return "Tu rol no puede pedir este comando";
  if (ctx.stale) return "Sin conexión con el nodo";
  if (tag.in_flight) return "Hay un comando en curso";
  return null;
}

function Setpoint({ widget, ctx }: { widget: Widget; ctx: WidgetContext }) {
  const tagId = binding(widget, "tag") ?? "";
  const value = ctx.values[tagId];
  const tag = ctx.writable?.[tagId];
  const decimals = Number(prop(widget, "decimals", 1));
  const reason = blocked(tag, ctx);
  const text = numberOf(value) === null
    ? "—"
    : `${numberOf(value)!.toLocaleString("es-CO", { minimumFractionDigits: decimals, maximumFractionDigits: decimals })}${value?.unit ? ` ${value.unit}` : ""}`;
  return (
    <Frame label={prop(widget, "label", value?.tag_code ?? "Consigna")} note={qualityNote(value, ctx)}>
      <div className="flex h-full items-center justify-between gap-2">
        <p className={`font-technical text-2xl ${usable(value, ctx.stale) ? "text-fg" : "text-muted"}`}>{text}</p>
        <button type="button" disabled={!!reason} title={reason ?? undefined}
          aria-label={`Cambiar consigna ${tag?.tag_code ?? tagId}${reason ? ` (${reason})` : ""}`}
          onClick={() => tag && ctx.onCommand?.(tag)}
          className="ig-touch min-h-11 shrink-0 rounded-lg border border-line-strong px-3 text-sm font-semibold enabled:hover:bg-subtle disabled:cursor-not-allowed disabled:opacity-50">
          Cambiar
        </button>
      </div>
    </Frame>
  );
}

function buttonValue(widget: Widget): Scalar {
  const action = prop<string>(widget, "action", "on");
  if (action === "value") return Number(prop(widget, "value", 0));
  return action === "on";
}

function CommandButton({ widget, ctx }: { widget: Widget; ctx: WidgetContext }) {
  const tagId = binding(widget, "tag") ?? "";
  const tag = ctx.writable?.[tagId];
  const reason = blocked(tag, ctx);
  const value = buttonValue(widget);
  const label = prop(widget, "text", "Enviar");
  return (
    <Frame label={prop(widget, "label", "")}>
      <button type="button" disabled={!!reason} title={reason ?? undefined}
        aria-label={`${label}${reason ? ` (${reason})` : ""}`}
        onClick={() => tag && ctx.onCommand?.(tag, value)}
        className="ig-touch h-full min-h-11 w-full rounded-lg bg-accent px-3 text-sm font-semibold text-on-accent enabled:hover:bg-accent-hover disabled:cursor-not-allowed disabled:bg-subtle disabled:text-muted">
        {label}
      </button>
      {reason && !ctx.design && <p className="mt-1 truncate text-xs text-muted">{reason}</p>}
    </Frame>
  );
}

function Indicator({ widget, ctx }: { widget: Widget; ctx: WidgetContext }) {
  const value = ctx.values[binding(widget, "tag") ?? ""];
  const on = usable(value, ctx.stale) && value!.value === true;
  const known = usable(value, ctx.stale) && typeof value!.value === "boolean";
  const tone = known ? (on ? prop<Tone>(widget, "on_tone", "success") : prop<Tone>(widget, "off_tone", "neutral")) : "neutral";
  const text = known ? (on ? prop(widget, "on_text", "Activo") : prop(widget, "off_text", "Inactivo")) : "Sin dato";
  return (
    <Frame label={prop(widget, "label", "")} note={qualityNote(value, ctx)}>
      <Badge tone={tone}>{text}</Badge>
    </Frame>
  );
}

function StateWidget({ widget, ctx }: { widget: Widget; ctx: WidgetContext }) {
  const value = ctx.values[binding(widget, "tag") ?? ""];
  const states = prop<{ value: number; text: string; tone?: Tone }[]>(widget, "states", []);
  let tone: Tone = "neutral";
  let text = "Sin dato";
  if (usable(value, ctx.stale)) {
    const raw = typeof value!.value === "boolean" ? Number(value!.value) : value!.value;
    const match = states.find((s) => s.value === raw);
    tone = match?.tone ?? "neutral";
    text = match?.text ?? prop(widget, "default_text", String(raw));
  }
  return (
    <Frame label={prop(widget, "label", "")} note={qualityNote(value, ctx)}>
      <Badge tone={tone}>{text}</Badge>
    </Frame>
  );
}

function AlarmList({ widget, ctx }: { widget: Widget; ctx: WidgetContext }) {
  const tags = (widget.bindings?.tags as string[] | undefined) ?? [];
  const limit = SEVERITY_ORDER.indexOf(prop<Severity>(widget, "min_severity", "low"));
  const items = (ctx.alarms?.results ?? []).filter(
    (a) => (tags.length === 0 || tags.includes(a.tag_id)) && SEVERITY_ORDER.indexOf(a.severity) <= limit,
  );
  return (
    <Frame label={prop(widget, "label", "Alarmas")} note={ctx.stale ? <Badge tone="neutral">Viejo</Badge> : null}>
      {items.length === 0 ? (
        <p className="text-sm text-muted">{ctx.design ? "Lista de alarmas del nodo" : "Sin alarmas."}</p>
      ) : (
        <ul className="flex h-full flex-col gap-1 overflow-y-auto text-sm">
          {items.map((a) => (
            <li key={a.rule_id} className="flex flex-wrap items-center gap-1">
              <Badge tone={SEVERITY[a.severity].tone}>{SEVERITY[a.severity].label}</Badge>
              <span className="font-medium">{a.message}</span>
              <span className="text-xs text-muted">{a.evaluable ? ALARM_STATE[a.state].label : "Sin dato confiable"}</span>
            </li>
          ))}
        </ul>
      )}
    </Frame>
  );
}

const SERIES_COLORS = ["var(--ig-accent)", "var(--ig-energy)", "var(--ig-info)", "var(--ig-success)", "var(--ig-warning)", "var(--ig-danger)", "var(--ig-heading)", "var(--ig-muted)"];

/** Gráfica de varias series: línea del promedio y banda mínimo–máximo por tramo. */
export function TrendChart({ data, height = 160 }: { data: TrendResult; height?: number }) {
  const width = 600;
  const from = Date.parse(data.from);
  const to = Date.parse(data.to);
  const all = data.series.flatMap((s) => s.points.flatMap((p) => [p.min, p.max]));
  if (all.length === 0) return <p className="text-sm text-muted">No hay muestras en este rango.</p>;
  const min = Math.min(...all);
  const max = Math.max(...all);
  const span = max - min || 1;
  const x = (t: string) => ((Date.parse(t) - from) / (to - from || 1)) * width;
  const y = (v: number) => height - 6 - ((v - min) / span) * (height - 12);
  return (
    <figure>
      <svg viewBox={`0 0 ${width} ${height}`} className="w-full" style={{ height }} preserveAspectRatio="none" role="img"
        aria-label={`Tendencia de ${data.series.map((s) => s.tag_code).join(", ")}`}>
        {data.series.map((s, i) => {
          if (s.points.length === 0) return null;
          const color = SERIES_COLORS[i % SERIES_COLORS.length];
          const band = `${s.points.map((p, j) => `${j ? "L" : "M"}${x(p.t).toFixed(1)},${y(p.max).toFixed(1)}`).join(" ")} ${[...s.points].reverse().map((p) => `L${x(p.t).toFixed(1)},${y(p.min).toFixed(1)}`).join(" ")} Z`;
          const line = s.points.map((p, j) => `${j ? "L" : "M"}${x(p.t).toFixed(1)},${y(p.avg).toFixed(1)}`).join(" ");
          return (
            <g key={s.tag_id}>
              <path d={band} fill={color} opacity="0.15" />
              <path d={line} fill="none" stroke={color} strokeWidth="2" vectorEffect="non-scaling-stroke" />
            </g>
          );
        })}
      </svg>
      <figcaption className="mt-1 flex flex-wrap gap-x-4 gap-y-1 text-xs text-muted">
        {data.series.map((s, i) => (
          <span key={s.tag_id} className="inline-flex items-center gap-1">
            <span className="inline-block h-2 w-4 rounded" style={{ background: SERIES_COLORS[i % SERIES_COLORS.length] }} aria-hidden="true" />
            {s.tag_code}{s.unit ? ` (${s.unit})` : ""}
          </span>
        ))}
        <span>Mín. {min.toLocaleString("es-CO", { maximumFractionDigits: 3 })} · Máx. {max.toLocaleString("es-CO", { maximumFractionDigits: 3 })}</span>
      </figcaption>
    </figure>
  );
}

function TrendWidget({ widget, ctx }: { widget: Widget; ctx: WidgetContext }) {
  const tags = (widget.bindings?.tags as string[] | undefined) ?? [];
  const minutes = Number(prop(widget, "window_minutes", 10));
  const [data, setData] = useState<TrendResult | null>(null);
  const key = tags.join(",");
  useEffect(() => {
    if (ctx.design || !key) return;
    let alive = true;
    const load = () => {
      const to = new Date();
      const from = new Date(to.getTime() - minutes * 60_000);
      const query = new URLSearchParams({ tags: key, from: from.toISOString(), to: to.toISOString() });
      api<TrendResult>(`/trends?${query}`).then((result) => alive && setData(result)).catch(() => undefined);
    };
    load();
    const timer = window.setInterval(load, 10_000);
    return () => {
      alive = false;
      window.clearInterval(timer);
    };
  }, [key, minutes, ctx.design]);
  return (
    <Frame label={prop(widget, "label", "Tendencia")} note={ctx.stale ? <Badge tone="neutral">Viejo</Badge> : null}>
      {ctx.design || !data ? <p className="text-sm text-muted">Tendencia de {tags.length} tag(s), últimos {minutes} min</p> : <TrendChart data={data} height={Math.max(60, widget.h * 36 - 70)} />}
    </Frame>
  );
}

export function WidgetView({ widget, ctx }: { widget: Widget; ctx: WidgetContext }) {
  switch (widget.type) {
    case "text": {
      const size = prop<keyof typeof SIZE>(widget, "size", "md");
      const align = prop<keyof typeof ALIGN>(widget, "align", "start");
      return <p className={`h-full overflow-hidden p-1 font-semibold text-heading ${SIZE[size]} ${ALIGN[align]}`}>{prop(widget, "text", "")}</p>;
    }
    case "value":
      return <ValueWidget widget={widget} ctx={ctx} />;
    case "indicator":
      return <Indicator widget={widget} ctx={ctx} />;
    case "state":
      return <StateWidget widget={widget} ctx={ctx} />;
    case "bar":
      return <Level widget={widget} ctx={ctx} tagKey="tag" vertical={prop<string>(widget, "orientation", "horizontal") === "vertical"} />;
    case "tank":
      return <Tank widget={widget} ctx={ctx} />;
    case "motor":
    case "pump":
    case "valve":
      return <Equipment widget={widget} ctx={ctx} />;
    case "image":
      return (
        <Frame label={prop(widget, "label", "")}>
          <Pictogram name={prop(widget, "pictogram", "planta")} />
        </Frame>
      );
    case "trend":
      return <TrendWidget widget={widget} ctx={ctx} />;
    case "alarm":
      return <AlarmList widget={widget} ctx={ctx} />;
    case "setpoint":
      return <Setpoint widget={widget} ctx={ctx} />;
    case "button":
      return <CommandButton widget={widget} ctx={ctx} />;
    default:
      return <Frame label="Widget desconocido"><span /></Frame>;
  }
}

export const ROW_PX = 36;

/** Cuadrícula de 24 columnas; cada widget ocupa sus celdas y se apila por capa. */
export function GridCanvas({ rows, children, className = "" }: { rows: number; children: ReactNode; className?: string }) {
  return (
    <div
      className={`relative grid gap-1 ${className}`}
      style={{ gridTemplateColumns: "repeat(24, minmax(0, 1fr))", gridTemplateRows: `repeat(${rows}, ${ROW_PX}px)` }}
    >
      {children}
    </div>
  );
}

export function cellStyle(widget: Widget): React.CSSProperties {
  return {
    gridColumn: `${widget.x + 1} / span ${widget.w}`,
    gridRow: `${widget.y + 1} / span ${widget.h}`,
    zIndex: widget.z ?? 0,
  };
}

/** Tags que usa un layout, para pedirlos al canal en vivo. */
export function layoutTags(widgets: Widget[]): string[] {
  const found = new Set<string>();
  for (const widget of widgets) {
    for (const value of Object.values(widget.bindings ?? {})) {
      if (typeof value === "string") found.add(value);
      else value.forEach((v) => found.add(v));
    }
    if (widget.visibility) found.add(widget.visibility.tag);
  }
  return [...found];
}
