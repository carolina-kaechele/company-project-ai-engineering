"use client";

import { useEffect, useState, type FormEvent } from "react";

import { Can } from "@/components/MeProvider";
import { DEPARTMENT_LABELS, createReport, listReports, updateReport, type Report } from "@/lib/access";
import { errorMessage } from "@/lib/account";

const input =
  "mt-1 block w-full rounded-md border border-slate-300 bg-white px-3 py-2 text-slate-900 focus:ring-2 focus:ring-[#ECA400] focus:outline-hidden";
const primary =
  "rounded-md bg-[#001D4A] px-4 py-2 font-semibold text-white hover:bg-[#27476E] focus:ring-2 focus:ring-[#ECA400] focus:outline-hidden";
const link =
  "rounded-sm text-sm font-semibold text-[#006992] underline focus:ring-2 focus:ring-[#ECA400] focus:outline-hidden";

function ReportFields({ report }: { report?: Report }) {
  return (
    <>
      <label className="block text-sm font-medium text-slate-800">
        Título
        <input name="title" required maxLength={200} defaultValue={report?.title} className={input} />
      </label>
      <label className="block text-sm font-medium text-slate-800">
        Nota
        <textarea
          name="body"
          required
          maxLength={5000}
          rows={3}
          defaultValue={report?.body}
          className={input}
        />
      </label>
    </>
  );
}

const values = (form: HTMLFormElement) => {
  const data = new FormData(form);
  return { title: String(data.get("title")).trim(), body: String(data.get("body")).trim() };
};

export function InternalReports() {
  const [reports, setReports] = useState<Report[] | null>(null);
  const [editing, setEditing] = useState<string | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    listReports()
      .then(setReports)
      .catch((e) => setError(errorMessage(e)));
  }, []);

  async function create(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    setError("");
    try {
      const report = await createReport(values(form));
      setReports((current) => [report, ...(current ?? [])]);
      form.reset();
    } catch (e) {
      setError(errorMessage(e));
    }
  }

  async function update(event: FormEvent<HTMLFormElement>, id: string) {
    event.preventDefault();
    setError("");
    try {
      const report = await updateReport(id, values(event.currentTarget));
      setReports((current) => (current ?? []).map((r) => (r.id === id ? report : r)));
      setEditing(null);
    } catch (e) {
      setError(errorMessage(e));
    }
  }

  return (
    <div className="space-y-6">
      {error && (
        <p role="alert" className="rounded-lg border border-red-200 bg-red-50 p-4 text-red-800">
          {error}
        </p>
      )}
      <form onSubmit={create} className="space-y-3 rounded-lg border border-slate-200 bg-white p-5 shadow-sm">
        <ReportFields />
        <button type="submit" className={primary}>
          Añadir nota
        </button>
      </form>

      {reports?.length === 0 && <p className="text-slate-600">Tu departamento todavía no tiene notas.</p>}
      <ul className="space-y-3">
        {reports?.map((report) => (
          <li key={report.id} className="rounded-lg border border-slate-200 bg-white p-5 shadow-sm">
            {editing === report.id ? (
              <form onSubmit={(e) => update(e, report.id)} className="space-y-3">
                <ReportFields report={report} />
                <button type="submit" className={primary}>
                  Guardar
                </button>{" "}
                <button type="button" onClick={() => setEditing(null)} className={link}>
                  Cancelar
                </button>
              </form>
            ) : (
              <>
                <h2 className="font-semibold text-[#001D4A]">{report.title}</h2>
                <p className="mt-1 whitespace-pre-line text-slate-800">{report.body}</p>
                <p className="mt-2 text-sm text-slate-600">
                  {DEPARTMENT_LABELS[report.department_id.replace("dept_", "")] ?? "Otro departamento"} ·{" "}
                  {new Date(report.created_at).toLocaleDateString("es-ES")}
                </p>
                <Can capability="update">
                  <button type="button" onClick={() => setEditing(report.id)} className={`${link} mt-2`}>
                    Editar
                  </button>
                </Can>
              </>
            )}
          </li>
        ))}
      </ul>
    </div>
  );
}
