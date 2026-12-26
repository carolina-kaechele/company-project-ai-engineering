// Precios y contratos de proveedores (services/api /supplier-contracts).
import { request } from "@/lib/account";

export type Verdict = "allowed" | "not_allowed" | "unclear" | "no_contract" | "no_clause";

export interface SupplierSummary {
  id: string;
  name: string;
  country: string;
  category: string;
  price: string | null;
  change: string | null;
  verdict: Verdict | null;
  contract_id: string | null;
  expires_on: string | null;
  cancel_before: string | null;
}

export interface Finding {
  agent: "prices" | "contracts";
  action: string;
  text: string;
  verdict: Verdict | null;
  figures: { label: string; text: string; sources: string[] }[];
  clauses: { contract_id: string; clause: number; page: number; quote: string }[];
}

export interface Brief {
  supplier_id: string;
  supplier_name: string;
  recommendation: string;
  findings: Finding[];
}

export interface Answer {
  text: string;
  findings: Finding[];
  brief: Brief | null;
  // Se quitó de la pregunta algo sobre candidatos o clientes
  excluded: boolean;
}

export interface SupplierMessage {
  id: number;
  body: string;
  status: "pending" | "approved" | "rejected";
  approvers: string[];
  approved_by: string[];
  comment: string | null;
  excluded: boolean;
  can_decide: boolean;
}

export interface SupplierDetail extends SupplierSummary {
  history: { label: string; text: string; sources: string[] }[];
  terms: {
    kind: string;
    name: string;
    status: "ok" | "doubtful" | "missing";
    clause: number | null;
    page: number | null;
    quote: string | null;
    reason: string | null;
  }[];
  review: Finding[];
  messages: SupplierMessage[];
}

export interface Overview {
  suppliers: SupplierSummary[];
  alerts: { supplier_id: string; supplier_name: string; kind: string; message: string; created_at: string }[];
  doubtful_rows: string[];
}

export const VERDICT_LABELS: Record<Verdict, string> = {
  allowed: "El contrato la permite",
  not_allowed: "El contrato no la permite",
  unclear: "Hay que revisar el contrato",
  no_contract: "Sin contrato",
  no_clause: "El contrato no lo trata",
};

export const EXCLUDED = "He quitado lo que hablaba de candidatos o de clientes: no puede salir de Nexova.";

const BASE = "/supplier-contracts";
const post = <T>(path: string, body: unknown) =>
  request<T>(`${BASE}${path}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });

export const getOverview = () => request<Overview>(BASE);
export const getSupplier = (id: string) => request<SupplierDetail>(`${BASE}/${encodeURIComponent(id)}`);
export const getBrief = (id: string) => request<Brief>(`${BASE}/${encodeURIComponent(id)}/brief`);
export const askSuppliers = (question: string) => post<Answer>("/questions", { question });
export const draftMessage = (id: string, extra?: string) => post<SupplierMessage>(`/${encodeURIComponent(id)}/messages`, { extra });
export const decideMessage = (id: number, action: "approve" | "reject", comment?: string) =>
  post<SupplierMessage>(`/messages/${id}/decision`, { action, comment });

export const formatDay = (day: string) =>
  new Date(`${day}T00:00:00`).toLocaleDateString("es-ES", { day: "numeric", month: "long", year: "numeric" });
