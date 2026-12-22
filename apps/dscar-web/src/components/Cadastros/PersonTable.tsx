"use client";

/**
 * PersonTable
 * Tabela de listagem de pessoas. Segue o padrão de arquitetura limpa:
 *  - Tipos: @paddock/types
 *  - Labels/utils: @paddock/utils
 *  - Componentes: @/components/ui (barrel)
 *  - Sem hooks internos — dados chegam via props
 */

import Link from "next/link";
import type { Person } from "@paddock/types";
import { CONTACT_TYPE_LABEL, PERSON_ROLE_LABEL } from "@paddock/utils";
import { Pencil } from "lucide-react";
import {
  Button,
  Avatar,
  RoleBadge,
  Table, TableBody, TableCell, TableHead, TableHeader, TableRow,
  Skeleton,
  EmptyState,
} from "@/components/ui";

// ─── Props ────────────────────────────────────────────────────────────────────

interface PersonTableProps {
  persons: Person[];
  onEdit: (person: Person) => void;
  isLoading?: boolean;
}

// ─── Skeleton de carregamento ─────────────────────────────────────────────────

function PersonTableSkeleton() {
  return (
    <div className="space-y-2">
      {Array.from({ length: 5 }).map((_, i) => (
        <Skeleton key={i} className="h-12 w-full rounded-md" />
      ))}
    </div>
  );
}

// ─── Célula de status ativo/inativo ──────────────────────────────────────────

function ActivePill({ active }: { active: boolean }) {
  return (
    <span
      className={
        active
          ? "inline-flex items-center rounded-full px-2 py-0.5 text-xs font-medium bg-success-500/10 text-success-400"
          : "inline-flex items-center rounded-full px-2 py-0.5 text-xs font-medium bg-muted/30 text-muted-foreground"
      }
    >
      {active ? "Ativo" : "Inativo"}
    </span>
  );
}

// ─── Card mobile ──────────────────────────────────────────────────────────────

// PERSON_ROLE_BADGE é de badge claro (fundo + texto 700); no card o texto vai direto na superfície.
const ROLE_TEXT: Record<Person["roles"][number]["role"], string> = {
  CLIENT: "text-blue-400",
  INSURER: "text-purple-400",
  BROKER: "text-amber-400",
  EMPLOYEE: "text-green-400",
  SUPPLIER: "text-orange-400",
  EXPERT: "text-cyan-400",
};

function PersonCard({ person: p, onEdit }: { person: Person; onEdit: (person: Person) => void }) {
  return (
    <div className="relative flex items-center overflow-hidden rounded-[11px] bg-muted/50">
      <span className={`absolute inset-y-0 left-0 w-[3px] ${p.is_active ? "bg-success-500" : "bg-muted-foreground/40"}`} />
      <Link href={`/cadastros/${p.id}`} className="block min-h-11 min-w-0 flex-1 space-y-0.5 py-2.5 pl-4 pr-1">
        <p className="truncate text-sm font-medium text-foreground">{p.full_name}</p>
        {p.fantasy_name && <p className="truncate text-xs text-muted-foreground">{p.fantasy_name}</p>}
        <div className="grid grid-cols-[minmax(0,1fr)_auto] gap-2 text-xs font-medium">
          <span className="truncate">
            {p.roles.map((r, i) => (
              <span key={r.id} className={ROLE_TEXT[r.role]}>
                {i > 0 && <span className="text-muted-foreground"> · </span>}
                {PERSON_ROLE_LABEL[r.role]}
              </span>
            ))}
          </span>
          <span className={p.is_active ? "text-success-400" : "text-muted-foreground"}>
            {p.is_active ? "Ativo" : "Inativo"}
          </span>
        </div>
        {p.primary_contact && (
          <p className="truncate text-xs text-muted-foreground">
            {CONTACT_TYPE_LABEL[p.primary_contact.type]} {p.primary_contact.value}
          </p>
        )}
      </Link>
      <Button
        variant="ghost"
        size="icon-sm"
        className="mr-1 h-11 w-11 shrink-0"
        onClick={() => onEdit(p)}
        aria-label={`Editar ${p.full_name}`}
      >
        <Pencil className="h-3.5 w-3.5" />
      </Button>
    </div>
  );
}

// ─── Componente principal ─────────────────────────────────────────────────────

export function PersonTable({ persons, onEdit, isLoading = false }: PersonTableProps) {
  if (isLoading) return <PersonTableSkeleton />;

  return (
    <>
    <div className="space-y-2 md:hidden">
      {persons.length === 0 ? (
        <EmptyState title="Nenhuma pessoa encontrada." />
      ) : (
        persons.map((p) => <PersonCard key={p.id} person={p} onEdit={onEdit} />)
      )}
    </div>

    <div className="hidden md:block rounded-md border border-border bg-card shadow-card overflow-hidden">
      <Table>
        <TableHeader>
          <TableRow className="bg-muted/30">
            <TableHead>Nome</TableHead>
            <TableHead>Categorias</TableHead>
            <TableHead>Contato</TableHead>
            <TableHead>Situação</TableHead>
            <TableHead className="w-16" />
          </TableRow>
        </TableHeader>

        <TableBody>
          {persons.length === 0 ? (
            <TableRow>
              <TableCell colSpan={5}>
                <EmptyState title="Nenhuma pessoa encontrada." />
              </TableCell>
            </TableRow>
          ) : (
            persons.map((p) => (
              <TableRow key={p.id} className="hover:bg-muted/30 cursor-pointer" onClick={() => window.location.href = `/cadastros/${p.id}`}>
                {/* Avatar + nome */}
                <TableCell>
                  <Link href={`/cadastros/${p.id}`} className="flex items-center gap-3">
                    <Avatar name={p.full_name} size="sm" />
                    <div>
                      <p className="font-medium text-foreground/90 leading-tight">{p.full_name}</p>
                      {p.fantasy_name && (
                        <p className="text-xs text-muted-foreground leading-tight">{p.fantasy_name}</p>
                      )}
                    </div>
                  </Link>
                </TableCell>

                {/* Roles */}
                <TableCell>
                  <div className="flex flex-wrap gap-1">
                    {p.roles.map((r) => (
                      <RoleBadge key={r.id} role={r.role} size="sm" />
                    ))}
                  </div>
                </TableCell>

                {/* Contato principal */}
                <TableCell className="text-sm text-foreground/60">
                  {p.primary_contact ? (
                    <span>
                      <span className="text-muted-foreground text-xs mr-1">
                        {CONTACT_TYPE_LABEL[p.primary_contact.type]}
                      </span>
                      {p.primary_contact.value}
                    </span>
                  ) : (
                    <span className="text-muted-foreground/50">—</span>
                  )}
                </TableCell>

                {/* Situação */}
                <TableCell>
                  <ActivePill active={p.is_active} />
                </TableCell>

                {/* Ações */}
                <TableCell>
                  <Button
                    variant="ghost"
                    size="icon-sm"
                    onClick={(e) => { e.stopPropagation(); onEdit(p); }}
                    title="Editar"
                  >
                    <Pencil className="h-3.5 w-3.5" />
                  </Button>
                </TableCell>
              </TableRow>
            ))
          )}
        </TableBody>
      </Table>
    </div>
    </>
  );
}
