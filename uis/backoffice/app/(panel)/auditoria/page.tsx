import type { Metadata } from "next";

import { AuditLog } from "@/components/audit/AuditLog";
import { Can, NoAccess } from "@/components/MeProvider";

export const metadata: Metadata = {
  title: "Registro de auditoría — Nexova Solutions",
};

export default function AuditoriaPage() {
  return (
    <div className="mx-auto max-w-6xl space-y-6">
      <div>
        <h1 className="text-2xl font-bold tracking-tight text-[#001D4A]">Registro de auditoría</h1>
        <p className="mt-2 text-slate-600">
          Quién hizo qué y cuándo. No se puede modificar. Un supervisor ve su departamento; un admin, todo.
        </p>
      </div>
      <Can capability="view_audit" fallback={<NoAccess />}>
        <AuditLog />
      </Can>
    </div>
  );
}
