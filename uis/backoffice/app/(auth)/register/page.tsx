import type { Metadata } from "next";
import Link from "next/link";

export const metadata: Metadata = {
  title: "Crear cuenta — Nexova Solutions",
};

// Las cuentas las crea un admin: dan acceso a datos de clientes, proveedores e inventario.
// La ruta se mantiene porque el tracker enlaza a ella.
export default function RegisterPage() {
  return (
    <section>
      <h1 className="text-2xl font-bold tracking-tight text-[#001D4A]">Crear cuenta</h1>
      <p className="mt-3 text-slate-700">
        Las cuentas del backoffice las crea un administrador de Nexova. Pídele la tuya y entra con el
        email y la contraseña que te dé.
      </p>
      <p className="mt-6">
        <Link href="/login" className="font-medium text-[#006992] underline hover:no-underline">
          Volver al inicio de sesión
        </Link>
      </p>
    </section>
  );
}
