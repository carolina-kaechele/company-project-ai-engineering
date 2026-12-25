"use client";

import { useEffect, useState, type FormEvent } from "react";

import { Can } from "@/components/MeProvider";
import { errorMessage } from "@/lib/account";
import {
  ACTION_LABELS,
  EMPTY_FILTERS,
  RESOURCE_LABELS,
  describeDetail,
  listAudit,
  verifyAudit,
  type AuditEntry,
  type AuditFilters,
} from "@/lib/audit";

const field =
  "mt-1 block rounded-md border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 focus:ring-2 focus:ring-[#ECA400] focus:outline-hidden";
const primary =
  "rounded-md bg-[#001D4A] px-4 py-2 text-sm font-semibold text-white hover:bg-[#27476E] focus:ring-2 focus:ring-[#ECA400] focus:outline-hidden disabled:opacity-60";
const secondary =
  "rounded-md border border-[#001D4A] px-4 py-2 text-sm font-semibold text-[#001D4A] hover:bg-slate-100 focus:ring-2 focus:ring-[#ECA400] focus:outline-hidden disabled:opacity-60";

export function AuditLog() {
  const [filters, setFilters] = useState<AuditFilters>(EMPTY_FILTERS);
  const [entries, setEntries] = useState<AuditEntry[]>([]);
  const [next, setNext] = useState<number | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  useEffect(() => {
    let active = true;
    listAudit(filters)
      .then((page) => {
        if (!active) return;
        setEntries(page.items);
        setNext(page.next_before_id);
        setError("");
      })
      .catch((e) => active && setError(errorMessage(e)))
      .finally(() => active && setLoading(false));
    return () => {
      active = false;
    };
  }, [filters]);

  function search(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setLoading(true);
    setFilters(Object.fromEntries(new FormData(event.currentTarget)) as unknown as AuditFilters);
  }

  async function more() {
    if (next === null) return;
    setLoading(true);
    try {
      const page = await listAudit(filters, next);
      setEntries((current) => [...current, ...page.items]);
      setNext(page.next_before_id);
    } catch (e) {
      setError(errorMessage(e));
    } finally {
      setLoading(false);
    }
  }

  return (
    <div className="space-y-5">
      <Can capability="administer">
        <Integrity />
      </Can>

      <form
        onSubmit={search}
        className="flex flex-wrap items-end gap-4 rounded-lg border border-slate-200 bg-white p-4"
      >
        <label className="text-sm text-slate-700">
          Quién
          <input name="actor" placeholder="Email o parte de él" maxLength={320} className={field} />
        </label>
        <Select name="action" label="Acción" options={ACTION_LABELS} />
        <Select name="resource_type" label="Sobre qué" options={RESOURCE_LABELS} />
        <label className="text-sm text-slate-700">
          Desde
          <input name="from" type="date" className={field} />
        </label>
        <label className="text-sm text-slate-700">
          Hasta
          <input name="to" type="date" className={field} />
        </label>
        <button type="submit" disabled={loading} className={primary}>
          Buscar
        </button>
      </form>

      {error && (
        <p role="alert" className="rounded-lg border border-red-200 bg-red-50 p-4 text-red-800">
          {error}
        </p>
      )}

      <div aria-busy={loading} className="overflow-x-auto rounded-lg border border-slate-200 bg-white">
        <table className="min-w-full divide-y divide-slate-200 text-sm">
          <caption className="sr-only">Acciones registradas, de la más reciente a la más antigua</caption>
          <thead className="bg-slate-50 text-left text-slate-600">
            <tr>
              {["Cuándo", "Quién", "Qué hizo", "Sobre qué", "Desde dónde"].map((title) => (
                <th key={title} scope="col" className="px-4 py-3 font-semibold">
                  {title}
                </th>
              ))}
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100">
            {entries.map((entry) => (
              <tr key={entry.id} data-testid="audit-row" className="align-top">
                <td className="px-4 py-3 whitespace-nowrap text-slate-700">
                  <time dateTime={entry.created_at}>
                    {new Date(entry.created_at).toLocaleString("es-ES", { dateStyle: "short", timeStyle: "medium" })}
                  </time>
                </td>
                <td className="px-4 py-3">
                  <span className="font-medium text-[#001D4A]">{entry.actor_name}</span>
                  {entry.actor_type === "process" && (
                    <span className="ml-2 rounded-sm bg-[#ECA400] px-1.5 py-0.5 text-xs font-bold text-[#001D4A]">
                      Proceso
                    </span>
                  )}
                </td>
                <td className="px-4 py-3 text-slate-800">
                  {ACTION_LABELS[entry.action] ?? entry.action}
                  <span className="block text-slate-600">{describeDetail(entry.detail)}</span>
                </td>
                <td className="px-4 py-3 text-slate-700">
                  {RESOURCE_LABELS[entry.resource_type] ?? entry.resource_type}
                  <span className="block max-w-40 truncate font-mono text-xs" title={entry.resource_id ?? undefined}>
                    {entry.resource_id}
                  </span>
                </td>
                <td className="max-w-40 truncate px-4 py-3 font-mono text-xs text-slate-700" title={entry.origin}>
                  {entry.origin}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        {entries.length === 0 && (
          <p role="status" className="p-5 text-slate-600">
            {loading ? "Cargando…" : "No hay acciones con esos filtros."}
          </p>
        )}
      </div>
      {next !== null && (
        <button type="button" onClick={more} disabled={loading} className={secondary}>
          Ver más antiguas
        </button>
      )}
    </div>
  );
}

function Select({ name, label, options }: { name: string; label: string; options: Record<string, string> }) {
  return (
    <label className="text-sm text-slate-700">
      {label}
      <select name={name} className={field}>
        <option value="">Todas</option>
        {Object.entries(options).map(([value, text]) => (
          <option key={value} value={value}>
            {text}
          </option>
        ))}
      </select>
    </label>
  );
}

function Integrity() {
  const [result, setResult] = useState("");
  const [broken, setBroken] = useState(false);
  const [loading, setLoading] = useState(false);

  async function check() {
    setLoading(true);
    try {
      const { valid, checked, broken_at } = await verifyAudit();
      setBroken(!valid);
      setResult(
        valid
          ? `Registro intacto: ${checked} entradas comprobadas.`
          : `Alguien ha alterado el registro: la entrada ${broken_at} no cuadra con la anterior.`,
      );
    } catch (e) {
      setBroken(true);
      setResult(errorMessage(e));
    } finally {
      setLoading(false);
    }
  }

  return (
    <div className="flex flex-wrap items-center gap-4">
      <button type="button" onClick={check} disabled={loading} className={secondary}>
        Comprobar que nadie lo ha tocado
      </button>
      <p role="status" className={broken ? "font-semibold text-red-800" : "text-emerald-800"}>
        {result}
      </p>
    </div>
  );
}
