import { useState, type FormEvent } from "react";
import { ApiError } from "../api/client";
import { Alert } from "./Alert";
import { Button, FormActions, TextArea } from "./form/Form";
import { Modal } from "./Modal";

type Props = {
  title: string;
  message: string;
  confirmLabel: string;
  /** Exige un motivo (desactivación). */
  requireReason?: boolean;
  /** Longitud mínima del motivo obligatorio (5 por defecto; el catálogo exige 10). */
  minReason?: number;
  destructive?: boolean;
  onConfirm: (reason: string) => Promise<void>;
  onClose: () => void;
};

/** Confirmación de acciones sensibles (activar, desactivar, eliminar) con motivo opcional u obligatorio. */
export function ConfirmDialog({ title, message, confirmLabel, requireReason, minReason = 5, destructive, onConfirm, onClose }: Props) {
  const [reason, setReason] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    if (requireReason && reason.trim().length < minReason) {
      setError(`Indica el motivo (mínimo ${minReason} caracteres).`);
      document.getElementById("confirm-reason")?.focus();
      return;
    }
    setBusy(true);
    setError(null);
    try {
      await onConfirm(reason.trim());
    } catch (reason) {
      const apiError = reason instanceof ApiError ? reason : null;
      setError(apiError?.fields.reason?.[0] ?? apiError?.message ?? "No se pudo completar la acción.");
      setBusy(false);
    }
  };

  return (
    <Modal variant="dialog" title={title} description={message} onClose={onClose}>
      <form onSubmit={(event) => void submit(event)} noValidate>
        <div className="space-y-4 px-5 py-5 sm:px-6">
          {error && <Alert tone="danger">{error}</Alert>}
          {requireReason !== undefined && (
            <div>
              <label htmlFor="confirm-reason" className="mb-1.5 block text-sm font-medium text-fg">
                Motivo{requireReason ? <span className="text-danger" aria-hidden="true"> *</span> : <span className="font-normal text-muted"> (opcional)</span>}
              </label>
              <TextArea
                id="confirm-reason"
                data-autofocus
                value={reason}
                maxLength={500}
                onChange={(event) => setReason(event.target.value)}
                invalid={Boolean(error && requireReason)}
                aria-required={requireReason || undefined}
              />
              <p className="mt-1.5 text-xs text-muted">Queda registrado en la auditoría con tu usuario y la fecha.</p>
            </div>
          )}
        </div>
        <FormActions>
          <Button type="button" variant="secondary" onClick={onClose}>Cancelar</Button>
          <Button type="submit" disabled={busy} className={destructive ? "!bg-danger hover:!bg-danger/90 !text-white" : ""}>
            {busy ? "Procesando…" : confirmLabel}
          </Button>
        </FormActions>
      </form>
    </Modal>
  );
}
