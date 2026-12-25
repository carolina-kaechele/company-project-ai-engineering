import type { Metadata } from "next";

import { SupportChat } from "@/components/SupportChat";

export const metadata: Metadata = {
  title: "Agente de soporte — Nexova Solutions",
};

export default function SoportePage() {
  return (
    <div className="mx-auto max-w-4xl space-y-6">
      <div>
        <h1 className="text-2xl font-bold tracking-tight text-[#001D4A]">Agente de soporte</h1>
        <p className="mt-2 text-slate-600">
          Puedes interrumpir una respuesta en cualquier momento: escribe otra pregunta o pulsa Detener. No
          escribas datos personales: la pregunta se envía a un modelo externo.
        </p>
      </div>
      <SupportChat />
    </div>
  );
}
