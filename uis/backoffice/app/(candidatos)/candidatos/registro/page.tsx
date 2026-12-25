import type { Metadata } from "next";

import { CandidateRegister } from "@/components/candidates/CandidateAccess";

export const metadata: Metadata = {
  title: "Crear cuenta — Nexova",
};

export default function Page() {
  return (
    <>
      <h1 className="mb-6 text-2xl font-bold tracking-tight text-[#001D4A]">Crear cuenta</h1>
      <CandidateRegister />
    </>
  );
}
