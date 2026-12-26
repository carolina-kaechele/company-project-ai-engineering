"use client";

import { useCallback, useState, type FormEvent } from "react";

import { Can } from "@/components/MeProvider";
import { NO_SENSITIVE, Stages, useLive } from "@/components/onboarding/shared";
import { Notice, button, card, field } from "@/components/ui";
import {
  OFFICE_LABELS,
  confirmPaperwork,
  decideOnboarding,
  formatDue,
  formatWhen,
  getOnboarding,
  replyQuestion,
  waitingText,
  type OnboardingQuestion,
} from "@/lib/onboarding";

const PAPERWORK: Record<string, string> = {
  welcome: "Marcar la documentación como recibida",
  nda: "Marcar el acuerdo como firmado",
};

export function OnboardingView({ id }: { id: string }) {
  const { data: item, error, act } = useLive(useCallback(() => getOnboarding(id), [id]));
  if (!item) return error ? <Notice tone="error">{error}</Notice> : <p role="status">Cargando…</p>;
  const escalated = item.questions.filter((q) => q.status === "escalated");
  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold tracking-tight text-[#001D4A]">{item.name}</h1>
        <p className="mt-1 text-slate-700">
          {item.position} · {OFFICE_LABELS[item.office]} · Responsable: {item.manager_name}
        </p>
      </div>
      {error && <Notice tone="error">{error}</Notice>}

      <section aria-labelledby="ahora" className={card}>
        <h2 id="ahora" className="text-lg font-semibold text-[#27476E]">
          {item.stage_name}
        </h2>
        {!item.closed_at && <p className="mt-1 text-slate-800">{waitingText(item)}</p>}
        {item.due_at && (
          <p className={item.overdue ? "font-medium text-red-800" : "text-slate-700"}>
            {item.overdue ? "Venció" : "Hasta"} el {formatDue(item.due_at, item.office)}
          </p>
        )}
        {item.comment && <p className="mt-2 text-slate-800">Último rechazo: {item.comment}</p>}
        {item.running ? (
          <p role="status" className="mt-4 font-medium text-slate-700">
            Un momento…
          </p>
        ) : (
          <>
            {item.waiting_for === "hr" && (
              <Can department="human_resources">
                <button
                  type="button"
                  onClick={() => act(() => confirmPaperwork(item.id, item.stage))}
                  className={`mt-4 ${button.primary}`}
                >
                  {PAPERWORK[item.stage]}
                </button>
              </Can>
            )}
            {item.can_decide && (
              <Decision
                onDecide={(action, comment) => act(() => decideOnboarding(item.id, item.stage, action, comment), NO_SENSITIVE)}
              />
            )}
          </>
        )}
        <div className="mt-5 border-t border-slate-200 pt-4">
          <Stages onboarding={item} />
        </div>
      </section>

      <section aria-labelledby="accesos" className={card}>
        <h2 id="accesos" className="text-lg font-semibold text-[#27476E]">
          Accesos
        </h2>
        <p className="mt-1 text-slate-800">
          {item.access_requests.length > 0
            ? `Solicitados: ${item.access_requests.join(", ")}.`
            : item.access_missing.length > 0
              ? `No se pueden pedir todavía. Falta completar: ${item.access_missing.join(" y ")}.`
              : "Se pedirán al llegar a la última etapa."}
        </p>
      </section>

      {escalated.length > 0 && (
        <section aria-labelledby="dudas" className={card}>
          <h2 id="dudas" className="text-lg font-semibold text-[#27476E]">
            Dudas sin respuesta en la documentación
          </h2>
          {escalated.map((question) => (
            <Reply
              key={question.id}
              question={question}
              onReply={(answer) => act(() => replyQuestion(item.id, question.id, answer), NO_SENSITIVE)}
            />
          ))}
        </section>
      )}

      {item.notices.length > 0 && (
        <section aria-labelledby="avisos" className={card}>
          <h2 id="avisos" className="text-lg font-semibold text-[#27476E]">
            Avisos enviados
          </h2>
          <ul className="mt-2 space-y-2">
            {[...item.notices].reverse().map((notice) => (
              <li key={notice.created_at + notice.recipient} className="text-slate-800">
                {notice.message}
                <span className="block text-sm text-slate-600">
                  A {{ hire: item.name, manager: item.manager_name, people_lead: "Patricia Solís", hr: "Recursos Humanos" }[notice.recipient]},{" "}
                  {formatWhen(notice.created_at)}
                </span>
              </li>
            ))}
          </ul>
        </section>
      )}
    </div>
  );
}

function Decision({ onDecide }: { onDecide: (action: "approve" | "reject", comment?: string) => Promise<boolean> }) {
  const [rejecting, setRejecting] = useState(false);
  const [comment, setComment] = useState("");

  function submit(event: FormEvent) {
    event.preventDefault();
    void onDecide("reject", comment.trim());
  }

  if (!rejecting) {
    return (
      <div className="mt-4 flex flex-wrap gap-3">
        <button type="button" onClick={() => onDecide("approve")} className={button.primary}>
          Aprobar
        </button>
        <button type="button" onClick={() => setRejecting(true)} className={button.danger}>
          Rechazar
        </button>
      </div>
    );
  }
  return (
    <form onSubmit={submit} className="mt-4 space-y-3">
      <label htmlFor="motivo" className="block font-medium text-slate-800">
        Qué falta para poder aprobarlo
      </label>
      <textarea id="motivo" required maxLength={1000} rows={3} value={comment} onChange={(e) => setComment(e.target.value)} className={field} />
      <p className="text-sm text-slate-600">Lo verá la persona incorporada.</p>
      <div className="flex flex-wrap gap-3">
        <button type="submit" disabled={!comment.trim()} className={button.danger}>
          Rechazar
        </button>
        <button type="button" onClick={() => setRejecting(false)} className={button.secondary}>
          Cancelar
        </button>
      </div>
    </form>
  );
}

function Reply({ question, onReply }: { question: OnboardingQuestion; onReply: (answer: string) => Promise<boolean> }) {
  const [answer, setAnswer] = useState("");

  function submit(event: FormEvent) {
    event.preventDefault();
    void onReply(answer.trim());
  }

  return (
    <div className="mt-4 border-t border-slate-200 pt-4 first-of-type:border-0">
      <p className="font-medium text-slate-900">{question.question}</p>
      <Can department="human_resources" fallback={<p className="mt-1 text-slate-600">La contesta Recursos Humanos.</p>}>
        <form onSubmit={submit} className="mt-2 space-y-3">
          <label className="block text-slate-800">
            Respuesta
            <textarea required maxLength={2000} rows={2} value={answer} onChange={(e) => setAnswer(e.target.value)} className={`mt-1 ${field}`} />
          </label>
          <button type="submit" disabled={!answer.trim()} className={button.secondary}>
            Responder
          </button>
        </form>
      </Can>
    </div>
  );
}
