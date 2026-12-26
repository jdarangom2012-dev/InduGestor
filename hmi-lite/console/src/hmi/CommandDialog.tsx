import { useEffect, useRef, useState } from "react";
import {
  COMMAND_STATUS,
  RISK,
  api,
  commandReason,
  formatValue,
  newIdempotencyId,
  type ApiError,
  type Command,
  type Scalar,
  type WritableTag,
} from "../api";
import { Badge, Button, Field, Modal, inputClass } from "../ui";

/** Texto del valor como lo escribe la persona: «sí»/«no» para bool, número para lo demás. */
function parse(text: string, tag: WritableTag): Scalar | null {
  if (tag.data_type === "bool") {
    const t = text.trim().toLowerCase();
    if (["1", "si", "sí", "true", "activo", "on"].includes(t)) return true;
    if (["0", "no", "false", "inactivo", "off"].includes(t)) return false;
    return null;
  }
  const number = Number(text.replace(",", "."));
  return text.trim() === "" || Number.isNaN(number) ? null : number;
}

const show = (value: Scalar, unit: string | null) => formatValue(value, unit);

/** Rango o lista que la política permite, para mostrarlo junto al valor. */
export function limits(tag: WritableTag): string {
  if (tag.allowed_values?.length) return `Valores permitidos: ${tag.allowed_values.map((v) => show(v, tag.unit)).join(", ")}`;
  const parts = [];
  if (tag.min_value !== null && tag.min_value !== "") parts.push(`mínimo ${tag.min_value}`);
  if (tag.max_value !== null && tag.max_value !== "") parts.push(`máximo ${tag.max_value}`);
  return parts.length ? `Rango permitido: ${parts.join(", ")}${tag.unit ? ` ${tag.unit}` : ""}` : "";
}

/**
 * Diálogo de comando: muestra valor, unidad y riesgo, pide la confirmación que exige el riesgo
 * y sigue el comando hasta su estado final. Nunca da por hecha la escritura sin lectura de vuelta.
 */
export function CommandDialog({ tag, initial, onClose }: { tag: WritableTag; initial?: Scalar; onClose: () => void }) {
  const fixed = initial !== undefined;
  const [text, setText] = useState(fixed ? String(initial) : "");
  const [again, setAgain] = useState("");
  const [accepted, setAccepted] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [fields, setFields] = useState<Record<string, string[]>>({});
  const [busy, setBusy] = useState(false);
  const [command, setCommand] = useState<Command | null>(null);
  // Un solo identificador por diálogo: reintentar o hacer doble clic no crea otro comando.
  const idempotency = useRef(newIdempotencyId());
  const risk = RISK[tag.risk];
  const value = fixed ? (initial as Scalar) : parse(text, tag);

  useEffect(() => {
    if (!command || COMMAND_STATUS[command.status].final) return;
    const timer = window.setTimeout(() => {
      api<Command>(`/commands/${command.id}`).then(setCommand).catch(() => undefined);
    }, 750);
    return () => window.clearTimeout(timer);
  }, [command]);

  async function send() {
    if (value === null) {
      setFields({ value: [tag.data_type === "bool" ? "Escribe sí o no." : "Escribe un número."] });
      return;
    }
    setBusy(true);
    setError(null);
    setFields({});
    const body: Record<string, unknown> = { idempotency_id: idempotency.current, tag_id: tag.tag_id, value };
    if (tag.risk === "low") body.confirm = accepted;
    else body.confirm_value = parse(again, tag);
    try {
      setCommand(await api<Command>("/commands", { method: "POST", body }));
    } catch (exc) {
      const failure = exc as ApiError;
      setError(failure.message);
      setFields(failure.fields ?? {});
    } finally {
      setBusy(false);
    }
  }

  const ready = tag.risk === "low" ? accepted : again.trim() !== "";
  const status = command ? COMMAND_STATUS[command.status] : null;
  return (
    <Modal
      title={`Comando · ${tag.tag_code}`}
      onClose={onClose}
      footer={command ? <Button onClick={onClose}>Cerrar</Button> : (
        <>
          <Button onClick={onClose}>Cancelar</Button>
          <Button variant={tag.risk === "high" ? "danger" : "primary"} disabled={busy || !ready} onClick={send}>
            {tag.risk === "high" ? "Pedir aprobación" : "Enviar al equipo"}
          </Button>
        </>
      )}
    >
      <div className="flex flex-col gap-4">
        <div className="flex flex-wrap items-center gap-2">
          <span className="font-semibold text-heading">{tag.tag_name}</span>
          <Badge tone={risk.tone}>{risk.label}</Badge>
          <span className="text-xs text-muted">Política v{tag.number}</span>
        </div>
        {!command && (
          <>
            {fixed ? (
              <p className="rounded-lg border border-line p-3 text-lg font-semibold" data-testid="command-value">
                {show(initial as Scalar, tag.unit)}
              </p>
            ) : (
              <Field label={`Valor${tag.unit ? ` (${tag.unit})` : ""}`} error={fields.value} hint={limits(tag)}>
                {(id) => <input id={id} className={inputClass} inputMode={tag.data_type === "bool" ? "text" : "decimal"} value={text} onChange={(e) => setText(e.target.value)} autoComplete="off" />}
              </Field>
            )}
            <p className="text-sm text-muted">{risk.help}</p>
            {tag.risk === "low" ? (
              <label className="flex min-h-11 items-center gap-2 text-sm">
                <input type="checkbox" checked={accepted} onChange={(e) => setAccepted(e.target.checked)} />
                Confirmo que quiero escribir {value === null ? "este valor" : show(value, tag.unit)} en {tag.tag_code}.
              </label>
            ) : (
              <Field label="Escribe otra vez el valor" error={fields.confirm_value}>
                {(id) => <input id={id} className={inputClass} value={again} onChange={(e) => setAgain(e.target.value)} autoComplete="off" />}
              </Field>
            )}
            {tag.cooldown_left_s > 0 && <p className="text-sm text-warning">Espera {tag.cooldown_left_s} s desde el último comando de este tag.</p>}
          </>
        )}
        {error && <p role="alert" className="text-sm text-danger">{error}</p>}
        {command && status && (
          <div role="status" className="flex flex-col gap-2 rounded-lg border border-line p-3">
            <div className="flex items-center gap-2">
              <Badge tone={status.tone}>{status.label}</Badge>
              <span className="text-sm">{show(command.value, command.unit)}</span>
            </div>
            {command.status === "pending_approval" && <p className="text-sm">Otra persona con rol Supervisor o Ingeniería debe aprobarlo en «Comandos» antes de que venza.</p>}
            {command.status === "verified" && command.read_back !== null && <p className="text-sm">Leído de vuelta: {show(command.read_back, command.unit)}</p>}
            {command.status === "mismatch" && command.read_back !== null && <p className="text-sm text-danger">Se pidió {show(command.value, command.unit)} y el equipo tiene {show(command.read_back, command.unit)}.</p>}
            {command.reason && <p className="text-sm text-muted">{commandReason(command.reason)}</p>}
          </div>
        )}
      </div>
    </Modal>
  );
}
