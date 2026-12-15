"use client";

import React from "react";
import { Label } from "@/components/ui/label";
import { Input } from "@/components/ui/input";
import { DateField } from "@/components/ui/date-field";
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
  DialogFooter,
} from "@/components/ui/dialog";
import type { ReceivableDocument, UpdateReceivablePayload } from "@/hooks/useFinanceiro";

interface EditReceivableDialogProps {
  doc: ReceivableDocument;
  open: boolean;
  onOpenChange: (open: boolean) => void;
  onSubmit: (data: UpdateReceivablePayload) => void;
  isPending: boolean;
  isError: boolean;
  errorMessage?: string;
}

/**
 * Edição do título: vencimento, nº do documento e observação. Descrição só sem OS
 * (é a chave do faturamento); valor só em título manual sem recebimento.
 */
export function EditReceivableDialog({
  doc,
  open,
  onOpenChange,
  onSubmit,
  isPending,
  isError,
  errorMessage,
}: EditReceivableDialogProps): React.ReactElement {
  const fromOS = Boolean(doc.service_order_id);
  const amountEditable = doc.origin === "MAN" && !fromOS && Number(doc.amount_received) === 0;

  const [dueDate, setDueDate] = React.useState(doc.due_date);
  const [description, setDescription] = React.useState(doc.description);
  const [documentNumber, setDocumentNumber] = React.useState(doc.document_number ?? "");
  const [notes, setNotes] = React.useState(doc.notes ?? "");
  const [amount, setAmount] = React.useState(doc.amount);

  React.useEffect(() => {
    if (!open) return;
    setDueDate(doc.due_date);
    setDescription(doc.description);
    setDocumentNumber(doc.document_number ?? "");
    setNotes(doc.notes ?? "");
    setAmount(doc.amount);
  }, [open, doc]);

  const handleSubmit = (e: React.FormEvent): void => {
    e.preventDefault();
    const data: UpdateReceivablePayload = {
      due_date: dueDate,
      document_number: documentNumber,
      notes,
    };
    if (!fromOS) data.description = description;
    if (amountEditable) data.amount = Number(amount).toFixed(2);
    onSubmit(data);
  };

  const invalid = !dueDate || !description.trim() || (amountEditable && !(Number(amount) > 0));

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="flex max-h-[90dvh] max-w-md flex-col">
        <DialogHeader>
          <DialogTitle>Editar Título</DialogTitle>
          <p className="pt-1 text-sm text-muted-foreground">{doc.customer_name}</p>
        </DialogHeader>
        <form onSubmit={handleSubmit} className="mt-4 min-h-0 flex-1 space-y-4 overflow-y-auto">
          <div className="flex flex-col gap-1.5">
            <Label className="text-xs font-medium text-foreground/70">Vencimento *</Label>
            <DateField value={dueDate} onChange={setDueDate} />
          </div>
          <div className="flex flex-col gap-1.5">
            <Label className="text-xs font-medium text-foreground/70">Descrição *</Label>
            <Input
              value={description}
              onChange={(e) => setDescription(e.target.value)}
              disabled={fromOS}
              maxLength={300}
            />
            {fromOS && (
              <p className="text-xs text-muted-foreground">
                Título de OS: a descrição vem do faturamento.
              </p>
            )}
          </div>
          <div className="flex flex-col gap-1.5">
            <Label className="text-xs font-medium text-foreground/70">Nº do documento</Label>
            <Input
              value={documentNumber}
              onChange={(e) => setDocumentNumber(e.target.value)}
              maxLength={100}
            />
          </div>
          {amountEditable && (
            <div className="flex flex-col gap-1.5">
              <Label className="text-xs font-medium text-foreground/70">Valor *</Label>
              <Input
                type="number"
                step="0.01"
                min="0.01"
                value={amount}
                onChange={(e) => setAmount(e.target.value)}
              />
            </div>
          )}
          <div className="flex flex-col gap-1.5">
            <Label className="text-xs font-medium text-foreground/70">Observação</Label>
            <textarea
              value={notes}
              onChange={(e) => setNotes(e.target.value)}
              rows={3}
              className="w-full resize-none rounded-md border border-border bg-muted/50 px-3 py-2 text-base focus:outline-none focus:ring-2 focus:ring-primary md:text-sm"
            />
          </div>

          {isError && (
            <p className="rounded bg-error-500/10 px-3 py-2 text-xs text-error-400">
              {errorMessage || "Erro ao salvar o título."}
            </p>
          )}

          <DialogFooter>
            <button
              type="button"
              onClick={() => onOpenChange(false)}
              className="px-3 py-2 text-sm text-muted-foreground hover:underline"
            >
              Voltar
            </button>
            <button
              type="submit"
              disabled={isPending || invalid}
              className="rounded-md bg-primary px-4 py-2 text-sm font-medium text-primary-foreground transition-colors hover:bg-primary/90 disabled:opacity-50"
            >
              {isPending ? "Salvando..." : "Salvar"}
            </button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  );
}
