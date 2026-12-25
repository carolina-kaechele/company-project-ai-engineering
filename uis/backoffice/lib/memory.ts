// Lo que recuerda el agente de soporte: GET/DELETE /agent/memory de services/api.
import { ApiError, request } from "@/lib/account";
import { apiFetch, statusErrorMessage } from "@/lib/api";

export const KIND_LABELS: Record<string, string> = {
  escalation_procedure: "Escalado y SLA",
  client_preference: "Preferencia de un cliente",
  incident_pattern: "Patrón de incidencias",
};
export const OUTCOME_LABELS: Record<string, string> = {
  pending: "Sin contestar",
  approved: "Aprobada",
  edited: "Aprobada con cambios",
  rejected: "Rechazada",
  discarded: "Descartada: sin respuesta clara",
  blocked: "Bloqueada: no se puede guardar",
};

export interface Memory {
  id: number;
  kind: string;
  fact: string;
  approved_by: string;
  created_at: string;
  uses: number;
}
export interface Proposal {
  id: number;
  user_name: string;
  fact: string;
  saved_fact: string | null;
  outcome: string;
  created_at: string;
}

export const listMemories = () => request<Memory[]>("/agent/memory");
export const listProposals = () => request<Proposal[]>("/agent/memory/proposals");

// 204 sin cuerpo: request() espera JSON
export async function forgetMemory(id: number): Promise<void> {
  const res = await apiFetch(`/agent/memory/${id}`, { method: "DELETE" });
  if (!res.ok) throw new ApiError(statusErrorMessage(res.status), res.status);
}
