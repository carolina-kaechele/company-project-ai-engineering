"use client";

import { useCallback, useEffect, useState, type FormEvent } from "react";

import { Findings } from "@/components/contracts/Findings";
import { Notice, button, card, field } from "@/components/ui";
import { ApiError, errorMessage } from "@/lib/account";
import {
  EXCLUDED,
  decideMessage,
  draftMessage,
  formatDay,
  getBrief,
  getSupplier,
  type Brief,
  type SupplierDetail,
  type SupplierMessage,
} from "@/lib/contracts";

const heading = "text-lg font-semibold text-[#27476E]";

export function SupplierView({ id }: { id: string }) {
  const [supplier, setSupplier] = useState<SupplierDetail | null>(null);
  const [brief, setBrief] = useState<Brief | null>(null);
  const [error, setError] = useState("");

  const load = useCallback(
    () =>
      getSupplier(id)
        .then(setSupplier)
        .catch((e) => setError(errorMessage(e))),
    [id],
  );
  useEffect(() => {
    void load();
  }, [load]);

  async function act(action: () => Promise<unknown>, invalid?: string): Promise<boolean> {
    setError("");
    try {
      await action();
      await load();
      return true;
    } catch (e) {
      setError(e instanceof ApiError && e.status === 422 && invalid ? invalid : errorMessage(e));
      return false;
    }
  }

  if (!supplier) return error ? <Notice tone="error">{error}</Notice> : <p role="status">Cargando…</p>;
  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold tracking-tight text-[#001D4A]">{supplier.name}</h1>
        <p className="mt-1 text-slate-700">
          {supplier.category}, {supplier.country}. {supplier.price && `Pagamos ${supplier.price}.`}
        </p>
        {supplier.cancel_before && (
          <p className="mt-1 text-slate-700">Último día para no renovar: {formatDay(supplier.cancel_before)}.</p>
        )}
      </div>
      {error && <Notice tone="error">{error}</Notice>}

      <section aria-labelledby="precio" className={card}>
        <h2 id="precio" className={heading}>
          Último cambio de precio
        </h2>
        <div className="mt-3">
          <Findings findings={supplier.review} />
        </div>
      </section>

      <section aria-labelledby="renegociar" className={card}>
        <h2 id="renegociar" className={heading}>
          Resumen para renegociar
        </h2>
        {brief ? (
          <>
            <p className="mt-2 font-medium text-slate-900">{brief.recommendation}</p>
            <div className="mt-4 border-t border-slate-200 pt-4">
              <Findings findings={brief.findings} />
            </div>
          </>
        ) : (
          <button type="button" onClick={() => act(async () => setBrief(await getBrief(id)))} className={`mt-3 ${button.secondary}`}>
            Preparar resumen
          </button>
        )}
      </section>

      <Messages supplier={supplier} act={act} />

      <section aria-labelledby="contrato" className={card}>
        <h2 id="contrato" className={heading}>
          {supplier.contract_id ? `Contrato ${supplier.contract_id}` : "Sin contrato"}
        </h2>
        {!supplier.contract_id && <p className="mt-2 text-slate-800">Solo hay cotizaciones o compras puntuales.</p>}
        <dl className="mt-3 space-y-4">
          {supplier.terms.map((term) => (
            <div key={term.kind}>
              <dt className="font-semibold text-slate-800">{term.name}</dt>
              <dd className="text-slate-800">
                {term.reason && <p className={term.status === "doubtful" ? "font-medium text-amber-900" : ""}>{term.reason}</p>}
                {term.quote && (
                  <>
                    «{term.quote}»
                    <span className="block text-sm text-slate-600">
                      Cláusula {term.clause}, página {term.page}
                    </span>
                  </>
                )}
              </dd>
            </div>
          ))}
        </dl>
      </section>

      <section aria-labelledby="historico" className={card}>
        <h2 id="historico" className={heading}>
          Histórico de precios
        </h2>
        <ul className="mt-3 space-y-1 text-slate-800">
          {[...supplier.history].reverse().map((figure) => (
            <li key={figure.label} className="flex flex-wrap justify-between gap-x-4">
              <span>
                {figure.label}: {figure.text}
              </span>
              <span className="text-sm text-slate-600">{figure.sources.join("; ")}</span>
            </li>
          ))}
        </ul>
      </section>
    </div>
  );
}

type Act = (action: () => Promise<unknown>, invalid?: string) => Promise<boolean>;

function Messages({ supplier, act }: { supplier: SupplierDetail; act: Act }) {
  const [extra, setExtra] = useState("");

  async function submit(event: FormEvent) {
    event.preventDefault();
    const ok = await act(
      () => draftMessage(supplier.id, extra.trim() || undefined),
      "Un mensaje a un proveedor no puede llevar datos bancarios ni personales.",
    );
    if (ok) setExtra("");
  }

  return (
    <section aria-labelledby="mensajes" className={card}>
      <h2 id="mensajes" className={heading}>
        Mensajes al proveedor
      </h2>
      <p className="mt-1 text-slate-700">La aplicación no envía nada. Cuando esté aprobado, podrás copiarlo.</p>
      <form onSubmit={submit} className="mt-3 space-y-3">
        <label className="block text-slate-800">
          Algo que quieras añadir (opcional)
          <textarea maxLength={1000} rows={2} value={extra} onChange={(e) => setExtra(e.target.value)} className={`mt-1 ${field}`} />
        </label>
        <button type="submit" className={button.secondary}>
          Preparar borrador
        </button>
      </form>
      {supplier.messages.map((message) => (
        <Message key={message.id} message={message} act={act} />
      ))}
    </section>
  );
}

function Message({ message, act }: { message: SupplierMessage; act: Act }) {
  const [copied, setCopied] = useState(false);
  const missing = message.approvers.filter((email) => !message.approved_by.includes(email));

  return (
    <article aria-label={`Mensaje ${message.id}`} className="mt-5 border-t border-slate-200 pt-4">
      <p className="font-semibold text-slate-800">
        {message.status === "approved" && `Aprobado por ${message.approved_by.join(" y ")}`}
        {message.status === "rejected" && "Rechazado"}
        {message.status === "pending" && `Falta que lo apruebe ${missing.join(" y ")}`}
      </p>
      {message.comment && <p className="mt-1 text-slate-700">{message.comment}</p>}
      {message.excluded && <p className="mt-1 text-amber-900">{EXCLUDED}</p>}
      <p className="mt-2 rounded-md bg-slate-50 p-4 whitespace-pre-line text-slate-900">{message.body}</p>
      <div className="mt-3 flex flex-wrap gap-3">
        {message.can_decide && (
          <>
            <button type="button" onClick={() => act(() => decideMessage(message.id, "approve"))} className={button.primary}>
              Aprobar
            </button>
            <button type="button" onClick={() => act(() => decideMessage(message.id, "reject"))} className={button.danger}>
              Rechazar
            </button>
          </>
        )}
        {message.status === "approved" && (
          <button
            type="button"
            onClick={() => act(() => navigator.clipboard.writeText(message.body).then(() => setCopied(true)))}
            className={button.secondary}
          >
            {copied ? "Copiado" : "Copiar mensaje"}
          </button>
        )}
      </div>
    </article>
  );
}
