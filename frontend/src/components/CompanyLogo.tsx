import { useState } from "react";

type Props = { company: { name: string; logo_url?: string | null } | null; className?: string };

/** Logo de la empresa sobre fondo blanco (se lee igual en ambos temas). Sin logo no ocupa espacio. */
export function CompanyLogo({ company, className = "" }: Props) {
  const [failed, setFailed] = useState<string | null>(null);
  const url = company?.logo_url;
  if (!url || failed === url) return null;
  return (
    <span className={`inline-flex items-center justify-center rounded-xl bg-white p-1.5 ${className}`}>
      <img src={url} alt={`Logo de ${company.name}`} onError={() => setFailed(url)} className="max-h-full max-w-full object-contain" />
    </span>
  );
}
