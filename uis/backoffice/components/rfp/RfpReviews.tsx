"use client";

import { useCallback, useEffect, useState, type FormEvent } from "react";

import { Fact, List, Notice, button, card, field } from "@/components/rfp/ui";
import { useRfpPolling } from "@/components/rfp/useRfpPolling";
import { errorMessage } from "@/lib/account";
import {
  DEPARTMENT_LABELS,
  HQ_LABELS,
  decideRfpSection,
  formatDeadline,
  listRfpReviews,
  problems,
  type RfpDecision,
  type RfpReview,
} from "@/lib/rfp";

type Mode = "read" | "edit" | "request_changes" | "reject";

export function RfpReviews() {
  const [reviews, setReviews] = useState<RfpReview[] | null>(null);
  const [error, setError] = useState("");

  const load = useCallback(
    () =>
      listRfpReviews()
        .then((found) => {
          setReviews(found);
          setError("");
        })
        .catch((e) => setError(errorMessage(e))),
    [],
  );
  useEffect(() => {
    void load();
  }, [load]);
  useRfpPolling(reviews?.some((r) => r.section.approval_status === "deciding") ?? false, load);

  return (
    <div className="space-y-6">
      {error && <Notice tone="error">{error}</Notice>}
      {!reviews && !error && <p role="status">Cargando…</p>}
      {reviews?.length === 0 && <p className={card}>No tienes nada pendiente de aprobar.</p>}
      {reviews?.map((review) => (
        // Si se reescribe, la tarjeta empieza de cero con el texto nuevo
        <Review
          key={`${review.ticket_id}-${review.section.department_id}-${review.section.draft_content?.content}`}
          review={review}
          onDecided={load}
        />
      ))}
    </div>
  );
}

function Review({ review, onDecided }: { review: RfpReview; onDecided: () => Promise<unknown> }) {
  const { section, ticket_id } = review;
  const id = `${ticket_id}-${section.department_id}`;
  const draft = section.draft_content;
  const [mode, setMode] = useState<Mode>("read");
  const [comment, setComment] = useState("");
  const [content, setContent] = useState(draft?.content ?? "");
  // Solo Selección y Capacitación comprometen un plazo, y los dos tienen que cuadrar
  const term = {
    seleccion: { key: "time_to_close_business_days" as const, label: "Días hábiles para cubrir los puestos" },
    capacitacion: { key: "training_start_business_day" as const, label: "Día hábil en que empieza la formación" },
    soporte: null,
  }[section.department_id];
  const [days, setDays] = useState(term && draft?.[term.key] != null ? String(draft[term.key]) : "");
  const [sending, setSending] = useState(false);
  const [error, setError] = useState("");
  const deciding = sending || section.approval_status === "deciding";

  async function decide(decision: RfpDecision) {
    setSending(true);
    setError("");
    try {
      await decideRfpSection(ticket_id, section.department_id, decision);
      await onDecided();
      setMode("read");
      setComment("");
    } catch (e) {
      setError(errorMessage(e));
      await onDecided();
    } finally {
      setSending(false);
    }
  }

  function submit(event: FormEvent) {
    event.preventDefault();
    if (mode === "edit") {
      void decide({
        action: "approve",
        edited_content: content.trim(),
        ...(term && days ? { [term.key]: Number(days) } : {}),
      });
    } else if (mode !== "read") {
      void decide({ action: mode, comment: comment.trim() });
    }
  }

  return (
    <section aria-labelledby={id} className={card}>
      <h2 id={id} className="text-lg font-semibold text-[#27476E]">
        {review.client_name ?? ticket_id} · {DEPARTMENT_LABELS[section.department_id]}
      </h2>
      <p className="mt-2 text-slate-800">{review.summary}</p>
      <dl className="mt-4 grid gap-4 text-sm sm:grid-cols-2">
        <Fact term="Sede del cliente">{review.client_hq && HQ_LABELS[review.client_hq]}</Fact>
        <Fact term="Fecha límite">{review.deadline && formatDeadline(review.deadline)}</Fact>
      </dl>
      {section.review_message && (
        <div className="mt-4">
          <Notice tone="warning">{section.review_message}</Notice>
        </div>
      )}
      <List title="Lo que pide el cliente" items={section.key_aspects.map((a) => a.aspect)} />
      {section.evaluation_results && <List title="Lo que no pasa la evaluación" items={problems(section.evaluation_results)} />}
      {draft && <List title="Por confirmar" items={draft.to_confirm} />}

      {mode !== "edit" && draft && (
        <div className="mt-4">
          <h3 className="font-semibold text-slate-800">Lo que diría la propuesta</h3>
          <p className="mt-1 rounded-md bg-slate-50 p-4 whitespace-pre-line text-slate-900">{draft.content}</p>
          {term && draft[term.key] != null && (
            <p className="mt-2 text-sm text-slate-700">
              {term.label}: {draft[term.key]}
            </p>
          )}
        </div>
      )}

      {deciding ? (
        <p role="status" className="mt-4 font-medium text-slate-700">
          Aplicando tu decisión…
        </p>
      ) : mode === "read" ? (
        <div className="mt-4 flex flex-wrap gap-3">
          <button type="button" onClick={() => decide({ action: "approve" })} className={button.primary}>
            Aprobar
          </button>
          <button type="button" onClick={() => setMode("edit")} className={button.secondary}>
            Corregir y aprobar
          </button>
          <button type="button" onClick={() => setMode("request_changes")} className={button.secondary}>
            Pedir cambios
          </button>
          <button type="button" onClick={() => setMode("reject")} className={button.danger}>
            Rechazar
          </button>
        </div>
      ) : (
        <form onSubmit={submit} className="mt-4 space-y-3">
          {mode === "edit" ? (
            <>
              <label htmlFor={`${id}-texto`} className="block font-medium text-slate-800">
                Texto de la propuesta
              </label>
              <textarea
                id={`${id}-texto`}
                required
                maxLength={6000}
                rows={12}
                value={content}
                onChange={(e) => setContent(e.target.value)}
                className={field}
              />
              {term && (
                <>
                  <label htmlFor={`${id}-dias`} className="block font-medium text-slate-800">
                    {term.label}
                  </label>
                  <input
                    id={`${id}-dias`}
                    type="number"
                    min={0}
                    max={1000}
                    value={days}
                    onChange={(e) => setDays(e.target.value)}
                    className={field}
                  />
                </>
              )}
            </>
          ) : (
            <>
              <label htmlFor={`${id}-motivo`} className="block font-medium text-slate-800">
                {mode === "reject" ? "Por qué la rechazas" : "Qué hay que cambiar"}
              </label>
              <textarea
                id={`${id}-motivo`}
                required
                maxLength={1000}
                rows={3}
                value={comment}
                onChange={(e) => setComment(e.target.value)}
                className={field}
              />
            </>
          )}
          <div className="flex flex-wrap gap-3">
            <button
              type="submit"
              disabled={!(mode === "edit" ? content : comment).trim()}
              className={mode === "reject" ? button.danger : button.primary}
            >
              {{ edit: "Guardar y aprobar", request_changes: "Pedir los cambios", reject: "Rechazar la sección" }[mode]}
            </button>
            <button type="button" onClick={() => setMode("read")} className={button.secondary}>
              Cancelar
            </button>
          </div>
        </form>
      )}
      {error && (
        <div className="mt-4">
          <Notice tone="error">{error}</Notice>
        </div>
      )}
    </section>
  );
}
