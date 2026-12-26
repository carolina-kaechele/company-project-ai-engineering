import type { Metadata } from "next";
import Link from "next/link";

import { OnboardingView } from "@/components/onboarding/OnboardingView";

export const metadata: Metadata = {
  title: "Incorporación — Nexova Solutions",
};

export default async function OnboardingPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  return (
    <div className="mx-auto max-w-4xl space-y-6">
      <Link
        href="/incorporaciones"
        className="font-medium text-[#006992] underline focus:ring-2 focus:ring-[#ECA400] focus:outline-hidden"
      >
        Todas las incorporaciones
      </Link>
      <OnboardingView id={id} />
    </div>
  );
}
