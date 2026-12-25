import type { Metadata } from "next";

import { AgentMemory } from "@/components/AgentMemory";

export const metadata: Metadata = {
  title: "Memoria del agente — Nexova Solutions",
};

export default function MemoriaPage() {
  return (
    <div className="mx-auto max-w-4xl space-y-6">
      <div>
        <h1 className="text-2xl font-bold tracking-tight text-[#001D4A]">Memoria del agente</h1>
        <p className="mt-2 text-slate-600">
          Lo que tu departamento le ha enseñado al agente de soporte. Solo guarda lo que una persona confirma en el
          chat.
        </p>
      </div>
      <AgentMemory />
    </div>
  );
}
