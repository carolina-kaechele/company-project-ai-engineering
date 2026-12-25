// Tickets de RFP (services/api /rfp) y su notificación en tiempo real.
import { apiFetch, failedRequestStatus, statusErrorMessage } from "@/lib/api";
import { ApiError } from "@/lib/account";
import { connectSse, type ConnectionStatus } from "@/lib/sse";

export const RFP_EVENT = "rfp_ticket_created";

export type ClientHq = "Spain" | "Miami";
export type RfpDepartment = "seleccion" | "capacitacion" | "soporte";

// Los campos del evento son los del BRIEFING
export interface RfpTicket {
  ticket_id: string;
  rfp_id: string;
  client_name: string;
  client_hq: ClientHq;
  services_requested: RfpDepartment[];
  status: string;
  created_at: string;
}

export interface RfpTicketCreate {
  client_name: string;
  client_hq: ClientHq;
  services_requested: RfpDepartment[];
}

export const HQ_LABELS: Record<ClientHq, string> = { Spain: "España", Miami: "Miami" };
export const DEPARTMENT_LABELS: Record<RfpDepartment, string> = {
  seleccion: "Selección",
  capacitacion: "Capacitación",
  soporte: "Soporte",
};
export const RFP_STATUS_LABELS: Record<string, string> = {
  analyzing: "Analizando",
  intake_complete: "Análisis completo",
  drafting: "Redactando",
  under_evaluation: "En evaluación",
  waiting_for_approval: "Pendiente de aprobación",
  done: "Terminada",
  discarded: "Descartada",
};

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

export const createRfpTicket = (data: RfpTicketCreate) =>
  request<RfpTicket>("/rfp/tickets", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(data),
  });

// Une dos listas sin repetir ticket_id, de la más reciente a la más antigua
export function mergeTickets(current: RfpTicket[], incoming: RfpTicket[]): RfpTicket[] {
  const byId = new Map([...current, ...incoming].map((t) => [t.ticket_id, t]));
  return [...byId.values()].sort(
    (a, b) =>
      b.created_at.localeCompare(a.created_at) ||
      b.ticket_id.localeCompare(a.ticket_id, undefined, { numeric: true }),
  );
}

export function subscribeToRfpTickets(
  onTicket: (ticket: RfpTicket) => void,
  onStatus: (status: ConnectionStatus) => void,
): () => void {
  return connectSse("/rfp/events", {
    onStatus,
    onMessage: ({ event, data }) => {
      if (event === RFP_EVENT) onTicket(JSON.parse(data) as RfpTicket);
    },
  });
}
