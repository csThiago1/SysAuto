"use client";

import React from "react";
import { Label } from "@/components/ui/label";
import { Input } from "@/components/ui/input";
import { NativeSelect } from "@/components/ui/native-select";
import { useDebounce } from "@/hooks/useDebounce";
import { useAccountSuggestion } from "@/hooks/useAccounting";
import {
  usePayableCategories,
  useCreatePayableCategory,
  useSuppliers,
} from "@/hooks/useFinanceiro";
import { lerBoleto } from "@/lib/boleto";
import { Button } from "@/components/ui/button";
import { BoletoArquivo } from "./boleto-arquivo";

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
      <Button
        variant="outline"
        size="sm"
        type="button"
        onClick={() => onApply(suggestion.account_id)}
      >
        Aplicar
      </Button>
    </div>
  );
}

const semAcento = (t: string): string =>
  t.normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase();

/**
 * Fornecedor digitado, com os já cadastrados como sugestão; nome novo vira cadastro ao salvar.
 * A lista é desenhada aqui: o datalist nativo, no celular, só deixava escolher, não digitar.
 */
export function SupplierInput({
  value,
  onChange,
}: {
  value: string;
  onChange: (v: string) => void;
}): React.ReactElement {
  const { data } = useSuppliers();
  const [aberto, setAberto] = React.useState(false);
  const termo = semAcento(value.trim());
  const sugestoes =
    aberto && termo
      ? (data?.results ?? [])
          .filter((s) => s.name !== value && semAcento(s.name).includes(termo))
          .slice(0, 8)
      : [];
  return (
    <div className="relative">
      <Input
        value={value}
        onChange={(e) => {
          onChange(e.target.value);
          setAberto(true);
        }}
        onFocus={() => setAberto(true)}
        onBlur={() => setAberto(false)}
        placeholder="Nome do fornecedor"
        autoComplete="off"
        role="combobox"
        aria-expanded={sugestoes.length > 0}
        aria-controls="fornecedores-ap"
        aria-autocomplete="list"
      />
      {sugestoes.length > 0 && (
        <div
          id="fornecedores-ap"
          role="listbox"
          className="absolute z-10 mt-1 max-h-56 w-full overflow-y-auto rounded-md border border-border bg-popover shadow-lg"
        >
          {sugestoes.map((s) => (
            <button
              key={s.id}
              type="button"
              role="option"
              aria-selected={false}
              className="block w-full truncate px-3 py-2 text-left text-sm hover:bg-muted/50"
              // segura o foco no campo: sem isso o blur fecha a lista antes do clique
              onPointerDown={(e) => e.preventDefault()}
              onClick={() => {
                onChange(s.name);
                setAberto(false);
              }}
            >
              {s.name}
            </button>
          ))}
        </div>
      )}
    </div>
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
        <Button
          variant="outline"
          type="button"
          onClick={() => void save()}
          disabled={create.isPending}
        >
          Criar
        </Button>
        <Button variant="ghost" type="button" onClick={() => setAdding(false)}>
          Voltar
        </Button>
      </div>
    );
  }
  return (
    <NativeSelect
      value={value}
      onChange={(e) =>
        e.target.value === "__nova" ? setAdding(true) : onChange(e.target.value)
      }
    >
      <option value="">Sem categoria</option>
      {(data ?? [])
        .filter((c) => c.is_active)
        .map((c) => (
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
  docId,
  onBeneficiario,
  onDocumento,
}: {
  value: string;
  onChange: (v: string) => void;
  onRead: (valor: number | null, vencimento: string | null) => void;
  /** tela de edição: id da conta aberta */
  docId?: string;
  /** nome de quem recebe, lido do arquivo do boleto */
  onBeneficiario?: (nome: string) => void;
  /** número do documento e parcela impressos no boleto */
  onDocumento?: (documento: string, parcela: number | null, parcelas: number | null) => void;
}): React.ReactElement {
  const aplicar = (texto: string): void => {
    const b = lerBoleto(texto);
    if (b) {
      onChange(b.codigo);
      onRead(b.valor, b.vencimento);
    } else onChange(texto);
  };
  const digits = value.replace(/\D/g, "");
  const lido = digits.length >= 44 ? lerBoleto(value) : null;
  return (
    <div className="space-y-2">
      <FormField
        label="Código do boleto"
        hint={
          digits.length >= 44 ? (
            lido ? (
              <p className="text-xs text-success-400">
                {lido.arrecadacao
                  ? "Conta de consumo/tributo: código guardado."
                  : "Código confere: valor e vencimento vêm do boleto."}
              </p>
            ) : (
              <p className="text-xs text-warning-400">
                Código não confere. Confira os números.
              </p>
            )
          ) : (
            <p className="text-xs text-muted-foreground">
              Cole ou digite a linha digitável.
            </p>
          )
        }
      >
        <Input
          value={value}
          inputMode="numeric"
          onChange={(e) => aplicar(e.target.value)}
          placeholder="00000.00000 00000.000000 00000.000000 0 00000000000000"
          className="font-mono"
        />
      </FormField>
      <BoletoArquivo
        docId={docId}
        onLido={(r) => {
          if (r.codigo) aplicar(r.codigo);
          if (r.beneficiario_nome) onBeneficiario?.(r.beneficiario_nome);
          onDocumento?.(r.documento ?? "", r.parcela ?? null, r.parcelas ?? null);
        }}
      />
    </div>
  );
}
