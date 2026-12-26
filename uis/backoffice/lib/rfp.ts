// Tickets de RFP (services/api /rfp) y su notificación en tiempo real.
import { apiFetch, failedRequestStatus, statusErrorMessage } from "@/lib/api";
import { ApiError } from "@/lib/account";
import { connectSse, type ConnectionStatus } from "@/lib/sse";

export const RFP_EVENT = "rfp_ticket_created";

export type ClientHq = "Spain" | "Miami";
export type RfpDepartment = "seleccion" | "capacitacion" | "soporte";

// El evento avisa de una RFP nueva; el ticket completo se pide a la API
export interface RfpEvent {
  ticket_id: string;
}

export interface RfpTicket {
  ticket_id: string;
  status: string;
  status_reason: string | null;
  // El análisis falló: el ticket sigue igual y se puede reintentar
  failed: boolean;
  // Hay agentes trabajando: la pantalla vuelve a preguntar sola
  running: boolean;
  file_name: string | null;
  client_name: string | null;
  client_hq: ClientHq | null;
  services_requested: RfpDepartment[];
  created_at: string;
}

export interface RfpSection {
  department_id: RfpDepartment;
  contact: string;
  key_aspects: { aspect: string; evidence: string }[];
  requests: string[];
  open_questions: string[];
  section_status: "drafting" | "evaluating" | "passed" | "needs_human_review" | null;
  iterations: number | null;
  draft_content: {
    content: string;
    currency: "EUR" | "USD" | null;
    to_confirm: string[];
    // Días hábiles desde la firma del contrato
    time_to_close_business_days: number | null;
    training_start_business_day: number | null;
  } | null;
  evaluation_results: Evaluation | null;
  approval_status: "pending" | "deciding" | "approved" | "rejected" | null;
  approver: string | null;
  approved_at: string | null;
  // El motivo de quien decidió, o por qué se le vuelve a preguntar
  review_message: string | null;
}

// Lo que necesita un responsable para decidir sin releer la RFP
export interface RfpReview {
  ticket_id: string;
  client_name: string | null;
  client_hq: ClientHq | null;
  deadline: string | null;
  summary: string | null;
  ticket_failed: boolean;
  section: RfpSection;
}

export interface RfpDecision {
  action: "approve" | "request_changes" | "reject";
  comment?: string;
  edited_content?: string;
  time_to_close_business_days?: number;
  training_start_business_day?: number;
}

export interface RfpFinalDocument {
  ticket_id: string;
  currency: "EUR" | "USD" | null;
  sections: { department_id: RfpDepartment; department_name: string; approver: string; content: string }[];
  to_confirm: string[];
  markdown: string;
  generated_at: string;
}

export interface Evaluation {
  readability: { pass: boolean; score: number | null };
  relevance: { pass: boolean; missing_aspects: string[] };
  compliance: { pass: boolean; rule_ids: string[]; violations: { rule_id: string; message: string }[] };
}

export interface RfpDetail extends RfpTicket {
  scope: string | null;
  deadline: string | null;
  budget_range: string | null;
  readability: { words: number; estimated_tokens: number; level: string | null } | null;
  suspicious: boolean;
  summary: string | null;
  open_questions: string[];
  sections: RfpSection[];
  // Contradicciones entre secciones que siguen sin resolver
  conflicts: { trigger_id: string; arbiter: string; message: string }[];
}

export const HQ_LABELS: Record<ClientHq, string> = { Spain: "España", Miami: "Miami" };
export const DEPARTMENT_LABELS: Record<RfpDepartment, string> = {
  seleccion: "Selección",
  capacitacion: "Capacitación",
  soporte: "Soporte",
};
export const RFP_STATUS_LABELS: Record<string, string> = {
  analizando: "Analizando",
  descartado: "Descartada",
  analisis_completo: "Análisis completo",
  generando_borrador: "Redactando",
  en_evaluación: "En evaluación",
  needs_human_review: "Necesita revisión",
  esperando_aprobación: "Pendiente de aprobación",
  terminado: "Terminada",
};

// Quién aprueba cada sección, con el código de departamento de los permisos
export const REVIEW_DEPARTMENTS: Record<RfpDepartment, string> = {
  seleccion: "talent_selection",
  capacitacion: "corporate_training",
  soporte: "customer_support",
};

export const formatDeadline = (deadline: string) =>
  new Date(`${deadline}T00:00:00`).toLocaleDateString("es-ES", { dateStyle: "long" });

export const statusText = (ticket: RfpTicket) =>
  ticket.failed ? "Ha fallado" : (RFP_STATUS_LABELS[ticket.status] ?? ticket.status);
export const clientText = (ticket: RfpTicket) => ticket.client_name ?? ticket.file_name ?? "Sin identificar";
// Lo que hay que corregir a mano, en una lista
export function problems(evaluation: Evaluation): string[] {
  return [
    ...evaluation.compliance.violations.map((v) => v.message),
    ...evaluation.relevance.missing_aspects.map((aspect) => `Falta tratar: ${aspect}`),
    ...(evaluation.readability.pass ? [] : ["Cuesta leerlo: frases largas o palabras difíciles"]),
  ];
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  let res: Response;
  try {
    res = await apiFetch(path, init);
  } catch (e) {
    const status = failedRequestStatus(e);
    throw new ApiError(statusErrorMessage(status), status);
  }
  if (!res.ok) throw new ApiError(statusErrorMessage(res.status), res.status);
  return (await res.json()) as T;
}

export const listRfpTickets = () => request<RfpTicket[]>("/rfp/tickets");

export const getRfpTicket = (id: string) => request<RfpDetail>(`/rfp/tickets/${encodeURIComponent(id)}`);

export const retryRfpTicket = (id: string) =>
  request<unknown>(`/rfp/tickets/${encodeURIComponent(id)}/retry`, { method: "POST" });

export const getRfpDocument = (id: string) =>
  request<RfpFinalDocument>(`/rfp/tickets/${encodeURIComponent(id)}/document`);

const post = (path: string, body: unknown) =>
  request<unknown>(path, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });

export const reopenRfpSection = (id: string, department: RfpDepartment, comment: string) =>
  post(`/rfp/tickets/${encodeURIComponent(id)}/sections/${department}/reopen`, { comment });

export const listRfpReviews = () => request<RfpReview[]>("/rfp-approvals");

export const decideRfpSection = (id: string, department: RfpDepartment, decision: RfpDecision) =>
  post(`/rfp-approvals/${encodeURIComponent(id)}/${department}`, decision);

export const MAX_PDF_MB = 10;

export function uploadRfp(file: File): Promise<RfpTicket> {
  const body = new FormData();
  body.append("file", file);
  return request<RfpTicket>("/rfp/uploads", { method: "POST", body });
}

export function subscribeToRfpTickets(
  onTicket: (event: RfpEvent) => void,
  onStatus: (status: ConnectionStatus) => void,
): () => void {
  return connectSse("/rfp/events", {
    onStatus,
    onMessage: ({ event, data }) => {
      if (event === RFP_EVENT) onTicket(JSON.parse(data) as RfpEvent);
    },
  });
}
