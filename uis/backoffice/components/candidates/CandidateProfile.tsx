"use client";

import { useRouter, useSearchParams } from "next/navigation";
import { useEffect, useState } from "react";

import { ErrorText, link, primary, secondary } from "@/components/candidates/ui";
import { ApiError, errorMessage } from "@/lib/account";
import {
  getCandidate,
  goToLinkedIn,
  setCandidateToken,
  unlinkLinkedIn,
  type CandidateMe,
} from "@/lib/candidate";

export function CandidateProfile() {
  const router = useRouter();
  const justLinked = useSearchParams().get("linkedin") === "ok";
  const [me, setMe] = useState<CandidateMe | null>(null);
  const [error, setError] = useState("");
  const [done, setDone] = useState("");
  const [asking, setAsking] = useState(false);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    getCandidate()
      .then(setMe)
      .catch((e) => {
        if (e instanceof ApiError && (e.status === 401 || e.status === 403)) {
          setCandidateToken(null);
          router.replace("/candidatos/entrar");
        } else setError(errorMessage(e));
      });
  }, [router]);

  async function run(action: () => Promise<void>) {
    setError("");
    setDone("");
    setBusy(true);
    try {
      await action();
    } catch (e) {
      setError(errorMessage(e));
    } finally {
      setBusy(false);
    }
  }

  function unlink() {
    void run(async () => {
      await unlinkLinkedIn();
      setMe(await getCandidate());
      setAsking(false);
      setDone("LinkedIn desvinculado. A partir de ahora entras con tu email y tu contraseña.");
    });
  }

  if (!me) return error ? <ErrorText>{error}</ErrorText> : <p role="status">Cargando tu perfil…</p>;
  const linkedin = me.linked_providers.find((p) => p.provider === "linkedin");
  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold tracking-tight text-[#001D4A]">{me.name ?? "Mi perfil"}</h1>
        <p className="mt-1 text-slate-600">{me.email}</p>
      </div>
      <ErrorText>{error}</ErrorText>
      <p role="status" className="font-medium text-emerald-800">
        {done || (justLinked && linkedin ? "LinkedIn vinculado. Ya puedes entrar con él." : "")}
      </p>

      <section
        aria-labelledby="linkedin"
        className="space-y-3 rounded-lg border border-slate-200 bg-white p-5 shadow-sm"
      >
        <h2 id="linkedin" className="text-lg font-semibold text-[#27476E]">
          Entrar con LinkedIn
        </h2>
        {!linkedin && (
          <>
            <p className="text-slate-700">
              Vincula tu cuenta para no tener que escribir la contraseña. Solo guardamos quién eres en
              LinkedIn y tu email; no leemos ni publicamos nada.
            </p>
            <button
              type="button"
              disabled={busy}
              onClick={() => run(() => goToLinkedIn("link"))}
              className={primary}
            >
              Vincular LinkedIn
            </button>
          </>
        )}
        {linkedin && (
          <>
            <p className="text-slate-700">
              Vinculado: <strong>{linkedin.email_at_link_time}</strong>, desde el{" "}
              {new Date(linkedin.linked_at).toLocaleDateString("es-ES")}.
            </p>
            {!me.has_password ? (
              <p className="rounded-md bg-amber-50 p-3 text-amber-900">
                LinkedIn es tu única forma de entrar. Para desvincularlo, crea antes una contraseña.
              </p>
            ) : asking ? (
              <div role="alert" className="space-y-3">
                <p className="text-slate-800">Dejarás de poder entrar con LinkedIn. ¿Lo desvinculamos?</p>
                <button type="button" disabled={busy} onClick={unlink} className={primary}>
                  Sí, desvincular
                </button>
                <button type="button" onClick={() => setAsking(false)} className={secondary}>
                  Cancelar
                </button>
              </div>
            ) : (
              <button type="button" onClick={() => setAsking(true)} className={secondary}>
                Desvincular LinkedIn
              </button>
            )}
          </>
        )}
      </section>

      <button
        type="button"
        onClick={() => {
          setCandidateToken(null);
          router.replace("/candidatos/entrar");
        }}
        className={link}
      >
        Cerrar sesión
      </button>
    </div>
  );
}
