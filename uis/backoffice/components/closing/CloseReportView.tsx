"use client";

import { useRouter } from "next/navigation";
import { useCallback, useEffect, useState, type FormEvent } from "react";

import { Notice, button, card, field } from "@/components/ui";
import { errorMessage } from "@/lib/account";
import {
  STATUS_LABELS,
  formatAmount,
  formatMonth,
  formatPercent,
  getCloseReport,
  getRecords,
  reviewClose,
  type CloseLine,
  type CloseReport,
  type LedgerRecord,
} from "@/lib/closing";

const heading = "text-lg font-semibold text-[#27476E]";

export function CloseReportView({ id }: { id: string }) {
  const [data, setData] = useState<CloseReport | null>(null);
  const [error, setError] = useState("");

  const load = useCallback(
    () =>
      getCloseReport(id)
        .then(setData)
        .catch((e) => setError(errorMessage(e))),
    [id],
  );
  useEffect(() => {
    void load();
  }, [load]);

  function download() {
    if (!data) return;
    const url = URL.createObjectURL(new Blob([data.markdown], { type: "text/markdown;charset=utf-8" }));
    const link = document.createElement("a");
    link.href = url;
    link.download = `cierre-${data.month}.md`;
    link.click();
    URL.revokeObjectURL(url);
  }

  if (!data) return error ? <Notice tone="error">{error}</Notice> : <p role="status">Cargando…</p>;
  const { report } = data;
  const reviewer = data.recipients.length > 0;
  const byKey = new Map(report.lines.map((line) => [line.key, line]));
  const expenses = Map.groupBy(
    report.lines.filter((line) => !line.is_income),
    (line) => line.country,
  );
  const t = report.totals;
  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold tracking-tight text-[#001D4A]">Cierre de {formatMonth(data.month)}</h1>
          <p className="mt-1 text-slate-700">
            Versión {data.version} · {STATUS_LABELS[data.status]}
            {data.status === "approved" && reviewer && ` a ${data.delivered_to.length} de ${data.recipients.length} personas`}
          </p>
        </div>
        <button type="button" onClick={download} className={button.secondary}>
          Descargar informe
        </button>
      </div>
      {error && <Notice tone="error">{error}</Notice>}
      {data.comment && <Notice tone="warning">Comentario de la revisión: {data.comment}</Notice>}
      {data.can_review && <Review report={data} onError={setError} onApproved={load} />}

      <section aria-labelledby="resumen" className={card}>
        <h2 id="resumen" className={heading}>
          Resumen
        </h2>
        <ul className="mt-2 list-disc space-y-1 pl-5 text-slate-800">
          {report.summary.map((line) => (
            <li key={line}>{line}</li>
          ))}
        </ul>
      </section>

      {report.missing.length > 0 && (
        <Notice tone="warning">
          <h2 className="font-semibold">Datos faltantes o dudosos</h2>
          <ul className="mt-1 list-disc pl-5">
            {report.missing.map((line) => (
              <li key={line}>{line}</li>
            ))}
          </ul>
        </Notice>
      )}

      <section aria-labelledby="consolidado" className={card}>
        <h2 id="consolidado" className={heading}>
          Resultado consolidado en EUR
        </h2>
        <Table
          headers={["", "Presupuesto", "Real"]}
          rows={[
            ["Ingresos", t.income_budget, t.income_actual],
            ["Gastos", t.expense_budget, t.expense_actual],
            ["Resultado", t.result_budget, t.result_actual],
          ].map(([name, budget, actual]) => [name, formatAmount(budget), formatAmount(actual)])}
        />
        {t.excluded.length > 0 && (
          <p className="mt-3 text-sm text-slate-600">
            No incluye {t.excluded.map((key) => byKey.get(key)?.name).join(", ")}, ni en el real ni en el presupuesto.
          </p>
        )}
      </section>

      <section aria-labelledby="desviaciones" className={card}>
        <h2 id="desviaciones" className={heading}>
          Desviaciones relevantes
        </h2>
        {report.explanations.length === 0 && <p className="mt-2 text-slate-800">Ninguna partida se ha desviado un 5 % o más.</p>}
        {report.explanations.map((item) => {
          const line = byKey.get(item.key)!;
          return (
            <div key={item.key} className="mt-5 first-of-type:mt-3">
              <h3 className="font-semibold text-slate-900">
                {line.name}: {formatPercent(line.deviation_percent!)}
              </h3>
              <p className="mt-1 text-slate-800">
                {item.hypothesis ? (
                  <>
                    <strong>Hipótesis.</strong> {item.hypothesis}
                  </>
                ) : (
                  "Sin explicación: los datos no bastan para proponer una causa."
                )}
              </p>
              {item.client_involved && (
                <p className="mt-1 text-slate-800">Hay un cliente relevante en esta desviación. Consulta con quien revisa el informe.</p>
              )}
              <ul className="mt-2 space-y-1 border-l-2 border-slate-300 pl-3 text-sm text-slate-700">
                {item.evidence.map((e) => (
                  <li key={e.label}>
                    {e.label}: {e.text}. <span className="text-slate-600">{e.sources.join("; ")}</span>
                  </li>
                ))}
              </ul>
            </div>
          );
        })}
      </section>

      <Lines id="ingresos" title="Ingresos por línea de negocio" lines={report.lines.filter((l) => l.is_income)} reportId={data.id} reviewer={reviewer} />
      {[...expenses].map(([country, lines]) => (
        <Lines key={country} id={`gastos-${lines[0].currency}`} title={`Gastos en ${country}`} lines={lines} reportId={data.id} reviewer={reviewer} />
      ))}
    </div>
  );
}

function Table({ headers, rows }: { headers: string[]; rows: React.ReactNode[][] }) {
  return (
    <div className="mt-3 overflow-x-auto">
      <table className="w-full text-slate-800">
        <thead className="text-sm text-slate-600">
          <tr>
            {headers.map((header, i) => (
              <th key={header} scope="col" className={`py-2 font-medium ${i ? "pl-4 text-right" : "text-left"}`}>
                {header}
              </th>
            ))}
          </tr>
        </thead>
        <tbody className="divide-y divide-slate-200 align-top">
          {rows.map((cells, r) => (
            <tr key={r}>
              {cells.map((cell, i) => (
                <td key={i} className={`py-2 ${i ? "pl-4 text-right whitespace-nowrap tabular-nums" : ""}`}>
                  {cell}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function Lines({ id, title, lines, reportId, reviewer }: { id: string; title: string; lines: CloseLine[]; reportId: number; reviewer: boolean }) {
  return (
    <section aria-labelledby={id} className={card}>
      <h2 id={id} className={heading}>
        {title}
      </h2>
      <Table
        headers={["Partida", "Presupuesto", "Real", "Desviación"]}
        rows={lines.map((line) => [
          <div key="name">
            {line.name}
            {reviewer && <Records reportId={reportId} line={line} />}
          </div>,
          `${formatAmount(line.budget)} ${line.currency}`,
          line.actual === null ? "Sin registros" : `${formatAmount(line.actual)} ${line.currency}`,
          line.deviation_percent === null ? (
            "—"
          ) : (
            <span key="deviation" className={line.relevant ? "font-semibold text-[#001D4A]" : ""}>
              {formatPercent(line.deviation_percent)}
            </span>
          ),
        ])}
      />
    </section>
  );
}

// De dónde sale una cifra. Solo se piden al abrirlo
function Records({ reportId, line }: { reportId: number; line: CloseLine }) {
  const [records, setRecords] = useState<LedgerRecord[] | null>(null);
  const [error, setError] = useState("");

  function open(event: React.ToggleEvent<HTMLDetailsElement>) {
    if (event.newState !== "open" || records) return;
    getRecords(reportId, line.key)
      .then(setRecords)
      .catch((e) => setError(errorMessage(e)));
  }

  return (
    <details onToggle={open} className="mt-1 text-sm">
      <summary
        aria-label={`Registros de ${line.name}`}
        className="cursor-pointer font-medium text-[#006992] focus:ring-2 focus:ring-[#ECA400] focus:outline-hidden"
      >
        Registros
      </summary>
      {error && <p className="mt-2 text-red-800">{error}</p>}
      {records?.length === 0 && <p className="mt-2 text-slate-700">No hay ninguno.</p>}
      <ul className="mt-2 space-y-1 border-l-2 border-slate-300 pl-3 text-slate-700">
        {records?.map((r) => (
          <li key={r.source}>
            {r.entry_id}: {r.amount === null ? "sin importe" : `${formatAmount(r.amount)} ${r.currency}`}
            {r.unit_price && r.quantity && ` (${formatAmount(r.quantity)} × ${formatAmount(r.unit_price)})`}. {r.source_ref}, {r.source}
            {r.doubt && <strong className="block text-amber-900">No está sumado: {r.doubt}</strong>}
          </li>
        ))}
      </ul>
    </details>
  );
}

function Review({ report, onError, onApproved }: { report: CloseReport; onError: (message: string) => void; onApproved: () => Promise<unknown> }) {
  const router = useRouter();
  const [rejecting, setRejecting] = useState(false);
  const [comment, setComment] = useState("");
  const [sending, setSending] = useState(false);

  async function send(action: "approve" | "reject") {
    setSending(true);
    onError("");
    try {
      await reviewClose(report.id, action, comment.trim() || undefined);
      // La versión nueva es otro informe: aparece en la lista
      if (action === "reject") router.push("/cierre");
      else await onApproved();
    } catch (e) {
      onError(errorMessage(e));
      setSending(false);
    }
  }

  function submit(event: FormEvent) {
    event.preventDefault();
    void send("reject");
  }

  return (
    <section aria-labelledby="revision" className={card}>
      <h2 id="revision" className={heading}>
        Revisión
      </h2>
      <p className="mt-1 text-slate-800">
        Al aprobarlo se envía a {report.recipients.length} personas: {report.recipients.join(", ")}.
      </p>
      {rejecting ? (
        <form onSubmit={submit} className="mt-4 space-y-3">
          <label className="block text-slate-800">
            Qué hay que cambiar
            <textarea required maxLength={1000} rows={3} value={comment} onChange={(e) => setComment(e.target.value)} className={`mt-1 ${field}`} />
          </label>
          <p className="text-sm text-slate-600">Cambia las explicaciones, no las cifras: para corregir una cifra hay que corregir los datos.</p>
          <div className="flex flex-wrap gap-3">
            <button type="submit" disabled={sending || !comment.trim()} className={button.danger}>
              Rechazar y pedir otra versión
            </button>
            <button type="button" onClick={() => setRejecting(false)} className={button.secondary}>
              Cancelar
            </button>
          </div>
        </form>
      ) : (
        <div className="mt-4 flex flex-wrap gap-3">
          <button type="button" disabled={sending} onClick={() => send("approve")} className={button.primary}>
            Aprobar y enviar
          </button>
          <button type="button" disabled={sending} onClick={() => setRejecting(true)} className={button.danger}>
            Rechazar
          </button>
        </div>
      )}
    </section>
  );
}
