/**
 * usePersons — Query de listagem/detalhe de pessoas
 * Tipos: @paddock/types · Sem labels ou constantes — use @paddock/utils
 */

import { useQuery } from "@tanstack/react-query";
import type {
  PaginatedResponse,
  Person,
  // ponytail: PersonRole fica manual — o schema gerado "PersonRole" é o
  // serializer nested {id, role}, não o union de roles usado como query param.
  PersonRole,
} from "@paddock/types"
import { apiFetch } from "@/lib/api";

export interface UsePersonsParams {
  role?: PersonRole;
  kind?: "PF" | "PJ";
  search?: string;
  is_active?: boolean;
  page?: number;
  officeId?: string;
}

export function usePersons(params?: UsePersonsParams) {
  const q = new URLSearchParams();
  if (params?.role)                      q.set("role", params.role);
  if (params?.kind)                      q.set("kind", params.kind);
  if (params?.search)                    q.set("search", params.search);
  if (params?.is_active !== undefined)   q.set("is_active", String(params.is_active));
  if (params?.page)                      q.set("page", String(params.page));
  if (params?.officeId)                  q.set("office_id", params.officeId);

  return useQuery<PaginatedResponse<Person>>({
    queryKey: ["persons", params],
    queryFn: () => apiFetch<PaginatedResponse<Person>>(`/api/proxy/persons/?${q.toString()}`),
  });
}

export function usePerson(id: number | string | null) {
  return useQuery<Person>({
    // "detail" separa da lista: ["persons", undefined] e ["persons", null] são a mesma chave.
    queryKey: ["persons", "detail", id],
    queryFn: () => apiFetch<Person>(`/api/proxy/persons/${id}/`),
    enabled: id != null,
  });
}
