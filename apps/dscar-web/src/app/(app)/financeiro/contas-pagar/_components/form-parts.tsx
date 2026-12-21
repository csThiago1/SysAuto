"use client";

import React from "react";
import { Label } from "@/components/ui/label";
import { Input } from "@/components/ui/input";
import { NativeSelect } from "@/components/ui/native-select";
import { useDebounce } from "@/hooks/useDebounce";
import { useAccountSuggestion } from "@/hooks/useAccounting";
import { usePayableCategories, useCreatePayableCategory, useSuppliers } from "@/hooks/useFinanceiro";
import { lerBoleto } from "@/lib/boleto";

export function FormField({
  label,
  error,
  hint,
  children,
}: {
  label: string;
  error?: string;
  hint?: React.ReactNode;
  children: React.ReactNode;
}): React.ReactElement {
  return (
    <div className="flex min-w-0 flex-col gap-1.5">
      <Label className="text-xs font-medium text-foreground/70">{label}</Label>
      {children}
      {error ? <p className="text-xs text-error-400">{error}</p> : hint}
    </div>
  );
}

/**
 * Sugestão de conta contábil a partir da descrição: nunca preenche sozinha, espera o clique.
 * LLM fora do ar é ausência de sugestão, não erro do formulário.
 */
export function AccountSuggestionHint({
  description,
  selectedId,
  onApply,
}: {
  description: string;
  selectedId: string;
  onApply: (accountId: string) => void;
}): React.ReactElement | null {
  const debounced = useDebounce(description, 600);
  const { data: suggestion } = useAccountSuggestion(debounced);
  if (!suggestion || suggestion.account_id === selectedId) return null;
  return (
    <div className="mt-1.5 flex flex-wrap items-center gap-2 text-xs">
      <span className="text-muted-foreground">Sugestão:</span>
      <span className="font-medium text-foreground">
        {suggestion.code} — {suggestion.name}
      </span>
      <button
        type="button"
        onClick={() => onApply(suggestion.account_id)}
        className="rounded-md border border-primary px-2 py-0.5 font-medium text-primary transition-colors hover:bg-primary/10"
      >
        Aplicar
      </button>
    </div>
  );
}

/** Fornecedor digitado, com os já cadastrados como sugestão; nome novo vira cadastro ao salvar. */
export function SupplierInput({
  value,
  onChange,
}: {
  value: string;
  onChange: (v: string) => void;
}): React.ReactElement {
  const { data } = useSuppliers();
  return (
    <>
      <Input
        value={value}
        onChange={(e) => onChange(e.target.value)}
        list="fornecedores-ap"
        placeholder="Nome do fornecedor"
        autoComplete="off"
      />
      <datalist id="fornecedores-ap">
        {(data?.results ?? []).map((s) => (
          <option key={s.id} value={s.name} />
        ))}
      </datalist>
    </>
  );
}

/** Categoria do cadastro, com "+ nova categoria" na própria lista. */
export function CategorySelect({
  value,
  onChange,
}: {
  value: string;
  onChange: (id: string) => void;
}): React.ReactElement {
  const { data } = usePayableCategories();
  const create = useCreatePayableCategory();
  const [adding, setAdding] = React.useState(false);
  const [name, setName] = React.useState("");

  const save = async (): Promise<void> => {
    if (!name.trim()) return;
    try {
      const cat = await create.mutateAsync({ name: name.trim() });
      onChange(cat.id);
      setAdding(false);
      setName("");
    } catch {
      // o hook já mostra o erro
    }
  };

  if (adding) {
    return (
      <div className="flex gap-2">
        <Input
          value={name}
          onChange={(e) => setName(e.target.value)}
          placeholder="Nome da categoria"
          autoFocus
          onKeyDown={(e) => {
            if (e.key === "Enter") {
              e.preventDefault();
              void save();
            }
          }}
        />
        <button
          type="button"
          onClick={() => void save()}
          disabled={create.isPending}
          className="rounded-md border border-primary px-3 text-xs font-medium text-primary hover:bg-primary/10 disabled:opacity-50"
        >
          Criar
        </button>
        <button
          type="button"
          onClick={() => setAdding(false)}
          className="px-2 text-xs text-muted-foreground hover:underline"
        >
          Voltar
        </button>
      </div>
    );
  }
  return (
    <NativeSelect
      value={value}
      onChange={(e) => (e.target.value === "__nova" ? setAdding(true) : onChange(e.target.value))}
    >
      <option value="">Sem categoria</option>
      {(data ?? []).filter((c) => c.is_active).map((c) => (
        <option key={c.id} value={c.id}>
          {c.name}
        </option>
      ))}
      <option value="__nova">+ nova categoria</option>
    </NativeSelect>
  );
}

/** Campo do boleto: colou ou digitou, devolve o código normalizado e o que deu para ler. */
export function BoletoInput({
  value,
  onChange,
  onRead,
}: {
  value: string;
  onChange: (v: string) => void;
  onRead: (valor: number | null, vencimento: string | null) => void;
}): React.ReactElement {
  const digits = value.replace(/\D/g, "");
  const lido = digits.length >= 44 ? lerBoleto(value) : null;
  return (
    <FormField
      label="Código do boleto"
      hint={
        digits.length >= 44 ? (
          lido ? (
            <p className="text-xs text-success-400">
              {lido.arrecadacao ? "Conta de consumo/tributo: código guardado." : "Código confere: valor e vencimento vêm do boleto."}
            </p>
          ) : (
            <p className="text-xs text-warning-400">Código não confere. Confira os números.</p>
          )
        ) : (
          <p className="text-xs text-muted-foreground">Cole ou digite a linha digitável.</p>
        )
      }
    >
      <Input
        value={value}
        inputMode="numeric"
        onChange={(e) => {
          const next = e.target.value;
          const b = lerBoleto(next);
          if (b) {
            onChange(b.codigo);
            onRead(b.valor, b.vencimento);
          } else onChange(next);
        }}
        placeholder="00000.00000 00000.000000 00000.000000 0 00000000000000"
        className="font-mono"
      />
    </FormField>
  );
}
