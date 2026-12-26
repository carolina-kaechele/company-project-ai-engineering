import type { Metadata } from "next";

import { NoAccess } from "@/components/MeProvider";
import { CanReview } from "@/components/rfp/CanReview";
import { RfpReviews } from "@/components/rfp/RfpReviews";

export const metadata: Metadata = {
  title: "Aprobar propuestas — Nexova Solutions",
};

export default function RfpReviewsPage() {
  return (
    <div className="mx-auto max-w-4xl space-y-6">
      <div>
        <h1 className="text-2xl font-bold tracking-tight text-[#001D4A]">Aprobar propuestas</h1>
        <p className="mt-2 text-slate-700">
          La parte de tu departamento en cada propuesta. No sale nada hacia el cliente hasta que la apruebes.
        </p>
      </div>
      <CanReview fallback={<NoAccess />}>
        <RfpReviews />
      </CanReview>
    </div>
  );
}
