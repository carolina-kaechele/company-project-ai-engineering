"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";

import { ErrorText, link } from "@/components/candidates/ui";
import { errorMessage } from "@/lib/account";
import { CandidateError, candidateToken, finishLinkedIn } from "@/lib/candidate";

export function LinkedInCallback() {
  const router = useRouter();
  const started = useRef(false);
  const [error, setError] = useState("");
  const [unlinked, setUnlinked] = useState(false);

  useEffect(() => {
    // El código de LinkedIn sirve una vez, y en desarrollo React ejecuta los efectos dos
    if (started.current) return;
    started.current = true;
    finishLinkedIn(new URLSearchParams(window.location.search))
      .then((purpose) =>
        router.replace(purpose === "link" ? "/candidatos/perfil?linkedin=ok" : "/candidatos/perfil"),
      )
      .catch((e) => {
        setUnlinked(e instanceof CandidateError && e.code === "linkedin_not_linked");
        setError(errorMessage(e));
      });
  }, [router]);

  if (!error) return <p role="status">Volviendo de LinkedIn…</p>;
  const back = candidateToken() ? "/candidatos/perfil" : "/candidatos/entrar";
  return (
    <div className="space-y-5">
      <h1 className="text-2xl font-bold tracking-tight text-[#001D4A]">
        {unlinked ? "Todavía no tienes cuenta con ese LinkedIn" : "No hemos podido usar LinkedIn"}
      </h1>
      <ErrorText>{error}</ErrorText>
      <p className="flex flex-wrap gap-4">
        {unlinked && (
          <Link href="/candidatos/registro" className={link}>
            Registrarme
          </Link>
        )}
        <Link href={back} className={link}>
          Volver
        </Link>
      </p>
    </div>
  );
}
