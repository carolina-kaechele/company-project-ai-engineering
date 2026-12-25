"use client";

import { useState, type FormEvent } from "react";

import { errorMessage } from "@/lib/account";
import {
  DEPARTMENT_LABELS,
  HQ_LABELS,
  createRfpTicket,
  type ClientHq,
  type RfpDepartment,
} from "@/lib/rfp";

const DEPARTMENTS = Object.keys(DEPARTMENT_LABELS) as RfpDepartment[];

export function RfpTicketForm() {
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const [saved, setSaved] = useState("");

  async function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    const data = new FormData(form);
    const services = data.getAll("services_requested") as RfpDepartment[];
    setSaved("");
    if (services.length === 0) {
      setError("Elige al menos un servicio.");
      return;
    }
    setError("");
    setSaving(true);
    try {
      const ticket = await createRfpTicket({
        client_name: String(data.get("client_name")).trim(),
        client_hq: data.get("client_hq") as ClientHq,
        services_requested: services,
      });
      setSaved(`Solicitud ${ticket.ticket_id} registrada.`);
      form.reset();
    } catch (e) {
      setError(errorMessage(e));
    } finally {
      setSaving(false);
    }
  }

  const field =
    "mt-1 w-full rounded-md border border-slate-300 bg-white px-3 py-2 text-slate-900 focus:ring-2 focus:ring-[#ECA400] focus:outline-hidden";
  return (
    <form
      onSubmit={onSubmit}
      aria-busy={saving}
      className="space-y-4 rounded-lg border border-slate-200 bg-white p-5 shadow-sm"
    >
      <div className="grid gap-4 sm:grid-cols-2">
        <label className="text-sm font-medium text-slate-800">
          Cliente
          <input name="client_name" required maxLength={200} pattern=".*\S.*" className={field} />
        </label>
        <label className="text-sm font-medium text-slate-800">
          Sede del cliente
          <select name="client_hq" className={field}>
            {Object.entries(HQ_LABELS).map(([value, label]) => (
              <option key={value} value={value}>
                {label}
              </option>
            ))}
          </select>
        </label>
      </div>
      <fieldset>
        <legend className="text-sm font-medium text-slate-800">Servicios solicitados</legend>
        <div className="mt-1 flex flex-wrap gap-4">
          {DEPARTMENTS.map((value) => (
            <label key={value} className="flex items-center gap-2 text-slate-800">
              <input
                type="checkbox"
                name="services_requested"
                value={value}
                className="size-4 focus:ring-2 focus:ring-[#ECA400]"
              />
              {DEPARTMENT_LABELS[value]}
            </label>
          ))}
        </div>
      </fieldset>
      <button
        type="submit"
        disabled={saving}
        className="rounded-md bg-[#001D4A] px-4 py-2 font-semibold text-white hover:bg-[#27476E] focus:ring-2 focus:ring-[#ECA400] focus:outline-hidden disabled:opacity-60"
      >
        {saving ? "Registrando…" : "Registrar solicitud"}
      </button>
      {error && <p role="alert" className="text-red-800">{error}</p>}
      <p role="status" className="text-emerald-800">{saved}</p>
    </form>
  );
}
