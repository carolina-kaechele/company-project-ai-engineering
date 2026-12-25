import type { Metadata } from "next";

import { CandidateLogin } from "@/components/candidates/CandidateAccess";

export const metadata: Metadata = {
  title: "Entrar — Nexova",
};

export default function Page() {
  return (
    <>
      <h1 className="mb-6 text-2xl font-bold tracking-tight text-[#001D4A]">Entrar</h1>
      <CandidateLogin />
    </>
  );
}
