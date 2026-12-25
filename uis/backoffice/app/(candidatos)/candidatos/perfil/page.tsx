import type { Metadata } from "next";
import { Suspense } from "react";

import { CandidateProfile } from "@/components/candidates/CandidateProfile";

export const metadata: Metadata = {
  title: "Mi perfil — Nexova",
};

export default function Page() {
  return (
    <Suspense>
      <CandidateProfile />
    </Suspense>
  );
}
