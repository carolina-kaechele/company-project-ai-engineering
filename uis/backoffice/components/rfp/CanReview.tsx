"use client";

import type { ReactNode } from "react";

import { useMe } from "@/components/MeProvider";
import { sees } from "@/lib/access";
import { REVIEW_DEPARTMENTS } from "@/lib/rfp";

// Supervisores de los departamentos que firman una parte de las propuestas
export function CanReview({ fallback = null, children }: { fallback?: ReactNode; children: ReactNode }) {
  const me = useMe();
  const allowed =
    me.capabilities.includes("update") && Object.values(REVIEW_DEPARTMENTS).some((code) => sees(me, code));
  return allowed ? children : fallback;
}
