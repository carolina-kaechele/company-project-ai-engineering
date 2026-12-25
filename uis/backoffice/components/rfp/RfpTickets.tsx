"use client";

import { useEffect, useState } from "react";

import { errorMessage } from "@/lib/account";
import {
  DEPARTMENT_LABELS,
  HQ_LABELS,
  RFP_STATUS_LABELS,
  listRfpTickets,
  mergeTickets,
  subscribeToRfpTickets,
  type RfpTicket,
} from "@/lib/rfp";
import type { ConnectionStatus } from "@/lib/sse";

const CONNECTION: Record<ConnectionStatus, { text: string; dot: string }> = {
  connecting: { text: "Conectando…", dot: "bg-slate-400" },
  open: { text: "En directo", dot: "bg-emerald-600" },
  reconnecting: { text: "Sin conexión. Reconectando…", dot: "bg-red-600" },
};

export function RfpTickets() {
  const [tickets, setTickets] = useState<RfpTicket[]>([]);
  const [unseen, setUnseen] = useState<ReadonlySet<string>>(new Set());
  const [connection, setConnection] = useState<ConnectionStatus>("connecting");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  useEffect(() => {
    let active = true;
    let listed = false;
    const stop = subscribeToRfpTickets(
      (ticket) => {
        setTickets((current) => mergeTickets(current, [ticket]));
        setUnseen((current) => new Set(current).add(ticket.ticket_id));
      },
      (status) => {
        setConnection(status);
        // El listado se pide con el stream ya abierto: así no queda un hueco entre los dos.
        // Solo una vez; al reconectar, el servidor reenvía lo perdido (Last-Event-ID)
        if (status !== "open" || listed) return;
        listed = true;
        listRfpTickets()
          .then((list) => active && setTickets((current) => mergeTickets(current, list)))
          .catch((e) => {
            listed = false;
            if (active) setError(errorMessage(e));
          })
          .finally(() => active && setLoading(false));
      },
    );
    return () => {
      active = false;
      stop();
    };
  }, []);

  const { text, dot } = CONNECTION[connection];
  return (
    <div className="space-y-4">
      <p className="flex items-center gap-2 text-sm text-slate-600">
        <span aria-hidden="true" className={`size-2 rounded-full ${dot}`} />
        {text}
      </p>

      <div role="status">
        {unseen.size > 0 && (
          <div className="flex flex-wrap items-center justify-between gap-3 rounded-lg border-2 border-[#ECA400] bg-amber-50 p-4">
            <p className="font-semibold text-[#001D4A]">
              {unseen.size === 1
                ? "Ha llegado 1 RFP nueva. Requiere procesamiento."
                : `Han llegado ${unseen.size} RFP nuevas. Requieren procesamiento.`}
            </p>
            <button
              type="button"
              onClick={() => setUnseen(new Set())}
              className="rounded-md border border-[#001D4A] px-3 py-1.5 text-sm font-semibold text-[#001D4A] hover:bg-amber-100 focus:ring-2 focus:ring-[#ECA400] focus:outline-hidden"
            >
              Marcar como vistas
            </button>
          </div>
        )}
      </div>

      {error && (
        <p role="alert" className="rounded-lg border border-red-200 bg-red-50 p-4 text-red-800">
          {error}
        </p>
      )}
      {!error && tickets.length === 0 && (
        <p className="rounded-lg border border-dashed border-slate-300 p-5 text-slate-600">
          {loading ? "Cargando solicitudes…" : "Todavía no hay solicitudes RFP."}
        </p>
      )}

      {tickets.length > 0 && (
        <ul className="space-y-2">
          {tickets.map((ticket) => {
            const isNew = unseen.has(ticket.ticket_id);
            return (
              <li
                key={ticket.ticket_id}
                className={`flex flex-wrap items-center justify-between gap-x-6 gap-y-1 rounded-lg border bg-white p-4 shadow-sm ${
                  isNew ? "border-[#ECA400]" : "border-slate-200"
                }`}
              >
                <div>
                  <p className="font-semibold text-[#001D4A]">
                    {ticket.client_name}
                    {isNew && (
                      <span className="ml-2 rounded-sm bg-[#ECA400] px-1.5 py-0.5 text-xs font-bold text-[#001D4A]">
                        Nueva
                      </span>
                    )}
                  </p>
                  <p className="text-sm text-slate-600">
                    {HQ_LABELS[ticket.client_hq] ?? ticket.client_hq} ·{" "}
                    {ticket.services_requested.map((s) => DEPARTMENT_LABELS[s] ?? s).join(", ")}
                  </p>
                </div>
                <div className="text-sm text-slate-600 sm:text-right">
                  <p className="font-medium text-slate-800">
                    {RFP_STATUS_LABELS[ticket.status] ?? ticket.status}
                  </p>
                  <p>
                    {ticket.ticket_id} ·{" "}
                    <time dateTime={ticket.created_at}>
                      {new Date(ticket.created_at).toLocaleString("es-ES", {
                        dateStyle: "short",
                        timeStyle: "short",
                      })}
                    </time>
                  </p>
                </div>
              </li>
            );
          })}
        </ul>
      )}
    </div>
  );
}
