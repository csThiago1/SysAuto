"use client";

import { Label } from "@/components/ui/label";
import { NativeSelect } from "@/components/ui/native-select";
import { useEmpresas } from "@/hooks/usePricingProfile";

interface EmpresaSelectProps {
  value: string;
  onChange: (empresaId: string) => void;
  /** Texto da opção vazia ("Todos os CNPJs", "CNPJ padrão", "Escolha o CNPJ"). */
  emptyLabel: string;
  /** Com label, vira campo de formulário; sem, é filtro de barra. */
  label?: string;
}

/** Escolha do CNPJ do grupo; some quando há um CNPJ só (ou nenhum). */
export function EmpresaSelect({ value, onChange, emptyLabel, label }: EmpresaSelectProps) {
  const { data: empresas = [] } = useEmpresas();
  if (empresas.length < 2) return null;

  const select = (
    <NativeSelect
      value={value}
      onChange={(e) => onChange(e.target.value)}
      className={label ? undefined : "w-auto"}
      wrapperClassName={label ? undefined : "w-auto"}
      aria-label={label ?? "CNPJ"}
    >
      <option value="">{emptyLabel}</option>
      {empresas.map((e) => (
        <option key={e.id} value={e.id}>
          {e.nome_fantasia}
        </option>
      ))}
    </NativeSelect>
  );
  if (!label) return select;
  return (
    <div className="space-y-1.5">
      <Label className="text-xs font-medium text-foreground/70">{label}</Label>
      {select}
    </div>
  );
}
