import type { Metadata } from "next";
import Link from "next/link";

import { SupplierView } from "@/components/contracts/SupplierView";
import { Can, NoAccess } from "@/components/MeProvider";

export const metadata: Metadata = {
  title: "Proveedor — Nexova Solutions",
};

export default async function SupplierPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  return (
    <div className="mx-auto max-w-4xl space-y-6">
      <Link href="/contratos" className="font-medium text-[#006992] underline focus:ring-2 focus:ring-[#ECA400] focus:outline-hidden">
        Todos los proveedores
      </Link>
      <Can capability="update" department="talent_selection" fallback={<NoAccess />}>
        <SupplierView id={id} />
      </Can>
    </div>
  );
}
