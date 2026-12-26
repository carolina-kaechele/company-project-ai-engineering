"""Especialista de contratos. Ve los términos y las cláusulas guardadas, y nada más: el precio y el
volumen le llegan en la pregunta cuando le hacen falta.

Los veredictos salen de los términos extraídos, con código. El modelo solo interviene para una
situación abierta (`clause`), y tiene que demostrarla con una cita.
"""
from datetime import date, timedelta
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field
from sqlmodel import Session, col, select

from app import money
from app.agent.harness import _numbers, find_leak
from app.contract_models import ClauseRef, ContractClause, ContractTerm, Figure, Finding, PricedSupplier, SupplierContract
from app.contracts.catalog import CPI_SOURCE, US_CPI, Term, Verdict
from data.pipelines.rfp_intake.document import is_quoted
from data.pipelines.rfp_intake.llm import AgentError, ask_json

ROLE = "especialista_contratos"
_INSTRUCTIONS = """\
Dices qué permite o impide un contrato en una situación concreta, solo con las cláusulas del documento.
Si ninguna la trata, devuelve covered=false: es la respuesta correcta, no supongas lo que es habitual.
JSON: {"covered": bool, "clause": número o null, "quote": "frase literal de la cláusula, en su idioma" o null, \
"answer": "una o dos frases en español" o null}"""


class _Reply(BaseModel):
    model_config = ConfigDict(extra="ignore")
    covered: bool
    clause: int | None = None
    quote: str | None = Field(default=None, max_length=1000)
    answer: str | None = Field(default=None, max_length=800)


def spanish(day: date) -> str:
    return f"{day:%d/%m/%Y}"


class ContractTools:
    def __init__(self, session: Session):
        self._session = session

    def name(self, supplier_id: str) -> str:
        return self._session.get_one(PricedSupplier, supplier_id).name

    def contract(self, supplier_id: str) -> SupplierContract | None:
        return self._session.exec(select(SupplierContract).where(SupplierContract.supplier_id == supplier_id)).first()

    def terms(self, contract_id: str) -> dict[Term, ContractTerm]:
        rows = self._session.exec(select(ContractTerm).where(ContractTerm.contract_id == contract_id)).all()
        return {Term(row.kind): row for row in rows}

    def clauses(self, contract_id: str) -> list[ContractClause]:
        """Sin la de facturación, que no se guarda."""
        return list(self._session.exec(select(ContractClause).where(
            ContractClause.contract_id == contract_id, col(ContractClause.text).is_not(None)
        ).order_by(col(ContractClause.number))))

    def expiry(self, contract_id: str) -> date | None:
        term = self.terms(contract_id).get(Term.EXPIRY)
        return date.fromisoformat(term.value["date"]) if term and term.status == "ok" else None

    def cancel_before(self, contract_id: str) -> date | None:
        """Último día para avisar de que no se renueva."""
        expiry, notice = self.expiry(contract_id), self.terms(contract_id).get(Term.NOTICE)
        return expiry - timedelta(days=notice.value["days"]) if expiry and notice and notice.status == "ok" else None

    def annual_value(self, contract_id: str) -> tuple[Decimal, str] | None:
        term = self.terms(contract_id).get(Term.ANNUAL_VALUE)
        return (Decimal(term.value["amount"]), term.value["currency"]) if term and term.status == "ok" else None


def _ref(term: ContractTerm) -> ClauseRef:
    return ClauseRef(contract_id=term.contract_id, clause=term.clause, page=term.page, quote=term.quote)


def _where(term: ContractTerm) -> str:
    return f"{term.contract_id}, cláusula {term.clause}, página {term.page}"


class ContractSpecialist:
    name = "especialista-contratos"

    def __init__(self, tools: ContractTools, today: date | None = None):
        self._tools = tools
        self._today = today or date.today()

    def _finding(self, action: str, supplier_id: str, text: str, **extra) -> Finding:
        return Finding(agent="contracts", action=f"contracts.{action}", supplier_id=supplier_id, text=text, **extra)

    def _no_contract(self, action: str, supplier_id: str) -> Finding:
        return self._finding(
            action, supplier_id, f"No tenemos contrato con {self._tools.name(supplier_id)}: solo cotizaciones o compras puntuales.",
            verdict=Verdict.NO_CONTRACT, missing=["contrato"],
        )

    def _unusable(self, action: str, supplier_id: str, term: ContractTerm, what: str) -> Finding | None:
        """Si la cláusula no está, o está marcada como dudosa, se dice y no se decide con ella."""
        name = self._tools.name(supplier_id)
        if term.status == "missing":
            return self._finding(action, supplier_id, f"El contrato de {name} ({term.contract_id}) no incluye {what}.",
                                 verdict=Verdict.NO_CLAUSE, missing=[what])
        if term.status == "doubtful":
            return self._finding(
                action, supplier_id,
                f"No puedo asegurarlo: la lectura de {what} en el contrato de {name} está marcada como dudosa. Hay que mirarla en el PDF.",
                verdict=Verdict.UNCLEAR, missing=[what], clauses=[_ref(term)] if term.quote else [],
            )
        return None

    def increase(self, supplier_id: str, percent: Decimal | None, accumulated: Decimal | None = None) -> Finding:
        """¿Permite el contrato esa subida? Sin `percent`, qué límite pone."""
        if (contract := self._tools.contract(supplier_id)) is None:
            return self._no_contract("increase", supplier_id)
        term, name = self._tools.terms(contract.id)[Term.PRICE_REVIEW], self._tools.name(supplier_id)
        if problem := self._unusable("increase", supplier_id, term, "una cláusula de revisión de precio"):
            return problem
        review, cap = term.value["review"], term.value.get("max_percent")
        cap = None if cap is None else Decimal(str(cap))
        sources = [_where(term)]
        if review == "fixed":
            limit, rule = Decimal(0), "el precio es fijo durante toda la vigencia"
        elif review == "cpi":
            limit = US_CPI if cap is None else min(US_CPI, cap)
            sources.append(CPI_SOURCE)
            rule = f"la subida va ligada al IPC de Estados Unidos, que es el {money.percent(US_CPI)}"
            rule += f", con un máximo del {money.percent(cap)}" if cap is not None else ""
        else:
            limit, rule = cap, f"como máximo un {money.percent(cap)} al año"
        limit_figure = Figure(label="Subida máxima", value=limit, unit="%", text=money.percent(limit), sources=sources)
        extra = {"figures": [limit_figure], "clauses": [_ref(term)]}
        clause = f"(cláusula {term.clause}, página {term.page})"
        if percent is None or percent <= 0:
            can = "No puede subirlo" if limit == 0 else "Puede subirlo, con un límite"
            return self._finding("increase", supplier_id, f"{can}. En el contrato de {name}, {rule} {clause}.",
                                 verdict=Verdict.NOT_ALLOWED if limit == 0 else Verdict.ALLOWED, **extra)
        if percent > limit:
            return self._finding("increase", supplier_id, f"El contrato de {name} no permite subir un {money.percent(percent)}: {rule} {clause}.",
                                 verdict=Verdict.NOT_ALLOWED, **extra)
        text = f"El contrato de {name} permite subir un {money.percent(percent)}: {rule} {clause}."
        if accumulated is not None and accumulated > limit:
            return self._finding(
                "increase", supplier_id,
                f"{text} Pero la subida acumulada en el histórico es del {money.percent(accumulated)} y lo supera: hay que revisarlo con el proveedor.",
                verdict=Verdict.UNCLEAR, **extra,
            )
        if days := term.value.get("days"):
            text += f" Tenía que avisar con {days} días de antelación; no consta si lo hizo."
        return self._finding("increase", supplier_id, text, verdict=Verdict.ALLOWED, **extra)

    def deadlines(self, supplier_id: str) -> Finding:
        if (contract := self._tools.contract(supplier_id)) is None:
            return self._no_contract("deadlines", supplier_id)
        terms, name = self._tools.terms(contract.id), self._tools.name(supplier_id)
        expiry, notice = terms[Term.EXPIRY], terms[Term.NOTICE]
        if problem := self._unusable("deadlines", supplier_id, expiry, "una fecha de vencimiento"):
            return problem
        text = f"El contrato de {name} vence el {spanish(self._tools.expiry(contract.id))} (cláusula {expiry.clause}, página {expiry.page})."
        if problem := self._unusable("deadlines", supplier_id, notice, "un preaviso"):
            return problem.model_copy(update={"text": f"{text} {problem.text}", "clauses": [_ref(expiry), *problem.clauses]})
        limit, days = self._tools.cancel_before(contract.id), notice.value["days"]
        where = f"(cláusula {notice.clause}, página {notice.page})"
        consequence = "se renueva solo" if notice.value.get("renews_automatically") else "no queda avisada la no renovación"
        if months := notice.value.get("renewal_months"):
            consequence += f" por {months} meses"
        if limit >= self._today:
            text += f" Para no renovarlo hay que avisar como tarde el {spanish(limit)}, {days} días antes; si no, {consequence} {where}."
        else:
            text += f" El plazo para avisar de que no se renueva terminó el {spanish(limit)}, {days} días antes {where}."
        return self._finding("deadlines", supplier_id, text, clauses=[_ref(expiry), _ref(notice)])

    def exit(self, supplier_id: str) -> Finding:
        if (contract := self._tools.contract(supplier_id)) is None:
            return self._no_contract("exit", supplier_id)
        terms, name = self._tools.terms(contract.id), self._tools.name(supplier_id)
        term = terms[Term.EARLY_EXIT]
        if problem := self._unusable("exit", supplier_id, term, "una cláusula de salida anticipada"):
            return problem
        where, kind = f"(cláusula {term.clause}, página {term.page})", term.value["penalty"]
        clauses, figures = [_ref(term)], []
        if kind == "none":
            return self._finding("exit", supplier_id, f"Se puede salir antes de tiempo del contrato de {name} sin penalización {where}.",
                                 verdict=Verdict.ALLOWED, clauses=clauses)
        amount = Decimal(str(term.value["amount"]))
        yearly, expiry = self._tools.annual_value(contract.id), self._tools.expiry(contract.id)
        if kind == "months":
            text = f"Se puede salir antes de tiempo del contrato de {name} pagando {money.number(amount)} meses de cuota {where}."
            cost = yearly and yearly[0] / 12 * amount
        else:
            text = f"Se puede salir antes de tiempo del contrato de {name} pagando el {money.percent(amount)} de las cuotas que quedan {where}."
            left = max((expiry - self._today).days, 0) if expiry else None
            cost = yearly and left is not None and yearly[0] * left / 365 * amount / 100
        if yearly and cost:
            cost = money.cents(Decimal(cost))
            sources = [_where(term), _where(terms[Term.ANNUAL_VALUE])] + ([_where(terms[Term.EXPIRY])] if kind != "months" else [])
            figures.append(Figure(label="Penalización estimada", value=cost, unit=yearly[1],
                                  text=f"{money.number(cost)} {yearly[1]}", sources=sources))
            clauses.append(_ref(terms[Term.ANNUAL_VALUE]))
            text += f" Hoy serían unos {money.number(cost)} {yearly[1]}, calculados sobre el valor anual estimado."
        return self._finding("exit", supplier_id, text, verdict=Verdict.ALLOWED, clauses=clauses, figures=figures)

    def clause(self, supplier_id: str, situation: str) -> Finding:
        """Una situación que no cubren las consultas fijas."""
        if (contract := self._tools.contract(supplier_id)) is None:
            return self._no_contract("clause", supplier_id)
        name, clauses = self._tools.name(supplier_id), {c.number: c for c in self._tools.clauses(contract.id)}
        text = "\n\n".join(f"{c.number}. {c.title}\n{c.text}" for c in clauses.values())
        silent = self._finding("clause", supplier_id, f"El contrato de {name} ({contract.id}) no dice nada que resuelva eso.",
                               verdict=Verdict.NO_CLAUSE, missing=["una cláusula que lo trate"])
        try:
            reply = ask_json(ROLE, _INSTRUCTIONS, f"SITUACIÓN: {situation}\n\nCONTRATO:\n{text}", _Reply)
        except AgentError:
            return self._finding("clause", supplier_id, f"No he podido consultar ahora las cláusulas del contrato de {name}.",
                                 verdict=Verdict.UNCLEAR, missing=["lectura de las cláusulas"])
        found = clauses.get(reply.clause or 0)
        if not (reply.covered and reply.answer and reply.quote and found) or len(reply.quote) < 10:
            return silent
        if not is_quoted(reply.quote, found.text) or not _numbers(reply.answer) <= _numbers(found.text) or find_leak(reply.answer):
            return silent
        ref = ClauseRef(contract_id=contract.id, clause=found.number, page=found.page, quote=reply.quote)
        return self._finding("clause", supplier_id, f"{reply.answer} (cláusula {found.number}, página {found.page})", clauses=[ref])
