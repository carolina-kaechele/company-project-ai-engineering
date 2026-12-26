import type { Metadata } from "next";

import { Can, NoAccess } from "@/components/MeProvider";
import { OnboardingList } from "@/components/onboarding/OnboardingList";

export const metadata: Metadata = {
  title: "Incorporaciones — Nexova Solutions",
};

export default function OnboardingsPage() {
  return (
    <div className="mx-auto max-w-4xl space-y-6">
      <h1 className="text-2xl font-bold tracking-tight text-[#001D4A]">Incorporaciones</h1>
      {/* RR. HH. las ve todas; un supervisor, las de su gente */}
      <Can department="human_resources" fallback={<Can capability="update" fallback={<NoAccess />}><OnboardingList /></Can>}>
        <OnboardingList />
      </Can>
    </div>
  );
}
