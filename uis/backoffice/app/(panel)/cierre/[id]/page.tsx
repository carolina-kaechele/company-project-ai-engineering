import type { Metadata } from "next";
import Link from "next/link";

import { CloseReportView } from "@/components/closing/CloseReportView";

export const metadata: Metadata = {
  title: "Informe de cierre — Nexova Solutions",
};

export default async function CloseReportPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  return (
    <div className="mx-auto max-w-4xl space-y-6">
      <Link href="/cierre" className="font-medium text-[#006992] underline focus:ring-2 focus:ring-[#ECA400] focus:outline-hidden">
        Todos los cierres
      </Link>
      <CloseReportView id={id} />
    </div>
  );
}
