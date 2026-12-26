"use client";

import { useCallback, useEffect, useState } from "react";

import { Can } from "@/components/MeProvider";
import { RfpDocument } from "@/components/rfp/RfpDocument";
import { Fact, List, Notice, button, card, field } from "@/components/rfp/ui";
import { useRfpPolling } from "@/components/rfp/useRfpPolling";
import { errorMessage } from "@/lib/account";
import {
  DEPARTMENT_LABELS,
  HQ_LABELS,
  clientText,
  formatDeadline,
  getRfpTicket,
  reopenRfpSection,
  retryRfpTicket,
  problems,
  statusText,
  type RfpDetail as Detail,
  type RfpSection,
} from "@/lib/rfp";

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

      {ticket.conflicts.map((conflict) => (
        <Notice key={conflict.trigger_id} tone="warning">
          {conflict.message}. Hasta que se corrija no hay propuesta final. Lo arbitra {conflict.arbiter}.
        </Notice>
      ))}
      {ticket.status === "terminado" && <RfpDocument ticketId={ticketId} />}

      {ticket.summary && (
        <section aria-labelledby="resumen" className={card}>
          <h2 id="resumen" className="text-lg font-semibold text-[#27476E]">
            Resumen
          </h2>
          <p className="mt-2 text-slate-800">{ticket.summary}</p>
          <dl className="mt-4 grid gap-4 text-sm sm:grid-cols-2">
            <Fact term="Sede del cliente">{ticket.client_hq && HQ_LABELS[ticket.client_hq]}</Fact>
            <Fact term="Fecha límite">
              {ticket.deadline && formatDeadline(ticket.deadline)}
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
          <Approval ticketId={ticketId} section={section} onChange={load} />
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

// En qué punto está la firma de esta sección
function Approval({
  ticketId,
  section,
  onChange,
}: {
  ticketId: string;
  section: RfpSection;
  onChange: () => Promise<unknown>;
}) {
  const [comment, setComment] = useState("");
  const [error, setError] = useState("");
  const { approval_status: status, department_id: id } = section;
  if (!status) return null;

  async function reopen(event: React.FormEvent) {
    event.preventDefault();
    try {
      await reopenRfpSection(ticketId, id, comment.trim());
      setComment("");
      setError("");
    } catch (e) {
      setError(errorMessage(e));
    }
    await onChange();
  }

  return (
    <div className="mt-5 border-t border-slate-200 pt-4">
      <p className="font-semibold text-slate-800">
        {status === "pending" && `Pendiente de que la apruebe ${section.contact}`}
        {status === "deciding" && "Aplicando la decisión…"}
        {status === "approved" && `Aprobada por ${section.approver}`}
        {status === "rejected" && `Rechazada por ${section.approver}`}
      </p>
      {section.review_message && <p className="mt-1 text-slate-700">{section.review_message}</p>}
      {status === "rejected" && (
        <Can capability="update" fallback={<p className="mt-2 text-slate-600">La reabre un supervisor de Ventas.</p>}>
          <form onSubmit={reopen} className="mt-3 space-y-2">
            <label htmlFor={`reabrir-${id}`} className="block font-medium text-slate-800">
              Qué ha cambiado para volver a pedirla
            </label>
            <textarea
              id={`reabrir-${id}`}
              required
              maxLength={1000}
              rows={2}
              value={comment}
              onChange={(e) => setComment(e.target.value)}
              className={field}
            />
            <button type="submit" disabled={!comment.trim()} className={button.secondary}>
              Volver a pedir la aprobación
            </button>
          </form>
        </Can>
      )}
      {error && (
        <div className="mt-2">
          <Notice tone="error">{error}</Notice>
        </div>
      )}
    </div>
  );
}
