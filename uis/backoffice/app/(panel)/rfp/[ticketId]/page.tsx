import type { Metadata } from "next";
import Link from "next/link";

import { Can, NoAccess } from "@/components/MeProvider";
import { RfpDetail } from "@/components/rfp/RfpDetail";

export const metadata: Metadata = {
  title: "Solicitud RFP — Nexova Solutions",
};

export default async function RfpTicketPage({ params }: { params: Promise<{ ticketId: string }> }) {
  const { ticketId } = await params;
  return (
    <div className="mx-auto max-w-4xl space-y-6">
      <Link href="/rfp" className="font-medium text-[#006992] underline focus:ring-2 focus:ring-[#ECA400] focus:outline-hidden">
        Todas las solicitudes
      </Link>
      <Can department="sales" fallback={<NoAccess />}>
        <RfpDetail ticketId={ticketId} />
      </Can>
    </div>
  );
}
