/**
 * PageHeader — Header de página com título, subtítulo e ações
 * Componente padrão para o topo de todas as páginas do ERP.
 */

import type { ReactNode } from "react";
import Link from "next/link";
import type { Route } from "next";
import { ArrowLeft } from "lucide-react";
import { Button } from "@/components/ui/button";

interface PageHeaderProps {
  title: string;
  description?: ReactNode;
  backHref?: string;
  /** Elementos de ação — ex: <Button>Nova OS</Button> */
  actions?: ReactNode;
}

export function PageHeader({ title, description, backHref, actions }: PageHeaderProps) {
  return (
    <div className="flex flex-wrap items-end justify-between gap-x-4 gap-y-3">
      <div className="flex items-center gap-2 min-w-0">
        {backHref && (
          <Button variant="ghost" size="icon" asChild>
            <Link href={backHref as Route}>
              <ArrowLeft className="h-4 w-4" />
              <span className="sr-only">Voltar</span>
            </Link>
          </Button>
        )}
        <div className="min-w-0">
          {/* Torre de tempos: título em condensada caixa alta, sem sobretítulo em cima. */}
          <h1 className="page-title">
            {title}
          </h1>
          {description && (
            <p className="mt-1.5 text-sm text-muted-foreground">{description}</p>
          )}
        </div>
      </div>

      {actions && (
        <div className="flex min-w-0 flex-wrap items-center gap-2">{actions}</div>
      )}
    </div>
  );
}
