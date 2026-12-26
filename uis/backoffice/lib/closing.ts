// Cierre financiero mensual (services/api /financial-close). Los importes llegan como texto decimal:
// la pantalla los coloca y no hace cuentas.
import { request } from "@/lib/account";

export type ReportStatus = "in_review" | "rejected" | "approved";

export interface ReportSummary {
  id: number;
  month: string;
  version: number;
  status: ReportStatus;
  created_at: string;
  comment: string | null;
}

export interface CloseOverview {
  reports: ReportSummary[];
  next_run: string;
  running: boolean;
  can_review: boolean;
}

export interface CloseLine {
  key: string;
  name: string;
  country: string;
  currency: "EUR" | "USD";
  is_income: boolean;
  budget: string;
  actual: string | null;
  deviation: string | null;
  deviation_percent: string | null;
  relevant: boolean;
  actual_eur: string | null;
}

export interface CloseReport extends ReportSummary {
  report: {
    lines: CloseLine[];
    totals: Record<
      "income_budget" | "income_actual" | "expense_budget" | "expense_actual" | "result_budget" | "result_actual",
      string
    > & { excluded: string[] };
    explanations: {
      key: string;
      hypothesis: string | null;
      evidence: { label: string; text: string; sources: string[] }[];
      client_involved: boolean;
    }[];
    missing: string[];
    summary: string[];
  };
  markdown: string;
  reviewed_by: string | null;
  can_review: boolean;
  recipients: string[];
  delivered_to: string[];
}

export interface LedgerRecord {
  entry_id: string;
  day: string | null;
  amount: string | null;
  currency: string;
  unit_price: string | null;
  quantity: string | null;
  source_ref: string;
  source: string;
  doubt: string | null;
}

export const STATUS_LABELS: Record<ReportStatus, string> = {
  in_review: "Pendiente de revisar",
  rejected: "Rechazado",
  approved: "Aprobado y enviado",
};

const BASE = "/financial-close";
export const getCloseOverview = () => request<CloseOverview>(BASE);
export const getCloseReport = (id: string) => request<CloseReport>(`${BASE}/${encodeURIComponent(id)}`);
export const getRecords = (id: number, line: string) =>
  request<LedgerRecord[]>(`${BASE}/${id}/records?line=${encodeURIComponent(line)}`);
export const reviewClose = (id: number, action: "approve" | "reject", comment?: string) =>
  request<unknown>(`${BASE}/${id}/review`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ action, comment }),
  });

export const formatAmount = (value: string) => {
  const amount = Number(value);
  const digits = Number.isInteger(amount) ? 0 : 2;
  return amount
    .toLocaleString("es-ES", { minimumFractionDigits: digits, maximumFractionDigits: digits, useGrouping: "always" })
    .replace("-", "−");
};
export const formatPercent = (value: string) => {
  const percent = Number(value);
  return `${percent > 0 ? "+" : ""}${percent.toLocaleString("es-ES", { maximumFractionDigits: 1 })} %`.replace("-", "−");
};
export const formatMonth = (month: string) =>
  new Date(`${month}-01T00:00:00`).toLocaleDateString("es-ES", { month: "long", year: "numeric" });
