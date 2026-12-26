// Visor del registro de auditoría (GET /audit).
import { request } from "@/lib/account";

export interface AuditEntry {
  id: number;
  created_at: string;
  actor_type: "user" | "process";
  actor_name: string;
  action: string;
  resource_type: string;
  resource_id: string | null;
  department_id: string | null;
  origin: string;
  detail: Record<string, unknown>;
}

export interface AuditFilters {
  actor: string;
  action: string;
  resource_type: string;
  // Días completos en la hora de quien consulta, incluidos los dos
  from: string;
  to: string;
}

export const EMPTY_FILTERS: AuditFilters = { actor: "", action: "", resource_type: "", from: "", to: "" };

export const ACTION_LABELS: Record<string, string> = {
  "candidate.profile_viewed": "Vio el perfil de un candidato",
  "candidate.profile_exported": "Exportó el perfil de un candidato",
  "candidate.status_changed": "Cambió el estado de un candidato",
  "candidate.reassigned": "Reasignó un candidato",
  "candidate.registered": "Se registró como candidato",
  federated_link: "Vinculó LinkedIn",
  federated_unlink: "Desvinculó LinkedIn",
  federated_login_success: "Entró con LinkedIn",
  federated_login_rejected: "Intentó entrar con un LinkedIn sin vincular",
  "vacancy.created": "Creó una vacante",
  "vacancy.updated": "Modificó una vacante",
  "account.status_updated": "Cambió el estado de una cuenta",
  "deal.status_updated": "Cambió el estado de una negociación",
  "user.created": "Dio de alta un usuario",
  "user.updated": "Modificó un usuario",
  "user.deactivated": "Desactivó un usuario",
  "user.assignment_changed": "Cambió el rol o el departamento",
  "user.deleted": "Borró un usuario",
  "role.created": "Creó un rol",
  "role.updated": "Modificó un rol",
  "department.created": "Creó un departamento",
  "department.updated": "Modificó un departamento",
  "auth.login_succeeded": "Inició sesión",
  "auth.login_failed": "Falló al iniciar sesión",
  "auth.password_changed": "Cambió su contraseña",
  "auth.password_reset": "Restableció su contraseña",
  "incident.created": "Registró una incidencia",
  "incident.status_changed": "Cambió el estado de una incidencia",
  "supplier.created": "Añadió un proveedor",
  "supplier.rate_changed": "Cambió la tarifa de un proveedor",
  "supplier.status_changed": "Cambió el estado de un proveedor",
  "supplier.deleted": "Borró un proveedor",
  "asset.created": "Registró un activo",
  "asset.inbound": "Registró una entrada de activos",
  "asset.outbound": "Registró una salida de activos",
  "internal_report.created": "Creó una nota interna",
  "internal_report.updated": "Modificó una nota interna",
  "internal_report.deleted": "Borró una nota interna",
  "rfp_ticket.created": "Registró una RFP",
  "rfp_ticket.retried": "Volvió a analizar una RFP",
  "rfp_section.approve": "Aprobó una sección de una RFP",
  "rfp_section.request_changes": "Pidió cambios en una sección de una RFP",
  "rfp_section.reject": "Rechazó una sección de una RFP",
  "rfp_section.reopened": "Reabrió una sección rechazada de una RFP",
  "onboarding.created": "Dio de alta una incorporación",
  "onboarding.paperwork_confirmed": "Confirmó un trámite de una incorporación",
  "onboarding.approve": "Aprobó una etapa de una incorporación",
  "onboarding.reject": "Rechazó una etapa de una incorporación",
  "onboarding.question_replied": "Contestó una duda de una incorporación",
  "onboarding.question_answered": "Contestó una duda con el material oficial",
  "onboarding.question_escalated": "Derivó una duda a Recursos Humanos",
  "onboarding.stage_opened": "Abrió una etapa de una incorporación",
  "onboarding.stage_completed": "Dio por completada una etapa de una incorporación",
  "onboarding.finished": "Cerró una incorporación",
  "onboarding.notified": "Envió un aviso de una incorporación",
  "onboarding.access_requested": "Solicitó los accesos de una incorporación",
  "onboarding.access_denied": "Intentó pedir accesos antes de tiempo",
  "supplier.asked": "Preguntó sobre un proveedor",
  "supplier.consulted": "Consultó precios o contratos",
  "supplier.answered": "Contestó sobre un proveedor",
  "supplier.brief_created": "Preparó un resumen para renegociar",
  "supplier.alerted": "Avisó de un proveedor",
  "supplier.message_drafted": "Preparó un mensaje a un proveedor",
  "supplier.message_approve": "Aprobó un mensaje a un proveedor",
  "supplier.message_reject": "Rechazó un mensaje a un proveedor",
  "close.generated": "Preparó el cierre mensual",
  "close.approve": "Aprobó el cierre mensual",
  "close.reject": "Rechazó el cierre mensual",
  "close.distributed": "Envió el cierre mensual",
  "close.data_missing": "No pudo hacer el cierre: faltan datos",
  "memory.approved": "Aprobó que el agente recuerde algo",
  "memory.edited": "Aprobó, con cambios, que el agente recuerde algo",
  "memory.rejected": "Rechazó una propuesta de memoria",
  "memory.discarded": "Dejó sin contestar una propuesta de memoria",
  "memory.blocked": "Intentó que el agente recuerde algo prohibido",
  "memory.forgotten": "Hizo olvidar algo al agente",
  "agent.called_incidents": "Consultó tickets",
  "agent.called_inventory": "Consultó el inventario",
  "agent.refused": "Rechazó una inyección de instrucciones",
  "agent.quarantined_document": "Apartó un documento sospechoso",
};
export const RESOURCE_LABELS: Record<string, string> = {
  candidate: "Candidato",
  vacancy: "Vacante",
  account: "Cuenta",
  deal: "Negociación",
  user: "Usuario",
  role: "Rol",
  department: "Departamento",
  session: "Sesión",
  incident: "Incidencia",
  supplier: "Proveedor",
  asset: "Activo",
  internal_report: "Nota interna",
  rfp_ticket: "RFP",
  onboarding: "Incorporación",
  priced_supplier: "Precios y contratos",
  supplier_message: "Mensaje a un proveedor",
  close_report: "Cierre mensual",
  agent_memory: "Memoria del agente",
  memory_proposal: "Propuesta de memoria",
  agent_run: "Respuesta del agente",
};

export function auditQuery(filters: AuditFilters, beforeId?: number): string {
  const query = new URLSearchParams();
  for (const key of ["actor", "action", "resource_type"] as const) {
    if (filters[key].trim()) query.set(key, filters[key].trim());
  }
  if (filters.from) query.set("since", new Date(`${filters.from}T00:00:00`).toISOString());
  if (filters.to) {
    const next = new Date(`${filters.to}T00:00:00`);
    next.setDate(next.getDate() + 1); // la API excluye `until`: así entra el día entero
    query.set("until", next.toISOString());
  }
  if (beforeId) query.set("before_id", String(beforeId));
  return query.toString();
}

export const listAudit = (filters: AuditFilters, beforeId?: number) =>
  request<{ items: AuditEntry[]; next_before_id: number | null }>(`/audit?${auditQuery(filters, beforeId)}`);

export const verifyAudit = () => request<{ valid: boolean; checked: number; broken_at: number | null }>("/audit/verify");

function text(value: unknown): string {
  if (value === null || value === undefined) return "—";
  if (Array.isArray(value)) return value.join(", ");
  if (typeof value === "object") {
    return Object.values(value).map(text).join(", ");
  }
  return String(value);
}

// { before, after } se lee mejor como «antes → después»
export function describeDetail(detail: Record<string, unknown>): string {
  const { before, after, ...rest } = detail;
  delete rest.on_behalf_of; // un id interno: no dice nada a quien lo lee
  const change = before !== undefined ? `${text(before)} → ${text(after)}` : after !== undefined ? text(after) : "";
  return [change, ...Object.values(rest).map(text)].filter(Boolean).join(" · ");
}
