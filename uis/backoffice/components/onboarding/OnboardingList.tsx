"use client";

import Link from "next/link";
import { useCallback, useEffect, useState, type FormEvent } from "react";

import { Can } from "@/components/MeProvider";
import { Notice, button, card, field } from "@/components/ui";
import { ApiError, errorMessage } from "@/lib/account";
import {
  OFFICE_LABELS,
  createOnboarding,
  formatDue,
  listOnboardings,
  listPositions,
  waitingText,
  type NewOnboarding,
  type OnboardingSummary,
} from "@/lib/onboarding";

export function OnboardingList() {
  const [items, setItems] = useState<OnboardingSummary[] | null>(null);
  const [error, setError] = useState("");

  const load = useCallback(
    () =>
      listOnboardings()
        .then(setItems)
        .catch((e) => setError(errorMessage(e))),
    [],
  );
  useEffect(() => {
    void load();
  }, [load]);

  const active = items?.filter((o) => !o.closed_at) ?? [];
  const blocked = active.filter((o) => o.overdue);
  const groups = [
    ["Bloqueadas", blocked],
    ["En marcha", active.filter((o) => !o.overdue)],
    ["Terminadas", items?.filter((o) => o.closed_at) ?? []],
  ] as const;
  return (
    <div className="space-y-8">
      {error && <Notice tone="error">{error}</Notice>}
      {!items && !error && <p role="status">Cargando…</p>}
      {items?.length === 0 && <p className={card}>No hay incorporaciones.</p>}
      {groups.map(
        ([title, group]) =>
          group.length > 0 && (
            <section key={title} aria-label={title}>
              <h2 className="text-lg font-semibold text-[#27476E]">
                {title} ({group.length})
              </h2>
              <ul className="mt-3 space-y-3">
                {group.map((o) => (
                  <li key={o.id} className={card}>
                    <Link
                      href={`/incorporaciones/${o.id}`}
                      className="text-lg font-semibold text-[#006992] underline focus:ring-2 focus:ring-[#ECA400] focus:outline-hidden"
                    >
                      {o.name}
                    </Link>
                    <p className="text-slate-700">
                      {o.position} · {OFFICE_LABELS[o.office]}
                    </p>
                    <p className="mt-2 font-medium text-slate-900">{o.stage_name}</p>
                    {!o.closed_at && <p className="text-slate-700">{waitingText(o)}</p>}
                    {o.due_at && (
                      <p className={o.overdue ? "font-medium text-red-800" : "text-slate-700"}>
                        {o.overdue ? "Venció" : "Hasta"} el {formatDue(o.due_at, o.office)}
                      </p>
                    )}
                  </li>
                ))}
              </ul>
            </section>
          ),
      )}
      <Can department="human_resources">
        <NewForm onCreated={load} />
      </Can>
    </div>
  );
}

function NewForm({ onCreated }: { onCreated: () => Promise<unknown> }) {
  const [positions, setPositions] = useState<{ code: string; name: string }[]>([]);
  const [error, setError] = useState("");
  const [sending, setSending] = useState(false);

  useEffect(() => {
    listPositions()
      .then(setPositions)
      .catch((e) => setError(errorMessage(e)));
  }, []);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    setSending(true);
    setError("");
    try {
      await createOnboarding(Object.fromEntries(new FormData(form)) as unknown as NewOnboarding);
      form.reset();
      await onCreated();
    } catch (e) {
      const status = e instanceof ApiError ? e.status : 0;
      setError(
        status === 409
          ? "Esa persona ya tiene una incorporación."
          : status === 422
            ? "Revisa los emails: los dos necesitan cuenta en el departamento del puesto, y el responsable tiene que ser supervisor."
            : errorMessage(e),
      );
    } finally {
      setSending(false);
    }
  }

  const text = (name: string, label: string, type = "text") => (
    <label className="block font-medium text-slate-800">
      {label}
      <input name={name} type={type} required maxLength={120} className={`mt-1 font-normal ${field}`} />
    </label>
  );
  return (
    <form onSubmit={submit} aria-labelledby="nueva" className={card}>
      <h2 id="nueva" className="text-lg font-semibold text-[#27476E]">
        Nueva incorporación
      </h2>
      <p className="mt-1 text-slate-700">Las dos personas necesitan tener ya una cuenta.</p>
      <div className="mt-4 grid gap-4 sm:grid-cols-2">
        {text("name", "Nombre")}
        {text("email", "Email", "email")}
        {text("manager_name", "Responsable directo")}
        {text("manager_email", "Email del responsable", "email")}
        <label className="block font-medium text-slate-800">
          Puesto
          <select name="position" required className={`mt-1 font-normal ${field}`}>
            {positions.map((p) => (
              <option key={p.code} value={p.code}>
                {p.name}
              </option>
            ))}
          </select>
        </label>
        <label className="block font-medium text-slate-800">
          Oficina
          <select name="office" required className={`mt-1 font-normal ${field}`}>
            {Object.entries(OFFICE_LABELS).map(([value, label]) => (
              <option key={value} value={value}>
                {label}
              </option>
            ))}
          </select>
        </label>
        {text("start_date", "Fecha de inicio", "date")}
      </div>
      {error && (
        <div className="mt-4">
          <Notice tone="error">{error}</Notice>
        </div>
      )}
      <button type="submit" disabled={sending} className={`mt-5 ${button.primary}`}>
        Empezar la incorporación
      </button>
    </form>
  );
}
