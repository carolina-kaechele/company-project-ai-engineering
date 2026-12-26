// Agente de incorporaciones (services/api /onboarding).
import { request } from "@/lib/account";

export type WaitingFor = "hr" | "hire" | "manager" | "people_lead";

export interface OnboardingSummary {
  id: number;
  name: string;
  position: string;
  department_id: string;
  office: "valencia" | "miami";
  manager_name: string;
  start_date: string;
  stage: string;
  stage_name: string;
  waiting_for: WaitingFor | null;
  due_at: string | null;
  overdue: boolean;
  running: boolean;
  closed_at: string | null;
}

export interface OnboardingQuestion {
  id: number;
  question: string;
  status: "pending" | "answered" | "escalated" | "replied";
  answer: string | null;
  source: string | null;
}

export interface OnboardingDetail extends OnboardingSummary {
  stages: { stage: string; name: string; due_at: string; completed_at: string | null }[];
  comment: string | null;
  notices: { recipient: WaitingFor; message: string; created_at: string }[];
  questions: OnboardingQuestion[];
  access_requests: string[];
  access_missing: string[];
  can_decide: boolean;
}

export interface Section {
  title: string;
  text: string;
}

export interface MyOnboarding extends OnboardingDetail {
  attempt: number;
  review: Section[];
  content: Section[];
  check: { id: string; question: string; options: string[] }[];
}

export interface NewOnboarding {
  name: string;
  email: string;
  manager_name: string;
  manager_email: string;
  position: string;
  office: string;
  start_date: string;
}

const BASE = "/onboarding";
const post = (path: string, body: unknown = {}) =>
  request<unknown>(`${BASE}${path}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });

export const listOnboardings = () => request<OnboardingSummary[]>(BASE);
export const getOnboarding = (id: string) => request<OnboardingDetail>(`${BASE}/${encodeURIComponent(id)}`);
export const getMyOnboarding = () => request<MyOnboarding | null>(`${BASE}/me`);
export const listPositions = () => request<{ code: string; name: string }[]>(`${BASE}/positions`);
export const createOnboarding = (data: NewOnboarding) => post("", data);
export const confirmPaperwork = (id: number, stage: string) => post(`/${id}/paperwork`, { stage });
export const decideOnboarding = (id: number, stage: string, action: "approve" | "reject", comment?: string) =>
  post(`/${id}/decision`, { stage, action, comment });
export const replyQuestion = (id: number, question: number, answer: string) =>
  post(`/${id}/questions/${question}/reply`, { answer });
export const sendAnswers = (stage: string, attempt: number, answers: Record<string, string>) =>
  post("/me/answers", { stage, attempt, answers });
export const askQuestion = (question: string) => post("/me/questions", { question });

export const OFFICE_LABELS = { valencia: "Valencia", miami: "Miami" };

const WHEN: Intl.DateTimeFormatOptions = { weekday: "long", day: "numeric", month: "long", hour: "2-digit", minute: "2-digit" };
export const formatWhen = (when: string) => new Date(when).toLocaleString("es-ES", WHEN);

// El plazo es a las 18:00 de su oficina: se dice en esa hora, no en la de quien mira
export const formatDue = (due: string, office: OnboardingSummary["office"]) =>
  office === "miami"
    ? `${new Date(due).toLocaleString("es-ES", { ...WHEN, timeZone: "America/New_York" })} (hora de Miami)`
    : new Date(due).toLocaleString("es-ES", { ...WHEN, timeZone: "Europe/Madrid" });

// A quién se espera, con su nombre cuando se sabe
export function waitingText(o: Pick<OnboardingSummary, "waiting_for" | "manager_name" | "name">): string {
  switch (o.waiting_for) {
    case "hr":
      return "Recursos Humanos tiene que confirmar el trámite";
    case "hire":
      return `${o.name} está estudiando esta etapa`;
    case "manager":
      return `Pendiente de que la apruebe ${o.manager_name}`;
    case "people_lead":
      return "Pendiente de que Patricia Solís apruebe el cierre";
    default:
      return "Terminada";
  }
}
