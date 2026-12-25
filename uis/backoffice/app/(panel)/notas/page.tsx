import type { Metadata } from "next";

import { InternalReports } from "@/components/reports/InternalReports";

export const metadata: Metadata = {
  title: "Notas internas — Nexova Solutions",
};

export default function NotasPage() {
  return (
    <div className="mx-auto max-w-4xl space-y-6">
      <div>
        <h1 className="text-2xl font-bold tracking-tight text-[#001D4A]">Notas internas</h1>
        <p className="mt-2 text-slate-600">Solo las ve tu departamento.</p>
      </div>
      <InternalReports />
    </div>
  );
}
