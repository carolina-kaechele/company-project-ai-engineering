import type { InputHTMLAttributes, ReactNode } from "react";

export const primary =
  "w-full rounded-md bg-[#001D4A] px-4 py-2 font-semibold text-white hover:bg-[#27476E] focus:ring-2 focus:ring-[#ECA400] focus:outline-hidden disabled:opacity-60";
export const secondary =
  "w-full rounded-md border border-[#001D4A] px-4 py-2 font-semibold text-[#001D4A] hover:bg-slate-100 focus:ring-2 focus:ring-[#ECA400] focus:outline-hidden disabled:opacity-60";
export const link =
  "font-medium text-[#006992] underline focus:ring-2 focus:ring-[#ECA400] focus:outline-hidden";

export function Field({ label, ...props }: { label: string } & InputHTMLAttributes<HTMLInputElement>) {
  return (
    <label className="block text-sm font-medium text-slate-800">
      {label}
      <input
        required
        {...props}
        className="mt-1 block w-full rounded-md border border-slate-300 bg-white px-3 py-2 text-slate-900 focus:ring-2 focus:ring-[#ECA400] focus:outline-hidden"
      />
    </label>
  );
}

export function ErrorText({ children }: { children: ReactNode }) {
  return children ? (
    <p role="alert" className="rounded-lg border border-red-200 bg-red-50 p-3 text-red-800">
      {children}
    </p>
  ) : null;
}
