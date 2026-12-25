import type { Metadata } from "next";

import { Can, NoAccess } from "@/components/MeProvider";
import { RfpTicketForm } from "@/components/rfp/RfpTicketForm";
import { RfpTickets } from "@/components/rfp/RfpTickets";

export const metadata: Metadata = {
  title: "Solicitudes RFP — Nexova Solutions",
};

export default function RfpPage() {
  return (
    <div className="mx-auto max-w-4xl space-y-8">
      <div>
        <h1 className="text-2xl font-bold tracking-tight text-[#001D4A]">Solicitudes RFP</h1>
        <p className="mt-2 text-slate-600">
          Las solicitudes nuevas aparecen aquí y en Inicio en cuanto se registran.
        </p>
      </div>
      <Can department="sales" fallback={<NoAccess />}>
        <section aria-labelledby="registrar" className="space-y-3">
          <h2 id="registrar" className="text-lg font-semibold text-[#27476E]">
            Registrar una solicitud
          </h2>
          <RfpTicketForm />
        </section>
        <section aria-labelledby="recibidas" className="space-y-3">
          <h2 id="recibidas" className="text-lg font-semibold text-[#27476E]">
            Recibidas
          </h2>
          <RfpTickets />
        </section>
      </Can>
    </div>
  );
}
