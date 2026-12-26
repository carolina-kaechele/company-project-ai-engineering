"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";

import { NoAccess } from "@/components/MeProvider";
import { Notice, card } from "@/components/ui";
import { usePolling } from "@/components/usePolling";
import { ApiError, errorMessage } from "@/lib/account";
import { STATUS_LABELS, formatMonth, getCloseOverview, type CloseOverview } from "@/lib/closing";

export function CloseList() {
  const [data, setData] = useState<CloseOverview | null>(null);
  const [error, setError] = useState("");
  const [denied, setDenied] = useState(false);

  const load = useCallback(
    () =>
      getCloseOverview()
        .then(setData)
        .catch((e) => {
          setDenied(e instanceof ApiError && e.status === 403);
          setError(errorMessage(e));
        }),
    [],
  );
  useEffect(() => {
    void load();
  }, [load]);
  usePolling(data?.running ?? false, load);

  if (denied) return <NoAccess />;
  if (!data) return error ? <Notice tone="error">{error}</Notice> : <p role="status">Cargando…</p>;
  return (
    <div className="space-y-6">
      <p className="text-slate-700">
        El próximo cierre se hace solo el{" "}
        {new Date(data.next_run).toLocaleString("es-ES", {
          weekday: "long",
          day: "numeric",
          month: "long",
          hour: "2-digit",
          minute: "2-digit",
          timeZone: "Europe/Madrid",
        })}{" "}
        (hora de Valencia).
      </p>
      {data.running && <p role="status">Preparando el informe…</p>}
      {data.reports.length === 0 && !data.running && <p className={card}>Todavía no hay informes.</p>}
      <ul className="space-y-3">
        {data.reports.map((report) => (
          <li key={report.id} className={card}>
            <Link
              href={`/cierre/${report.id}`}
              className="text-lg font-semibold text-[#006992] underline focus:ring-2 focus:ring-[#ECA400] focus:outline-hidden"
            >
              Cierre de {formatMonth(report.month)}
            </Link>
            <p className="text-slate-700">
              {data.can_review && `Versión ${report.version} · `}
              {STATUS_LABELS[report.status]}
            </p>
          </li>
        ))}
      </ul>
    </div>
  );
}
