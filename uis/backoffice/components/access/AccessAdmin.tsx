"use client";

import { useEffect, useState, type FormEvent } from "react";

import {
  assignUser,
  createDepartment,
  createRole,
  createUser,
  label,
  listDepartments,
  listRoles,
  listUsers,
  renameDepartment,
  renameRole,
  type Department,
  type Role,
  type User,
} from "@/lib/access";
import { ApiError, errorMessage } from "@/lib/account";

const field =
  "rounded-md border border-slate-300 bg-white px-2 py-1.5 text-sm text-slate-900 focus:ring-2 focus:ring-[#ECA400] focus:outline-hidden disabled:opacity-60";
const primary =
  "rounded-md bg-[#001D4A] px-3 py-1.5 text-sm font-semibold text-white hover:bg-[#27476E] focus:ring-2 focus:ring-[#ECA400] focus:outline-hidden disabled:opacity-60";
const card = "space-y-4 rounded-lg border border-slate-200 bg-white p-5 shadow-sm";

function message(e: unknown): string {
  if (e instanceof ApiError && e.status === 409) {
    return "No se puede: ya existe, o es el único administrador activo.";
  }
  return errorMessage(e);
}

const loadAll = () => Promise.all([listUsers(), listRoles(), listDepartments()]);

export function AccessAdmin() {
  const [users, setUsers] = useState<User[]>([]);
  const [roles, setRoles] = useState<Role[]>([]);
  const [departments, setDepartments] = useState<Department[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [saved, setSaved] = useState("");

  function show([u, r, d]: Awaited<ReturnType<typeof loadAll>>) {
    setUsers(u);
    setRoles(r.sort((x, y) => x.rank - y.rank));
    setDepartments(d);
  }

  useEffect(() => {
    loadAll()
      .then(show)
      .catch((e) => setError(message(e)))
      .finally(() => setLoading(false));
  }, []);

  async function run(action: () => Promise<unknown>, done: string) {
    setError("");
    setSaved("");
    try {
      await action();
      setSaved(done);
    } catch (e) {
      setError(message(e));
    }
    // También tras un error: los desplegables vuelven a lo que hay guardado
    await loadAll()
      .then(show)
      .catch(() => undefined);
  }

  if (loading) return <p role="status">Cargando…</p>;
  return (
    <div className="space-y-6">
      {error && (
        <p role="alert" className="rounded-lg border border-red-200 bg-red-50 p-4 text-red-800">
          {error}
        </p>
      )}
      <p role="status" className="text-emerald-800">
        {saved}
      </p>

      <section aria-labelledby="usuarios" className={card}>
        <h2 id="usuarios" className="text-lg font-semibold text-[#27476E]">
          Usuarios
        </h2>
        <div className="overflow-x-auto">
          <table className="min-w-full text-sm">
            <thead className="text-left text-slate-600">
              <tr>
                <th scope="col" className="py-2 pr-4">
                  Email
                </th>
                <th scope="col" className="py-2 pr-4">
                  Rol (qué puede hacer)
                </th>
                <th scope="col" className="py-2">
                  Departamento (qué datos ve)
                </th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {users.map((user) => (
                <tr key={user.id}>
                  <th scope="row" className="py-2 pr-4 text-left font-medium text-[#001D4A]">
                    {user.email}
                    {!user.is_active && (
                      <span className="ml-2 font-normal text-slate-500">(desactivado)</span>
                    )}
                  </th>
                  <td className="py-2 pr-4">
                    <select
                      aria-label={`Rol de ${user.email}`}
                      value={user.role_id}
                      onChange={(e) =>
                        run(
                          () => assignUser(user.id, { role_id: e.target.value }),
                          `Rol de ${user.email} actualizado.`,
                        )
                      }
                      className={field}
                    >
                      {roles.map((r) => (
                        <option key={r.id} value={r.id}>
                          {label(r)}
                        </option>
                      ))}
                    </select>
                  </td>
                  <td className="py-2">
                    <select
                      aria-label={`Departamento de ${user.email}`}
                      value={user.department_id ?? ""}
                      onChange={(e) =>
                        run(
                          () => assignUser(user.id, { department_id: e.target.value || null }),
                          `Departamento de ${user.email} actualizado.`,
                        )
                      }
                      className={field}
                    >
                      <option value="">Sin departamento</option>
                      {departments.map((d) => (
                        <option key={d.id} value={d.id}>
                          {label(d)}
                        </option>
                      ))}
                    </select>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <NewUser
          onCreate={(data) => run(() => createUser(data), `${data.email} dado de alta como empleado.`)}
        />
      </section>

      <Catalogue
        title="Departamentos"
        rows={departments}
        onRename={(id, name) => run(() => renameDepartment(id, name), "Departamento actualizado.")}
        onCreate={(data) => run(() => createDepartment(data), "Departamento creado.")}
      />
      <Catalogue
        title="Roles"
        rows={roles}
        withRank
        onRename={(id, name) => run(() => renameRole(id, name), "Rol actualizado.")}
        onCreate={(data) => run(() => createRole(data), "Rol creado.")}
      />
    </div>
  );
}

function NewUser({
  onCreate,
}: {
  onCreate: (data: { email: string; password: string; name: string | null }) => Promise<void>;
}) {
  async function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    const data = new FormData(form);
    await onCreate({
      email: String(data.get("email")).trim(),
      password: String(data.get("password")),
      name: String(data.get("name")).trim() || null,
    });
    form.reset();
  }
  return (
    <form onSubmit={onSubmit} className="flex flex-wrap items-end gap-3 border-t border-slate-200 pt-4">
      <label className="text-sm text-slate-700">
        Email
        <input name="email" type="email" required className={`${field} mt-1 block`} />
      </label>
      <label className="text-sm text-slate-700">
        Nombre
        <input name="name" className={`${field} mt-1 block`} />
      </label>
      <label className="text-sm text-slate-700">
        Contraseña inicial
        <input
          name="password"
          type="password"
          minLength={8}
          required
          autoComplete="new-password"
          className={`${field} mt-1 block`}
        />
      </label>
      <button type="submit" className={primary}>
        Dar de alta
      </button>
    </form>
  );
}

const RANKS = [
  { value: 1, text: "Como Empleado" },
  { value: 2, text: "Como Supervisor" },
  { value: 3, text: "Como Admin" },
];

function Catalogue({
  title,
  rows,
  withRank = false,
  onRename,
  onCreate,
}: {
  title: string;
  rows: (Department & { rank?: number })[];
  withRank?: boolean;
  onRename: (id: string, name: string) => void;
  onCreate: (data: { code: string; name: string; rank: number }) => Promise<void>;
}) {
  const id = title.toLowerCase();
  async function create(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    const data = new FormData(form);
    const base = { code: String(data.get("code")), name: String(data.get("name")).trim() };
    // La API de departamentos no acepta rank
    await onCreate(
      (withRank ? { ...base, rank: Number(data.get("rank")) } : base) as {
        code: string;
        name: string;
        rank: number;
      },
    );
    form.reset();
  }
  return (
    <section aria-labelledby={id} className={card}>
      <h2 id={id} className="text-lg font-semibold text-[#27476E]">
        {title}
      </h2>
      <ul className="space-y-2">
        {rows.map((row) => (
          <li key={row.id}>
            <form
              onSubmit={(e) => {
                e.preventDefault();
                onRename(row.id, String(new FormData(e.currentTarget).get("name")).trim());
              }}
              className="flex flex-wrap items-center gap-2"
            >
              <input
                key={row.name}
                name="name"
                aria-label={`Nombre de ${row.code}`}
                defaultValue={label(row)}
                required
                maxLength={100}
                className={`${field} w-72`}
              />
              <code className="text-xs text-slate-500">{row.code}</code>
              {row.rank && <span className="text-xs text-slate-600">{RANKS[row.rank - 1].text}</span>}
              <button
                type="submit"
                className="rounded-md px-2 py-1 text-sm font-semibold text-[#006992] underline focus:ring-2 focus:ring-[#ECA400] focus:outline-hidden"
              >
                Guardar
              </button>
            </form>
          </li>
        ))}
      </ul>
      <form onSubmit={create} className="flex flex-wrap items-end gap-3 border-t border-slate-200 pt-4">
        <label className="text-sm text-slate-700">
          Código
          <input
            name="code"
            required
            pattern="[a-z][a-z0-9_]{1,49}"
            title="Minúsculas, números y guion bajo"
            className={`${field} mt-1 block`}
          />
        </label>
        <label className="text-sm text-slate-700">
          Nombre
          <input name="name" required maxLength={100} className={`${field} mt-1 block`} />
        </label>
        {withRank && (
          <label className="text-sm text-slate-700">
            Permisos
            <select name="rank" className={`${field} mt-1 block`}>
              {RANKS.map((r) => (
                <option key={r.value} value={r.value}>
                  {r.text}
                </option>
              ))}
            </select>
          </label>
        )}
        <button type="submit" className={primary}>
          Añadir
        </button>
      </form>
    </section>
  );
}
