"use client";

import { createContext, useContext, useEffect, useState, type ReactNode } from "react";

import { errorMessage, getMe, type Capability, type Me } from "@/lib/account";
import { sees } from "@/lib/access";

const MeContext = createContext<Me | null>(null);

// Quién ha iniciado sesión, con su rol y su departamento. Una sola llamada para todo el panel
export function MeProvider({ children }: { children: ReactNode }) {
  const [me, setMe] = useState<Me | null>(null);
  const [error, setError] = useState("");
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    let active = true;
    getMe()
      .then((data) => active && setMe(data))
      .catch((e) => active && setError(errorMessage(e)));
    return () => {
      active = false;
    };
  }, [attempt]);

  if (error) {
    return (
      <div role="alert" className="m-6 rounded-lg border border-red-200 bg-red-50 p-5 text-red-800">
        <p>{error}</p>
        <button
          type="button"
          onClick={() => {
            setError("");
            setAttempt((n) => n + 1);
          }}
          className="mt-3 rounded-md border border-red-800 px-3 py-1.5 font-semibold focus:ring-2 focus:ring-[#ECA400] focus:outline-hidden"
        >
          Reintentar
        </button>
      </div>
    );
  }
  if (!me) return <p role="status" className="sr-only">Cargando tu sesión…</p>;
  return <MeContext value={me}>{children}</MeContext>;
}

export function useMe(): Me {
  const me = useContext(MeContext);
  if (!me) throw new Error("useMe() se usa dentro de <MeProvider>");
  return me;
}

// Enseña algo solo a quien puede usarlo. No protege nada: eso lo hace la API
export function Can({
  capability,
  department,
  fallback = null,
  children,
}: {
  capability?: Capability;
  department?: string;
  fallback?: ReactNode;
  children: ReactNode;
}) {
  const me = useMe();
  const allowed =
    (!capability || me.capabilities.includes(capability)) && (!department || sees(me, department));
  return allowed ? children : fallback;
}

// El cierre mensual es de personas concretas, no de un rol
export function CanReadClose({ children }: { children: ReactNode }) {
  return useMe().reads_close ? children : null;
}

export function NoAccess() {
  return (
    <p role="alert" className="rounded-lg border border-slate-200 bg-white p-5 text-slate-700">
      <strong className="text-[#001D4A]">403.</strong> Tu rol o tu departamento no dan acceso a esta
      página. Si lo necesitas, pídeselo a un administrador.
    </p>
  );
}
