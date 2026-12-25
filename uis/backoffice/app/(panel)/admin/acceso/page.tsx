import type { Metadata } from "next";

import { AccessAdmin } from "@/components/access/AccessAdmin";
import { Can, NoAccess } from "@/components/MeProvider";

export const metadata: Metadata = {
  title: "Usuarios y permisos — Nexova Solutions",
};

export default function AccesoPage() {
  return (
    <div className="mx-auto max-w-5xl space-y-6">
      <h1 className="text-2xl font-bold tracking-tight text-[#001D4A]">Usuarios y permisos</h1>
      <Can capability="administer" fallback={<NoAccess />}>
        <AccessAdmin />
      </Can>
    </div>
  );
}
