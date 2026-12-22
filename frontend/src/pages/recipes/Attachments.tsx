import { useState } from "react";
import { Download, Paperclip, Trash2 } from "lucide-react";
import { ApiError, api } from "../../api/client";
import { downloadFile } from "../../api/catalog";
import { DOCUMENT_TYPES, MAX_ATTACHMENT_BYTES, shortHash, uploadAttachment, type Attachment, type DocumentType, type VersionDetail } from "../../api/recipes";
import { formatDateTime } from "../../api/security";
import { ConfirmDialog } from "../../components/ConfirmDialog";
import { Button, Field, FormSection, Select } from "../../components/form/Form";
import { RecordForm } from "../assets/common";
import { fieldError } from "../catalog/common";
import { dangerRowButton, rowButton } from "../security/common";

const sizeText = (bytes: number) => (bytes >= 1024 * 1024 ? `${(bytes / 1024 / 1024).toFixed(1)} MB` : `${Math.max(1, Math.round(bytes / 1024))} KB`);

/** Adjuntos: los vinculantes forman parte del hash (por su SHA-256). */
export function Attachments({ version: v, onDone }: { version: VersionDetail; onDone: (message: string) => void }) {
  const [adding, setAdding] = useState(false);
  const [removing, setRemoving] = useState<Attachment | null>(null);
  const [downloadError, setDownloadError] = useState("");
  return (
    <section aria-labelledby="attachments" className="rounded-2xl border border-line bg-card px-5 py-5 shadow-sm sm:px-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 id="attachments" className="text-lg font-semibold text-heading">Adjuntos</h2>
          <p className="text-sm text-muted">PDF, PNG, JPG, TXT o CSV hasta 10 MB cada uno y 50 MB en total por versión. Los vinculantes forman parte del hash de la versión.</p>
        </div>
        {v.capabilities.edit && <Button type="button" variant="secondary" onClick={() => setAdding(true)}><Paperclip size={16} aria-hidden="true" />Agregar adjunto</Button>}
      </div>
      {downloadError && <p role="alert" className="mt-2 text-sm text-danger">{downloadError}</p>}
      {v.attachments.length === 0 ? <p className="mt-3 text-sm text-muted">Sin adjuntos.</p> : (
        <ul className="mt-3 space-y-2">
          {v.attachments.map((a) => (
            <li key={a.id} className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-line px-4 py-3 text-sm">
              <span className="min-w-0">
                <span className="block break-all font-medium">{a.file_name}</span>
                <span className="block text-xs text-muted">{a.document_type_label} · {sizeText(a.size)} · {a.is_binding ? "Vinculante" : "Informativo"} · <span className="font-technical" title={a.sha256}>{shortHash(a.sha256)}</span> · {formatDateTime(a.created_at)}</span>
              </span>
              <span className="flex gap-1">
                <button type="button" className={rowButton} aria-label={`Descargar ${a.file_name}`} onClick={() => { setDownloadError(""); downloadFile(`/recipe-attachments/${a.id}/download/`, a.file_name).catch((e: Error) => setDownloadError(e.message)); }}><Download size={15} aria-hidden="true" />Descargar</button>
                {v.capabilities.edit && <button type="button" className={dangerRowButton} aria-label={`Quitar ${a.file_name}`} onClick={() => setRemoving(a)}><Trash2 size={15} aria-hidden="true" />Quitar</button>}
              </span>
            </li>
          ))}
        </ul>
      )}
      {adding && <AddAttachment version={v} onClose={() => setAdding(false)} onSaved={(a) => { setAdding(false); onDone(`Adjunto ${a.file_name} agregado.`); }} />}
      {removing && (
        <ConfirmDialog
          title={`Quitar ${removing.file_name}`}
          message="Se quita del borrador. Queda registrado en la auditoría."
          confirmLabel="Quitar"
          destructive
          onClose={() => setRemoving(null)}
          onConfirm={async () => {
            await api(`/recipe-attachments/${removing.id}/`, { method: "DELETE" });
            const name = removing.file_name;
            setRemoving(null);
            onDone(`Adjunto ${name} quitado.`);
          }}
        />
      )}
    </section>
  );
}

function AddAttachment({ version: v, onClose, onSaved }: { version: VersionDetail; onClose: () => void; onSaved: (a: Attachment) => void }) {
  const [file, setFile] = useState<File | null>(null);
  const [documentType, setDocumentType] = useState<DocumentType>("specification");
  const [binding, setBinding] = useState(true);
  return (
    <RecordForm
      title="Agregar adjunto"
      description={`Versión ${v.version_no} (borrador).`}
      submitLabel="Agregar"
      onClose={onClose}
      onSubmit={async () => {
        if (!file) throw new ApiError(400, "Elige un archivo.", "invalid", { file: ["Elige un archivo."] });
        if (file.size > MAX_ATTACHMENT_BYTES) throw new ApiError(400, "El archivo supera 10 MB.", "invalid", { file: ["El archivo supera 10 MB."] });
        onSaved(await uploadAttachment(v.id, file, documentType, binding));
      }}
    >
      {(errors) => (
        <FormSection title="Archivo">
          <Field label="Archivo" required span={6} error={fieldError(errors, "file")}>{({ id, describedBy }) => <input id={id} type="file" accept=".pdf,.png,.jpg,.jpeg,.txt,.csv" onChange={(e) => setFile(e.target.files?.[0] ?? null)} aria-describedby={describedBy} className="block w-full text-sm" />}</Field>
          <Field label="Tipo de documento" error={fieldError(errors, "document_type")}>{({ id, describedBy }) => (
            <Select id={id} value={documentType} onChange={(e) => setDocumentType(e.target.value as DocumentType)} aria-describedby={describedBy}>
              {DOCUMENT_TYPES.map(([value, label]) => <option key={value} value={value}>{label}</option>)}
            </Select>
          )}</Field>
          <Field label="Uso">{({ id }) => (
            <Select id={id} value={binding ? "true" : "false"} onChange={(e) => setBinding(e.target.value === "true")}>
              <option value="true">Vinculante (entra en el hash)</option>
              <option value="false">Informativo</option>
            </Select>
          )}</Field>
        </FormSection>
      )}
    </RecordForm>
  );
}
