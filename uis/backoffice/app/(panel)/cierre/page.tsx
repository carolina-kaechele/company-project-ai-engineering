import type { Metadata } from "next";

import { CloseList } from "@/components/closing/CloseList";

export const metadata: Metadata = {
  title: "Cierre mensual — Nexova Solutions",
};

export default function ClosePage() {
  return (
    <div className="mx-auto max-w-4xl space-y-6">
      <h1 className="text-2xl font-bold tracking-tight text-[#001D4A]">Cierre mensual</h1>
      <CloseList />
    </div>
  );
}
