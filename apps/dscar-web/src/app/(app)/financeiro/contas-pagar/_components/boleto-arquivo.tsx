"use client";

/**
 * Boleto por arquivo: PDF do e-mail (lê o texto) ou foto do papel (lê o código de barras), sem
 * IA. O servidor confere o dígito e aponta
 * a conta em aberto (a que veio da nota) a que o boleto pertence. Nada é gravado até o usuário
 * vincular ou salvar.
 */

import React from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import type { Route } from "next";
import { z } from "zod";
import { FileUp } from "lucide-react";
import { formatCNPJ, formatCurrency, formatDate } from "@paddock/utils";
import { Button } from "@/components/ui/button";
import { useUpdatePayable } from "@/hooks/useFinanceiro";

const contaSchema = z.object({
  id: z.string(),
  supplier_name: z.string(),
  document_number: z.string(),
  due_date: z.string(),
  amount: z.string(),
  beneficiario_confere: z.boolean().nullable().optional(),
});

const leituraSchema = z.object({
  codigo: z.string(),
  valido: z.boolean(),
  beneficiario_nome: z.string(),
  beneficiario_cnpj: z.string(),
  ja_lancado: contaSchema.nullable(),
  candidatas: z.array(contaSchema),
  /** a candidata tem o valor e o vencimento do boleto: é a parcela dele */
  exata: z.boolean().optional(),
  documento: z.string().optional(),
  parcela: z.number().nullable().optional(),
  parcelas: z.number().nullable().optional(),
});

export type BoletoLeitura = z.infer<typeof leituraSchema>;
type Conta = z.infer<typeof contaSchema>;

/** Foto de celular passa do limite de envio: reduz para 2000 px no maior lado, em JPEG. */
async function preparar(file: File): Promise<Blob> {
  if (!file.type.startsWith("image/")) return file;
  const img = await createImageBitmap(file);
  const k = Math.min(1, 2000 / Math.max(img.width, img.height));
  const canvas = document.createElement("canvas");
  canvas.width = Math.round(img.width * k);
  canvas.height = Math.round(img.height * k);
  canvas.getContext("2d")?.drawImage(img, 0, 0, canvas.width, canvas.height);
  return new Promise((resolve) => canvas.toBlob((b) => resolve(b ?? file), "image/jpeg", 0.85));
}

async function enviar(file: File): Promise<BoletoLeitura> {
  const body = new FormData();
  body.append("file", await preparar(file), file.type === "application/pdf" ? "boleto.pdf" : "boleto.jpg");
  const res = await fetch("/api/proxy/accounts-payable/documents/read-boleto/", { method: "POST", body });
  const json: unknown = await res.json().catch(() => null);
  if (!res.ok) {
    const detail = z.object({ detail: z.string() }).safeParse(json);
    throw new Error(detail.success ? detail.data.detail : "Não consegui ler o arquivo. Digite ou cole o código.");
  }
  return leituraSchema.parse(json);
}

function LinhaConta({ conta, children }: { conta: Conta; children: React.ReactNode }): React.ReactElement {
  return (
    <div className="grid grid-cols-[minmax(0,1fr)_auto] items-center gap-2 py-1">
      <span className="min-w-0">
        <span className="block truncate">{conta.supplier_name}</span>
        {conta.document_number && (
          <span className="block truncate text-muted-foreground">{conta.document_number}</span>
        )}
        <span className="block font-mono tabular-nums text-muted-foreground">
          vence {formatDate(conta.due_date)} · {formatCurrency(conta.amount)}
        </span>
      </span>
      {children}
    </div>
  );
}

export function BoletoArquivo({
  docId,
  onLido,
}: {
  /** tela de edição: a conta aberta, para não oferecer vínculo com ela mesma */
  docId?: string;
  onLido: (leitura: BoletoLeitura) => void;
}): React.ReactElement {
  const router = useRouter();
  const update = useUpdatePayable();
  const inputRef = React.useRef<HTMLInputElement>(null);
  const [lendo, setLendo] = React.useState(false);
  const [erro, setErro] = React.useState("");
  const [leitura, setLeitura] = React.useState<BoletoLeitura | null>(null);

  const ler = async (file: File | undefined): Promise<void> => {
    if (!file) return;
    setLendo(true);
    setErro("");
    setLeitura(null);
    try {
      const r = await enviar(file);
      setLeitura(r);
      onLido(r);
    } catch (e) {
      setErro(e instanceof Error && e.message ? e.message : "Não consegui ler o arquivo.");
    } finally {
      setLendo(false);
      if (inputRef.current) inputRef.current.value = "";
    }
  };

  const vincular = (conta: Conta): void => {
    if (!leitura) return;
    update.mutate(
      { id: conta.id, barcode: leitura.codigo },
      { onSuccess: () => router.push(`/financeiro/contas-pagar/${conta.id}` as Route) }
    );
  };

  const estaConta = leitura?.candidatas.find((c) => c.id === docId);
  const outras = leitura?.candidatas.filter((c) => c.id !== docId) ?? [];
  const jaLancado = leitura?.ja_lancado && leitura.ja_lancado.id !== docId ? leitura.ja_lancado : null;

  return (
    <div className="space-y-2 text-xs">
      <input
        ref={inputRef}
        type="file"
        // sem HEIC na lista o iPhone entrega a foto já em JPEG
        accept="application/pdf,image/jpeg,image/png,image/webp"
        className="hidden"
        onChange={(e) => void ler(e.target.files?.[0])}
      />
      <Button type="button" variant="outline" size="sm" disabled={lendo} onClick={() => inputRef.current?.click()}>
        <FileUp className="h-4 w-4" />
        {lendo ? "Lendo o boleto..." : "Ler de PDF ou foto"}
      </Button>
      {erro && <p className="text-error-400">{erro}</p>}
      {leitura && (
        <div className="space-y-2 rounded-md bg-background/40 px-3 py-2">
          {!leitura.valido && (
            <p className="text-warning-400">
              Não consegui ler o código neste arquivo. Tente uma foto mais nítida do código de barras, ou digite.
            </p>
          )}
          {leitura.beneficiario_cnpj && (
            <p className="text-foreground/70">
              Beneficiário no boleto: {formatCNPJ(leitura.beneficiario_cnpj)} ·{" "}
              <span className="text-foreground">{leitura.beneficiario_nome || "sem cadastro"}</span>
            </p>
          )}
          {leitura.parcela && (
            <p className="text-foreground/70">
              {leitura.parcelas === 1
                ? "Parcela única no boleto."
                : `Parcela ${leitura.parcela}${leitura.parcelas ? ` de ${leitura.parcelas}` : ""} no boleto.`}
              {!leitura.parcelas && " Ele não diz quantas são: confira se há outras parcelas a lançar."}
            </p>
          )}
          {estaConta?.beneficiario_confere === false && (
            <p className="text-warning-400">
              O beneficiário do boleto não é o fornecedor desta conta. Confirme com o fornecedor antes de pagar.
            </p>
          )}
          {jaLancado && (
            <div>
              <p className="text-warning-400">Este boleto já está lançado:</p>
              <LinhaConta conta={jaLancado}>
                <Button asChild variant="ghost" size="sm">
                  <Link href={`/financeiro/contas-pagar/${jaLancado.id}` as Route}>Abrir</Link>
                </Button>
              </LinhaConta>
            </div>
          )}
          {leitura.valido && !jaLancado && outras.length > 0 && (
            <div>
              <p className="text-foreground/70">
                {leitura.exata
                  ? "Conta em aberto com o valor e o vencimento deste boleto:"
                  : docId
                    ? "Outras contas em aberto que podem ser deste boleto:"
                    : "Já existe conta em aberto para este boleto?"}
              </p>
              {outras.map((c) => (
                <div key={c.id}>
                  <LinhaConta conta={c}>
                    <Button type="button" variant="outline" size="sm" disabled={update.isPending} onClick={() => vincular(c)}>
                      Vincular
                    </Button>
                  </LinhaConta>
                  {c.beneficiario_confere === false && (
                    <p className="text-warning-400">
                      Beneficiário diferente do fornecedor desta conta: confirme antes de vincular.
                    </p>
                  )}
                </div>
              ))}
            </div>
          )}
        </div>
      )}
    </div>
  );
}
