"use client";

import { useCallback, useEffect, useState } from "react";

import { usePolling } from "@/components/usePolling";
import { ApiError, errorMessage } from "@/lib/account";
import type { OnboardingDetail, Section } from "@/lib/onboarding";

/** Carga un dato y lo vuelve a pedir mientras el agente trabaja. `act` hace algo y recarga. */
export function useLive<T extends { running: boolean } | null>(fetcher: () => Promise<T>) {
  const [data, setData] = useState<T | undefined>(undefined);
  const [error, setError] = useState("");

  const load = useCallback(
    () =>
      fetcher()
        .then((found) => {
          setData(found);
          return true;
        })
        .catch((e) => {
          setError(errorMessage(e));
          return false;
        }),
    [fetcher],
  );
  useEffect(() => {
    void load();
  }, [load]);
  usePolling(data?.running ?? false, load);

  async function act(action: () => Promise<unknown>, invalid?: string): Promise<boolean> {
    setError("");
    let ok = true;
    try {
      await action();
    } catch (e) {
      ok = false;
      const status = e instanceof ApiError ? e.status : 0;
      setError(
        status === 409 ? "Esto ha cambiado mientras lo mirabas. Ya tienes la última versión." : status === 422 && invalid ? invalid : errorMessage(e),
      );
    }
    await load();
    return ok;
  }
  return { data, error, act };
}

export const NO_SENSITIVE = "No escribas aquí documentos de identidad, datos bancarios ni salarios.";

export function Stages({ onboarding }: { onboarding: OnboardingDetail }) {
  return (
    <ol className="space-y-2">
      {onboarding.stages.map((stage, i) => {
        const current = stage.stage === onboarding.stage;
        return (
          <li key={stage.stage} aria-current={current ? "step" : undefined} className="flex flex-wrap justify-between gap-x-4">
            <span className={current ? "font-semibold text-[#001D4A]" : "text-slate-800"}>
              {i + 1}. {stage.name}
            </span>
            <span className="text-sm text-slate-600">
              {stage.completed_at
                ? "Completada"
                : `${current && onboarding.overdue ? "Venció" : "Hasta"} el ${new Date(stage.due_at).toLocaleDateString("es-ES", { day: "numeric", month: "long" })}`}
            </span>
          </li>
        );
      })}
    </ol>
  );
}

// El material usa solo listas y negritas: con esto basta, sin un intérprete de Markdown
function inline(text: string) {
  return text.split(/\*\*(.+?)\*\*/g).map((part, i) => (i % 2 ? <strong key={i}>{part}</strong> : part));
}

export function Material({ sections }: { sections: Section[] }) {
  return sections.map((section) => (
    <div key={section.title} className="mt-5 first:mt-0">
      <h3 className="font-semibold text-[#27476E]">{section.title}</h3>
      {section.text.split(/\n\n+/).map((block, i) => {
        const items = block.split("\n").map((line) => line.match(/^(?:-|\d+\.) (.*)/)?.[1]);
        if (items.some((item) => item === undefined)) {
          return (
            <p key={i} className="mt-2 text-slate-800">
              {inline(block)}
            </p>
          );
        }
        const List = /^\d/.test(block) ? "ol" : "ul";
        return (
          <List key={i} className={`mt-2 space-y-1 pl-5 text-slate-800 ${List === "ol" ? "list-decimal" : "list-disc"}`}>
            {items.map((item) => (
              <li key={item}>{inline(item!)}</li>
            ))}
          </List>
        );
      })}
    </div>
  ));
}
