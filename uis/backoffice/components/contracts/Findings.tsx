import type { Finding } from "@/lib/contracts";

// Lo que dice cada especialista. El origen de cada cifra y cada cláusula, a un clic
export function Findings({ findings }: { findings: Finding[] }) {
  return (
    <ul className="space-y-4">
      {findings.map((finding) => (
        <li key={finding.action}>
          <p className="text-slate-800">{finding.text}</p>
          {finding.figures.length + finding.clauses.length > 0 && (
            <details className="mt-1 text-sm">
              <summary className="cursor-pointer font-medium text-[#006992] focus:ring-2 focus:ring-[#ECA400] focus:outline-hidden">
                De dónde sale
              </summary>
              <ul className="mt-2 space-y-2 border-l-2 border-slate-300 pl-3 text-slate-700">
                {finding.figures.map((figure) => (
                  <li key={figure.label}>
                    {figure.label}: {figure.text}. {figure.sources.join("; ")}
                  </li>
                ))}
                {finding.clauses.map((ref) => (
                  <li key={`${ref.clause}-${ref.quote}`}>
                    {ref.contract_id}, cláusula {ref.clause}, página {ref.page}: «{ref.quote}»
                  </li>
                ))}
              </ul>
            </details>
          )}
        </li>
      ))}
    </ul>
  );
}
