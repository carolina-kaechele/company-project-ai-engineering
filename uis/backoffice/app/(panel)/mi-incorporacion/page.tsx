import type { Metadata } from "next";

import { MyJourney } from "@/components/onboarding/MyJourney";

export const metadata: Metadata = {
  title: "Mi incorporación — Nexova Solutions",
};

export default function MyJourneyPage() {
  return (
    <div className="mx-auto max-w-3xl space-y-6">
      <h1 className="text-2xl font-bold tracking-tight text-[#001D4A]">Mi incorporación</h1>
      <MyJourney />
    </div>
  );
}
