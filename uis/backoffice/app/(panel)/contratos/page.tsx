import type { Metadata } from "next";

import { ContractsOverview } from "@/components/contracts/ContractsOverview";
import { Can, NoAccess } from "@/components/MeProvider";

export const metadata: Metadata = {
  title: "Precios y contratos — Nexova Solutions",
};

export default function ContractsPage() {
  return (
    <div className="mx-auto max-w-5xl space-y-6">
      <h1 className="text-2xl font-bold tracking-tight text-[#001D4A]">Precios y contratos</h1>
      <Can capability="update" department="talent_selection" fallback={<NoAccess />}>
        <ContractsOverview />
      </Can>
    </div>
  );
}
