"use client";

import { useCallback, useEffect, useState, type ReactNode } from "react";

import { useRfpPolling } from "@/components/rfp/useRfpPolling";
import { errorMessage } from "@/lib/account";
import {
  DEPARTMENT_LABELS,
  HQ_LABELS,
  clientText,
  getRfpTicket,
  retryRfpTicket,
  problems,
  statusText,
  type RfpDetail as Detail,
  type RfpSection,
} from "@/lib/rfp";

const card = "rounded-lg border border-slate-200 bg-white p-5 shadow-sm";

export function RfpDetail({ ticketId }: { ticketId: string }) {
  const [ticket, setTicket] = useState<Detail | null>(null);
  const [error, setError] = useState("");

  const load = useCallback(
    () =>
      getRfpTicket(ticketId)
        .then((found) => {
          setTicket(found);
          setError("");
        })
        .catch((e) => setError(errorMessage(e))),
    [ticketId],
  );
  useEffect(() => {
    void load();
  }, [load]);
  useRfpPolling(ticket?.running ?? false, load);

  async function retry() {
    try {
      await retryRfpTicket(ticketId);
    } catch (e) {
      setError(errorMessage(e));
    }
    await load();
  }

  if (!ticket) {
    return error ? <Notice tone="error">{error}</Notice> : <p role="status">Cargando…</p>;
  }
  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold tracking-tight text-[#001D4A]">{clientText(ticket)}</h1>
        <p role="status" className="mt-2 font-medium text-slate-700">
          {ticket.ticket_id} · {statusText(ticket)}
          {ticket.running && ". Puedes salir de esta página: el trabajo sigue."}
        </p>
      </div>
      {error && <Notice tone="error">{error}</Notice>}
      {ticket.suspicious && (
        <Notice tone="warning">
          Este documento contiene frases que intentan dar órdenes al sistema. Revisa el PDF antes de responder.
        </Notice>
      )}
      {ticket.failed && (
        <Notice tone="error">
          <p>{ticket.status_reason}</p>
          <button
            type="button"
            onClick={retry}
            className="mt-3 rounded-md border border-red-800 px-3 py-1.5 text-sm font-semibold hover:bg-red-100 focus:ring-2 focus:ring-[#ECA400] focus:outline-hidden"
          >
            Reintentar
          </button>
        </Notice>
      )}
      {ticket.status === "descartado" && (
        <Notice tone="warning">No es una RFP: {ticket.status_reason}</Notice>
      )}

      {ticket.summary && (
        <section aria-labelledby="resumen" className={card}>
          <h2 id="resumen" className="text-lg font-semibold text-[#27476E]">
            Resumen
          </h2>
          <p className="mt-2 text-slate-800">{ticket.summary}</p>
          <dl className="mt-4 grid gap-4 text-sm sm:grid-cols-2">
            <Fact term="Sede del cliente">{ticket.client_hq && HQ_LABELS[ticket.client_hq]}</Fact>
            <Fact term="Fecha límite">
              {ticket.deadline && new Date(`${ticket.deadline}T00:00:00`).toLocaleDateString("es-ES", { dateStyle: "long" })}
            </Fact>
            <Fact term="Presupuesto">{ticket.budget_range}</Fact>
            <Fact term="Documento">
              {ticket.readability &&
                `${ticket.readability.words} palabras, lectura ${ticket.readability.level}, unos ${ticket.readability.estimated_tokens} tokens`}
            </Fact>
          </dl>
        </section>
      )}

      {ticket.sections.map((section) => (
        <section key={section.department_id} aria-labelledby={section.department_id} className={card}>
          <h2 id={section.department_id} className="text-lg font-semibold text-[#27476E]">
            {DEPARTMENT_LABELS[section.department_id]}: pídeselo a {section.contact}
          </h2>
          <List title="Qué hay que pedirle" items={section.requests} />
          {section.key_aspects.length > 0 && (
            <div className="mt-4">
              <h3 className="font-semibold text-slate-800">Lo que dice la RFP</h3>
              <ul className="mt-1 space-y-3">
                {section.key_aspects.map(({ aspect, evidence }) => (
                  <li key={aspect} className="text-slate-800">
                    {aspect}
                    <blockquote className="mt-1 border-l-2 border-slate-300 pl-3 text-sm text-slate-600">
                      {evidence}
                    </blockquote>
                  </li>
                ))}
              </ul>
            </div>
          )}
          <Draft section={section} />
        </section>
      ))}

      {ticket.open_questions.length > 0 && (
        <section aria-label="Preguntas para el cliente" className={card}>
          <List title="Falta preguntarle al cliente" items={ticket.open_questions} />
        </section>
      )}
    </div>
  );
}

function Draft({ section }: { section: RfpSection }) {
  const { draft_content: draft, evaluation_results: evaluation, section_status: status } = section;
  if (!draft) return null;
  const provisional = status === "needs_human_review";
  return (
    <div className="mt-5 border-t border-slate-200 pt-4">
      <h3 className="font-semibold text-slate-800">
        {provisional ? "Borrador provisional" : "Borrador"}
        <span className="ml-2 text-sm font-normal text-slate-600">
          {status === "evaluating" && "Evaluando…"}
          {status === "passed" && `Pasa la evaluación, versión ${section.iterations}`}
        </span>
      </h3>
      {provisional && evaluation && (
        <div className="mt-2">
          <Notice tone="warning">
            <p className="font-semibold">
              No ha pasado la evaluación en {section.iterations} intentos. {section.contact} tiene que revisar esto:
            </p>
            <ul className="mt-1 list-disc pl-5">
              {problems(evaluation).map((problem) => (
                <li key={problem}>{problem}</li>
              ))}
            </ul>
          </Notice>
        </div>
      )}
      <p className="mt-2 whitespace-pre-line text-slate-800">{draft.content}</p>
      <List title="Por confirmar" items={draft.to_confirm} />
    </div>
  );
}

function List({ title, items }: { title: string; items: string[] }) {
  if (items.length === 0) return null;
  return (
    <div className="mt-3 first:mt-0">
      <h3 className="font-semibold text-slate-800">{title}</h3>
      <ul className="mt-1 list-disc space-y-1 pl-5 text-slate-800">
        {items.map((item) => (
          <li key={item}>{item}</li>
        ))}
      </ul>
    </div>
  );
}

function Fact({ term, children }: { term: string; children: ReactNode }) {
  return (
    <div>
      <dt className="text-slate-600">{term}</dt>
      <dd className="font-medium text-slate-900">{children || "No lo dice"}</dd>
    </div>
  );
}

function Notice({ tone, children }: { tone: "error" | "warning"; children: ReactNode }) {
  const colors =
    tone === "error" ? "border-red-200 bg-red-50 text-red-800" : "border-amber-200 bg-amber-50 text-amber-900";
  return (
    <div role="alert" className={`rounded-lg border p-4 ${colors}`}>
      {children}
    </div>
  );
}
