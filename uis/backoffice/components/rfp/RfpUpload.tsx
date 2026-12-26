"use client";

import { useRouter } from "next/navigation";
import { useState, type FormEvent } from "react";

import { ApiError, errorMessage } from "@/lib/account";
import { MAX_PDF_MB, uploadRfp } from "@/lib/rfp";

export function RfpUpload() {
  const router = useRouter();
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");

  async function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const file = new FormData(event.currentTarget).get("file") as File;
    if (file.size > MAX_PDF_MB * 1024 * 1024) {
      setError(`El PDF supera los ${MAX_PDF_MB} MB.`);
      return;
    }
    setError("");
    setSaving(true);
    try {
      const ticket = await uploadRfp(file);
      router.push(`/rfp/${ticket.ticket_id}`);
    } catch (e) {
      const notPdf = e instanceof ApiError && e.status === 415;
      setError(notPdf ? "El archivo tiene que ser un PDF." : errorMessage(e));
      setSaving(false);
    }
  }

  return (
    <form
      onSubmit={onSubmit}
      aria-busy={saving}
      className="space-y-4 rounded-lg border border-slate-200 bg-white p-5 shadow-sm"
    >
      <label className="block text-sm font-medium text-slate-800">
        RFP en PDF, hasta {MAX_PDF_MB} MB
        <input
          type="file"
          name="file"
          accept="application/pdf,.pdf"
          required
          className="mt-1 block w-full rounded-md border border-slate-300 bg-white text-slate-900 file:mr-4 file:border-0 file:bg-slate-100 file:px-4 file:py-2 file:font-semibold file:text-[#001D4A] focus:ring-2 focus:ring-[#ECA400] focus:outline-hidden"
        />
      </label>
      <button
        type="submit"
        disabled={saving}
        className="rounded-md bg-[#001D4A] px-4 py-2 font-semibold text-white hover:bg-[#27476E] focus:ring-2 focus:ring-[#ECA400] focus:outline-hidden disabled:opacity-60"
      >
        {saving ? "Subiendo…" : "Subir y analizar"}
      </button>
      {error && (
        <p role="alert" className="text-red-800">
          {error}
        </p>
      )}
    </form>
  );
}
