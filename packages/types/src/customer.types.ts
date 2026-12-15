/**
 * @paddock/types — Customer
 * Tipo leve para seletores e listas de clientes no frontend.
 */
export interface Customer {
  id: string;
  name: string;
  cpf_cnpj?: string;
  person_id?: string;
  /** CPF mascarado como a lista /customers/ devolve (null sem CPF). */
  cpf_masked?: string | null;
  phone?: string;
}
