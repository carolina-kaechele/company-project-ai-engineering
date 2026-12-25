"use client";

import { useCallback, useEffect, useState } from "react";

import { Can } from "@/components/MeProvider";
import { errorMessage } from "@/lib/account";
import {
  KIND_LABELS,
  OUTCOME_LABELS,
  forgetMemory,
  listMemories,
  listProposals,
  type Memory,
  type Proposal,
} from "@/lib/memory";

const secondary =
  "rounded-md border border-[#001D4A] px-3 py-1.5 text-sm font-semibold text-[#001D4A] hover:bg-slate-100 focus:ring-2 focus:ring-[#ECA400] focus:outline-hidden disabled:opacity-60";
const day = (value: string) => new Date(value).toLocaleDateString("es-ES");

export function AgentMemory() {
  const [memories, setMemories] = useState<Memory[] | null>(null);
  const [asking, setAsking] = useState<number | null>(null);
  const [error, setError] = useState("");

  const load = useCallback(
    () =>
      listMemories()
        .then(setMemories)
        .catch((e) => setError(errorMessage(e))),
    [],
  );
  useEffect(() => {
    void load();
  }, [load]);

  async function forget(id: number) {
    setError("");
    try {
      await forgetMemory(id);
      setAsking(null);
      await load();
    } catch (e) {
      setError(errorMessage(e));
    }
  }

  return (
    <div className="space-y-8">
      {error && (
        <p role="alert" className="rounded-lg border border-red-200 bg-red-50 p-4 text-red-800">
          {error}
        </p>
      )}
      {memories === null && !error && <p role="status">Cargando…</p>}
      {memories?.length === 0 && (
        <p className="rounded-lg border border-slate-200 bg-white p-5 text-slate-600">
          Todavía no recuerda nada. Cuando corrijas al agente en el chat, te preguntará si quieres que lo guarde.
        </p>
      )}
      <ul className="space-y-3">
        {memories?.map((memory) => (
          <li key={memory.id} data-testid="memory" className="rounded-lg border border-slate-200 bg-white p-5">
            <p className="text-sm font-semibold text-[#27476E]">{KIND_LABELS[memory.kind] ?? memory.kind}</p>
            <p className="mt-1 text-slate-900">{memory.fact}</p>
            <p className="mt-1 text-sm text-slate-600">
              {memory.approved_by}, {day(memory.created_at)}. Usada {memory.uses} {memory.uses === 1 ? "vez" : "veces"}.
            </p>
            <Can capability="update">
              <div className="mt-3">
                {asking === memory.id ? (
                  <div role="alert" className="flex flex-wrap items-center gap-3">
                    <span className="text-sm text-slate-800">El agente dejará de usarlo. ¿Lo olvida?</span>
                    <button type="button" onClick={() => forget(memory.id)} className={secondary}>
                      Sí, olvidar
                    </button>
                    <button type="button" onClick={() => setAsking(null)} className={secondary}>
                      Cancelar
                    </button>
                  </div>
                ) : (
                  <button type="button" onClick={() => setAsking(memory.id)} className={secondary}>
                    Olvidar
                  </button>
                )}
              </div>
            </Can>
          </li>
        ))}
      </ul>
      <Can capability="view_audit">
        <Proposals />
      </Can>
    </div>
  );
}

function Proposals() {
  const [proposals, setProposals] = useState<Proposal[]>([]);
  const [error, setError] = useState("");

  useEffect(() => {
    listProposals()
      .then(setProposals)
      .catch((e) => setError(errorMessage(e)));
  }, []);

  return (
    <section aria-labelledby="propuestas" className="space-y-3">
      <h2 id="propuestas" className="text-lg font-semibold text-[#27476E]">
        Todo lo que ha propuesto
      </h2>
      {error && <p role="alert" className="text-red-800">{error}</p>}
      <div className="overflow-x-auto rounded-lg border border-slate-200 bg-white">
        <table className="min-w-full divide-y divide-slate-200 text-sm">
          <caption className="sr-only">Propuestas de memoria y qué decidió cada persona</caption>
          <thead className="bg-slate-50 text-left text-slate-600">
            <tr>
              {["Fecha", "Propuesta", "Quién decidió", "Resultado"].map((title) => (
                <th key={title} scope="col" className="px-4 py-3 font-semibold">
                  {title}
                </th>
              ))}
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100">
            {proposals.map((proposal) => (
              <tr key={proposal.id} className="align-top">
                <td className="px-4 py-3 whitespace-nowrap text-slate-700">{day(proposal.created_at)}</td>
                <td className="px-4 py-3 text-slate-800">{proposal.saved_fact ?? proposal.fact}</td>
                <td className="px-4 py-3 text-slate-700">{proposal.user_name}</td>
                <td className="px-4 py-3 text-slate-800">{OUTCOME_LABELS[proposal.outcome] ?? proposal.outcome}</td>
              </tr>
            ))}
          </tbody>
        </table>
        {proposals.length === 0 && !error && <p className="p-5 text-slate-600">Aún no ha propuesto nada.</p>}
      </div>
    </section>
  );
}
