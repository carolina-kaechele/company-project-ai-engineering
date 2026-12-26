"use client";

import Link from "next/link";
import { useEffect, useState, type FormEvent } from "react";

import { Findings } from "@/components/contracts/Findings";
import { Notice, button, card, field } from "@/components/ui";
import { ApiError, errorMessage } from "@/lib/account";
import { EXCLUDED, VERDICT_LABELS, askSuppliers, formatDay, getOverview, type Answer, type Overview } from "@/lib/contracts";

const link = "font-semibold text-[#006992] underline focus:ring-2 focus:ring-[#ECA400] focus:outline-hidden";

export function ContractsOverview() {
  const [data, setData] = useState<Overview | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    let active = true;
    getOverview()
      .then((found) => active && setData(found))
      .catch((e) => active && setError(errorMessage(e)));
    return () => {
      active = false;
    };
  }, []);

  if (!data) return error ? <Notice tone="error">{error}</Notice> : <p role="status">Cargando…</p>;
  if (data.suppliers.length === 0) return <p className={card}>Todavía no se han cargado los proveedores.</p>;
  return (
    <div className="space-y-6">
      <Ask />
      {data.alerts.length > 0 && (
        <section aria-labelledby="alertas" className={card}>
          <h2 id="alertas" className="text-lg font-semibold text-[#27476E]">
            Alertas
          </h2>
          <ul className="mt-3 divide-y divide-slate-200">
            {data.alerts.map((alert) => (
              <li key={alert.message} className="py-3 first:pt-0 last:pb-0">
                <Link href={`/contratos/${alert.supplier_id}`} className={link}>
                  {alert.supplier_name}
                </Link>
                <p className="mt-1 text-slate-800">{alert.message}</p>
              </li>
            ))}
          </ul>
        </section>
      )}
      <section aria-labelledby="proveedores" className={card}>
        <h2 id="proveedores" className="text-lg font-semibold text-[#27476E]">
          Proveedores
        </h2>
        <div className="mt-3 overflow-x-auto">
          <table className="w-full text-left text-slate-800">
            <thead className="text-sm text-slate-600">
              <tr>
                <th scope="col" className="py-2 pr-4 font-medium">Proveedor</th>
                <th scope="col" className="py-2 pr-4 font-medium">Precio</th>
                <th scope="col" className="py-2 pr-4 font-medium">Último mes</th>
                <th scope="col" className="py-2 font-medium">Contrato</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-200 align-top">
              {data.suppliers.map((s) => (
                <tr key={s.id}>
                  <td className="py-3 pr-4">
                    <Link href={`/contratos/${s.id}`} className={link}>
                      {s.name}
                    </Link>
                    <span className="block text-sm text-slate-600">
                      {s.category}, {s.country}
                    </span>
                  </td>
                  <td className="py-3 pr-4">{s.price ?? "Sin precio"}</td>
                  <td className="py-3 pr-4">
                    {s.change ?? "Sin cambios"}
                    {s.verdict && (
                      <span className={`block text-sm ${s.verdict === "not_allowed" ? "font-medium text-red-800" : "text-slate-600"}`}>
                        {VERDICT_LABELS[s.verdict]}
                      </span>
                    )}
                  </td>
                  <td className="py-3">{s.contract_id ? (s.expires_on ? `Vence el ${formatDay(s.expires_on)}` : "Vencimiento sin confirmar") : "Sin contrato"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>
      {data.doubtful_rows.length > 0 && (
        <Notice tone="warning">
          <p className="font-semibold">Filas del histórico que no se han podido usar</p>
          <ul className="mt-1 list-disc pl-5">
            {data.doubtful_rows.map((row) => (
              <li key={row}>{row}</li>
            ))}
          </ul>
        </Notice>
      )}
    </div>
  );
}

function Ask() {
  const [question, setQuestion] = useState("");
  const [answer, setAnswer] = useState<Answer | null>(null);
  const [error, setError] = useState("");
  const [sending, setSending] = useState(false);

  async function submit(event: FormEvent) {
    event.preventDefault();
    setSending(true);
    setError("");
    setAnswer(null);
    try {
      setAnswer(await askSuppliers(question.trim()));
    } catch (e) {
      setError(
        e instanceof ApiError && e.status === 422 ? "Escribe una pregunta sobre un proveedor, sin datos bancarios ni personales." : errorMessage(e),
      );
    } finally {
      setSending(false);
    }
  }

  return (
    <section aria-labelledby="preguntar" className={card}>
      <h2 id="preguntar" className="text-lg font-semibold text-[#27476E]">
        Pregunta sobre un proveedor
      </h2>
      <form onSubmit={submit} className="mt-3 space-y-3">
        <label className="block text-slate-800">
          Por ejemplo: ¿JobReach Pro puede subirnos un 8%?
          <input required minLength={3} maxLength={500} value={question} onChange={(e) => setQuestion(e.target.value)} className={`mt-1 ${field}`} />
        </label>
        <button type="submit" disabled={sending || question.trim().length < 3} className={button.primary}>
          {sending ? "Consultando…" : "Preguntar"}
        </button>
      </form>
      {error && (
        <div className="mt-4">
          <Notice tone="error">{error}</Notice>
        </div>
      )}
      {answer && (
        <div role="status" className="mt-5 border-t border-slate-200 pt-4">
          {answer.excluded && <p className="mb-3 text-amber-900">{EXCLUDED}</p>}
          {/* Con un solo dato, su texto ya es la respuesta */}
          {answer.findings.length !== 1 && (
            <p className="mb-4 font-medium text-slate-900">{answer.text.split("\n\n")[0]}</p>
          )}
          <Findings findings={answer.findings} />
        </div>
      )}
    </section>
  );
}
