import type { Metadata } from "next";

import { Can, NoAccess } from "@/components/MeProvider";
import { RfpTickets } from "@/components/rfp/RfpTickets";
import { RfpUpload } from "@/components/rfp/RfpUpload";

export const metadata: Metadata = {
  title: "Solicitudes RFP — Nexova Solutions",
};

export default function RfpPage() {
  return (
    <div className="mx-auto max-w-4xl space-y-8">
      <div>
        <h1 className="text-2xl font-bold tracking-tight text-[#001D4A]">Solicitudes RFP</h1>
        <p className="mt-2 text-slate-600">
          Sube la RFP de un cliente y te decimos qué pide y a qué departamento hay que pedirle cada cosa.
        </p>
      </div>
      <Can department="sales" fallback={<NoAccess />}>
        <section aria-labelledby="registrar" className="space-y-3">
          <h2 id="registrar" className="text-lg font-semibold text-[#27476E]">
            Subir una RFP
          </h2>
          <RfpUpload />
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
