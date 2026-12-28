import { useState } from "react";
import { CircleHelp } from "lucide-react";
import { helpFor } from "../help/moduleHelp";
import { useRoute } from "../router";
import { Modal } from "./Modal";

/** Ayuda corta de la pantalla actual. */
export function HelpButton() {
  const { route } = useRoute();
  const [open, setOpen] = useState(false);
  const entry = helpFor(route);
  if (!entry) return null;
  return (
    <>
      <button type="button" onClick={() => setOpen(true)} className="ig-touch rounded-lg p-2 text-fg hover:bg-subtle" aria-label={`Ayuda: ${entry.title}`} title="Ayuda de esta pantalla">
        <CircleHelp size={20} aria-hidden="true" />
      </button>
      {open && (
        <Modal title={`Ayuda · ${entry.title}`} onClose={() => setOpen(false)} variant="dialog">
          <ul className="list-disc space-y-2 px-6 py-5 pl-10 text-sm">
            {entry.points.map((p) => <li key={p}>{p}</li>)}
          </ul>
        </Modal>
      )}
    </>
  );
}
