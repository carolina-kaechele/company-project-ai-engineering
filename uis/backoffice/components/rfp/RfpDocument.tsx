"use client";

import { useEffect, useState } from "react";

import { List, Notice, button, card } from "@/components/rfp/ui";
import { errorMessage } from "@/lib/account";
import { getRfpDocument, type RfpFinalDocument } from "@/lib/rfp";

export function RfpDocument({ ticketId }: { ticketId: string }) {
  const [document_, setDocument] = useState<RfpFinalDocument | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    let active = true;
    getRfpDocument(ticketId)
      .then((found) => active && setDocument(found))
      .catch((e) => active && setError(errorMessage(e)));
    return () => {
      active = false;
    };
  }, [ticketId]);

  function download() {
    if (!document_) return;
    const url = URL.createObjectURL(new Blob([document_.markdown], { type: "text/markdown;charset=utf-8" }));
    const link = document.createElement("a");
    link.href = url;
    link.download = `propuesta-${ticketId}.md`;
    link.click();
    URL.revokeObjectURL(url);
  }

  if (error) return <Notice tone="error">{error}</Notice>;
  if (!document_) return null;
  return (
    <section aria-labelledby="propuesta" className={card}>
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h2 id="propuesta" className="text-lg font-semibold text-[#27476E]">
          Propuesta final
        </h2>
        <button type="button" onClick={download} className={button.primary}>
          Descargar propuesta
        </button>
      </div>
      {document_.to_confirm.length > 0 && (
        <div className="mt-4">
          <Notice tone="warning">
            <List title="Antes de enviarla, confirma esto" items={document_.to_confirm} />
          </Notice>
        </div>
      )}
      {document_.sections.map((section) => (
        <div key={section.department_id} className="mt-5">
          <h3 className="font-semibold text-slate-800">{section.department_name}</h3>
          <p className="mt-1 whitespace-pre-line text-slate-800">{section.content}</p>
          <p className="mt-1 text-sm text-slate-600">Aprobada por {section.approver}</p>
        </div>
      ))}
    </section>
  );
}
