"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState, type FormEvent } from "react";

import { ErrorText, Field, link, primary, secondary } from "@/components/candidates/ui";
import { ApiError, errorMessage } from "@/lib/account";
import { goToLinkedIn, loginCandidate, registerCandidate } from "@/lib/candidate";

export function CandidateLogin() {
  const router = useRouter();
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function run(action: () => Promise<void>) {
    setError("");
    setBusy(true);
    try {
      await action();
    } catch (e) {
      const wrong = e instanceof ApiError && e.status === 401;
      setError(wrong ? "Email o contraseña incorrectos." : errorMessage(e));
      setBusy(false);
    }
  }

  function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const data = new FormData(event.currentTarget);
    void run(async () => {
      await loginCandidate(String(data.get("email")).trim(), String(data.get("password")));
      router.replace("/candidatos/perfil");
    });
  }

  return (
    <div className="space-y-5">
      <ErrorText>{error}</ErrorText>
      <form onSubmit={onSubmit} className="space-y-4">
        <Field label="Email" name="email" type="email" autoComplete="email" />
        <Field label="Contraseña" name="password" type="password" autoComplete="current-password" />
        <button type="submit" disabled={busy} className={primary}>
          Entrar
        </button>
      </form>
      <button
        type="button"
        disabled={busy}
        onClick={() => run(() => goToLinkedIn("login"))}
        className={secondary}
      >
        Continuar con LinkedIn
      </button>
      <p className="text-sm text-slate-600">
        LinkedIn solo funciona si ya lo has vinculado desde tu perfil. ¿No tienes cuenta?{" "}
        <Link href="/candidatos/registro" className={link}>
          Regístrate
        </Link>
      </p>
    </div>
  );
}

export function CandidateRegister() {
  const router = useRouter();
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const data = new FormData(event.currentTarget);
    setError("");
    setBusy(true);
    try {
      await registerCandidate({
        name: String(data.get("name")).trim(),
        email: String(data.get("email")).trim(),
        password: String(data.get("password")),
      });
      router.replace("/candidatos/perfil");
    } catch (e) {
      setError(errorMessage(e));
      setBusy(false);
    }
  }

  return (
    <div className="space-y-5">
      <ErrorText>{error}</ErrorText>
      <form onSubmit={onSubmit} className="space-y-4">
        <Field label="Nombre" name="name" autoComplete="name" maxLength={200} />
        <Field label="Email" name="email" type="email" autoComplete="email" />
        <Field
          label="Contraseña (mínimo 8 caracteres)"
          name="password"
          type="password"
          minLength={8}
          autoComplete="new-password"
        />
        <button type="submit" disabled={busy} className={primary}>
          Crear cuenta
        </button>
      </form>
      <p className="text-sm text-slate-600">
        ¿Ya tienes cuenta?{" "}
        <Link href="/candidatos/entrar" className={link}>
          Entra
        </Link>
      </p>
    </div>
  );
}
