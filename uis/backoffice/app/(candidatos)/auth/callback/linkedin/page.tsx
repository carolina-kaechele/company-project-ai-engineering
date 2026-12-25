import type { Metadata } from "next";

import { LinkedInCallback } from "@/components/candidates/LinkedInCallback";

export const metadata: Metadata = {
  title: "LinkedIn — Nexova",
};

export default function Page() {
  return (
    <LinkedInCallback />
  );
}
