import type { ReactNode } from "react";

export const card = "rounded-lg border border-slate-200 bg-white p-5 shadow-sm";
export const field =
  "w-full rounded-md border border-slate-400 bg-white px-3 py-2 text-slate-900 focus:ring-2 focus:ring-[#ECA400] focus:outline-hidden";
const base =
  "rounded-md border px-4 py-2 font-semibold focus:ring-2 focus:ring-[#ECA400] focus:outline-hidden disabled:cursor-not-allowed disabled:opacity-60";
export const button = {
  primary: `${base} border-[#006992] bg-[#006992] text-white hover:bg-[#27476E]`,
  secondary: `${base} border-[#006992] text-[#006992] hover:bg-slate-50`,
  danger: `${base} border-red-800 text-red-800 hover:bg-red-50`,
};

export function List({ title, items }: { title: string; items: string[] }) {
  if (items.length === 0) return null;
  return (
    <div className="mt-3 first:mt-0">
      <h3 className="font-semibold text-slate-800">{title}</h3>
      <ul className="mt-1 list-disc space-y-1 pl-5 text-slate-800">
        {items.map((item) => (
          <li key={item}>{item}</li>
        ))}
      </ul>
    </div>
  );
}

export function Fact({ term, children }: { term: string; children: ReactNode }) {
  return (
    <div>
      <dt className="text-slate-600">{term}</dt>
      <dd className="font-medium text-slate-900">{children || "No lo dice"}</dd>
    </div>
  );
}

export function Notice({ tone, children }: { tone: "error" | "warning"; children: ReactNode }) {
  const colors =
    tone === "error" ? "border-red-200 bg-red-50 text-red-800" : "border-amber-200 bg-amber-50 text-amber-900";
  return (
    <div role="alert" className={`rounded-lg border p-4 ${colors}`}>
      {children}
    </div>
  );
}
