"use client";

import { useState, type FormEvent } from "react";

import { Material, NO_SENSITIVE, Stages, useLive } from "@/components/onboarding/shared";
import { Notice, button, card, field } from "@/components/ui";
import { askQuestion, formatDue, getMyOnboarding, sendAnswers, type MyOnboarding } from "@/lib/onboarding";

type Act = (action: () => Promise<unknown>, invalid?: string) => Promise<boolean>;

const WAITING = {
  hr: "Recursos Humanos está con este trámite. No tienes que hacer nada en esta página.",
  manager: "Has superado la comprobación. Falta que tu responsable lo apruebe.",
  people_lead: "Has completado todas las etapas. Falta que Patricia Solís apruebe el cierre.",
};

export function MyJourney() {
  const { data: mine, error, act } = useLive(getMyOnboarding);

  if (mine === undefined) return error ? <Notice tone="error">{error}</Notice> : <p role="status">Cargando…</p>;
  if (mine === null) return <p className={card}>No tienes ninguna incorporación en marcha.</p>;
  const reminders = mine.notices.slice(-1);
  return (
    <div className="space-y-6">
      {error && <Notice tone="error">{error}</Notice>}
      <section aria-labelledby="etapa" className={card}>
        <h2 id="etapa" className="text-lg font-semibold text-[#001D4A]">
          {mine.closed_at ? "Has terminado tu incorporación" : `Ahora: ${mine.stage_name}`}
        </h2>
        {mine.due_at && (
          <p className="mt-1 text-slate-700">
            {mine.overdue ? "Venció" : "Tienes hasta"} el {formatDue(mine.due_at, mine.office)}.
          </p>
        )}
        {reminders.map((notice) => (
          <p key={notice.created_at} className="mt-2 font-medium text-amber-900">
            {notice.message}
          </p>
        ))}
        {mine.waiting_for && mine.waiting_for !== "hire" && <p className="mt-3 text-slate-800">{WAITING[mine.waiting_for]}</p>}
        {mine.running && (
          <p role="status" className="mt-3 font-medium text-slate-700">
            Un momento…
          </p>
        )}
        {mine.closed_at && mine.access_requests.length > 0 && (
          <p className="mt-3 text-slate-800">Accesos solicitados: {mine.access_requests.join(", ")}.</p>
        )}
        <div className="mt-5 border-t border-slate-200 pt-4">
          <Stages onboarding={mine} />
        </div>
      </section>

      {mine.waiting_for === "hire" && (
        <>
          {mine.comment && <Notice tone="warning">Tu responsable pide que lo repases: {mine.comment}</Notice>}
          {mine.review.length > 0 && (
            <section aria-label="Lo que tienes que repasar" className="rounded-lg border border-amber-200 bg-amber-50 p-5">
              <p className="mb-4 font-semibold text-amber-900">
                Todavía no. Repasa esto y vuelve a intentarlo: las preguntas serán otras.
              </p>
              <Material sections={mine.review} />
            </section>
          )}
          <section aria-label={mine.stage_name} className={card}>
            <Material sections={mine.content} />
          </section>
          {/* Una comprobación nueva empieza vacía */}
          <Check key={`${mine.stage}-${mine.attempt}`} mine={mine} act={act} />
        </>
      )}
      {!mine.closed_at && <Questions mine={mine} act={act} />}
    </div>
  );
}

function Check({ mine, act }: { mine: MyOnboarding; act: Act }) {
  const [answers, setAnswers] = useState<Record<string, string>>({});
  const missing = mine.check.length - Object.keys(answers).length;

  function submit(event: FormEvent) {
    event.preventDefault();
    void act(() => sendAnswers(mine.stage, mine.attempt, answers));
  }

  return (
    <form onSubmit={submit} aria-labelledby="comprobacion" className={card}>
      <h2 id="comprobacion" className="text-lg font-semibold text-[#27476E]">
        Comprobación
      </h2>
      {mine.check.map((question, i) => (
        <fieldset key={question.id} className="mt-5">
          <legend className="font-medium text-slate-900">
            {i + 1}. {question.question}
          </legend>
          {question.options.map((option) => (
            <label key={option} className="mt-2 flex items-start gap-2 text-slate-800">
              <input
                type="radio"
                name={question.id}
                required
                checked={answers[question.id] === option}
                onChange={() => setAnswers({ ...answers, [question.id]: option })}
                className="mt-1.5"
              />
              {option}
            </label>
          ))}
        </fieldset>
      ))}
      <button type="submit" disabled={missing > 0 || mine.running} className={`mt-6 ${button.primary}`}>
        {missing > 0 ? `Te faltan ${missing}` : "Comprobar"}
      </button>
    </form>
  );
}

function Questions({ mine, act }: { mine: MyOnboarding; act: Act }) {
  const [text, setText] = useState("");

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (await act(() => askQuestion(text.trim()), `Revisa tu duda. ${NO_SENSITIVE}`)) setText("");
  }

  return (
    <section aria-labelledby="dudas" className={card}>
      <h2 id="dudas" className="text-lg font-semibold text-[#27476E]">
        Dudas
      </h2>
      <p className="mt-1 text-slate-700">
        Se contestan con la documentación oficial. Si no está ahí, le llega a Recursos Humanos. {NO_SENSITIVE}
      </p>
      <form onSubmit={submit} className="mt-4 space-y-3">
        <label htmlFor="duda" className="block font-medium text-slate-800">
          Tu duda
        </label>
        <input id="duda" required minLength={3} maxLength={500} value={text} onChange={(e) => setText(e.target.value)} className={field} />
        <button type="submit" disabled={text.trim().length < 3} className={button.secondary}>
          Preguntar
        </button>
      </form>
      <ul className="mt-4 space-y-4">
        {[...mine.questions].reverse().map((question) => (
          <li key={question.id} className="border-t border-slate-200 pt-4">
            <p className="font-medium text-slate-900">{question.question}</p>
            <p className="mt-1 text-slate-800">
              {question.answer ??
                (question.status === "pending"
                  ? "Buscando en la documentación…"
                  : "No está en la documentación oficial. Se la he pasado a Recursos Humanos.")}
            </p>
            {question.source && <p className="mt-1 text-sm text-slate-600">Fuente: {question.source}</p>}
          </li>
        ))}
      </ul>
    </section>
  );
}
