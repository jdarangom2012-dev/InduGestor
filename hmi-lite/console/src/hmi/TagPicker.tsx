import { useEffect, useState } from "react";
import { api, type DataType, type Page, type Tag } from "../api";
import { inputClass } from "../ui";

export type TagNames = Record<string, Pick<Tag, "id" | "code" | "name" | "data_type" | "unit">>;

/** Carga los tags que ya nombra el layout, para mostrar sus códigos. */
export function useTagNames(ids: string[]): [TagNames, (tags: Tag[]) => void] {
  const [names, setNames] = useState<TagNames>({});
  const key = [...new Set(ids)].sort().join(",");
  useEffect(() => {
    const missing = key.split(",").filter((id) => id && !names[id]);
    if (missing.length === 0) return;
    let alive = true;
    Promise.all(missing.map((id) => api<Tag>(`/tags/${encodeURIComponent(id)}`).catch(() => null))).then((found) => {
      if (!alive) return;
      setNames((prev) => {
        const next = { ...prev };
        for (const tag of found) if (tag) next[tag.id] = tag;
        return next;
      });
    });
    return () => {
      alive = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key]);
  const remember = (tags: Tag[]) => setNames((prev) => ({ ...prev, ...Object.fromEntries(tags.map((t) => [t.id, t])) }));
  return [names, remember];
}

/** Buscador de tags que solo ofrece los tipos que acepta el enlace. */
export function TagPicker({
  id, value, types, names, onRemember, onChange, allowEmpty,
}: {
  id: string;
  value: string | undefined;
  types: DataType[];
  names: TagNames;
  onRemember: (tags: Tag[]) => void;
  onChange: (tagId: string | undefined) => void;
  allowEmpty: boolean;
}) {
  const [query, setQuery] = useState("");
  const [options, setOptions] = useState<Tag[]>([]);
  useEffect(() => {
    let alive = true;
    const timer = window.setTimeout(() => {
      const params = new URLSearchParams({ page_size: "50" });
      if (query) params.set("q", query);
      if (types.length === 1) params.set("data_type", types[0]);
      api<Page<Tag>>(`/tags?${params}`).then((data) => {
        if (!alive) return;
        const allowed = data.results.filter((t) => types.includes(t.data_type));
        setOptions(allowed);
        onRemember(allowed);
      }).catch(() => undefined);
    }, 200);
    return () => {
      alive = false;
      window.clearTimeout(timer);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [query, types.join(",")]);
  const current = value ? names[value] : undefined;
  return (
    <div className="flex flex-col gap-1">
      <input aria-label="Buscar tag" placeholder={`Buscar tag (${types.join(", ")})`} className={inputClass}
        value={query} onChange={(e) => setQuery(e.target.value)} />
      <select id={id} className={inputClass} value={value ?? ""} onChange={(e) => onChange(e.target.value || undefined)}>
        <option value="">{allowEmpty ? "Sin tag" : "Elige un tag"}</option>
        {value && !options.some((t) => t.id === value) && (
          <option value={value}>{current ? `${current.code} · ${current.name}` : value}</option>
        )}
        {options.map((t) => <option key={t.id} value={t.id}>{t.code} · {t.name} ({t.data_type})</option>)}
      </select>
    </div>
  );
}
