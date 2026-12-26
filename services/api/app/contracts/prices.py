"""Especialista de precios. Ve proveedores e histórico, y nada más: ni contratos ni clientes.

Todo lo que dice lo calcula este código. Cada cifra lleva las filas de las que sale.
"""
from decimal import Decimal

from sqlmodel import Session, col, select

from app import money
from app.contract_models import Figure, Finding, PricedSupplier, PriceRecord
from app.contracts.catalog import FX_SOURCE, INCREASE_THRESHOLD


def price_text(amount: Decimal, currency: str) -> str:
    return f"{money.number(amount)} {currency}"


class PriceTools:
    def __init__(self, session: Session):
        self._session = session

    def supplier(self, supplier_id: str) -> PricedSupplier:
        return self._session.get_one(PricedSupplier, supplier_id)

    def records(self, supplier_id: str) -> list[PriceRecord]:
        return list(self._session.exec(
            select(PriceRecord).where(PriceRecord.supplier_id == supplier_id).order_by(col(PriceRecord.month))
        ))

    def change(self, supplier_id: str) -> tuple[PriceRecord, PriceRecord, Decimal] | None:
        """(mes anterior, último mes, variación en %). None si no hay dos meses seguidos."""
        records = self.records(supplier_id)
        if len(records) < 2 or _following(records[-2].month) != records[-1].month:
            return None
        before, after = records[-2:]
        return before, after, money.percent_change(before.unit_price, after.unit_price)

    def accumulated(self, supplier_id: str) -> Figure | None:
        """Variación de los últimos doce meses."""
        records = self.records(supplier_id)[-12:]
        if len(records) < 2:
            return None
        change = money.percent_change(records[0].unit_price, records[-1].unit_price)
        return Figure(
            label="Variación acumulada en el histórico", value=change, unit="%", text=money.percent(change, sign=True),
            sources=[records[0].source, records[-1].source],
        )


def _following(month: str) -> str:
    year, number = map(int, month.split("-"))
    return f"{year + number // 12}-{number % 12 + 1:02d}"


def _price(record: PriceRecord, label: str) -> Figure:
    return Figure(
        label=label, value=record.unit_price, unit=f"{record.currency}/{record.unit}",
        text=f"{price_text(record.unit_price, record.currency)} por {record.unit}", sources=[record.source],
    )


class PriceSpecialist:
    name = "especialista-precios"

    def __init__(self, tools: PriceTools):
        self._tools = tools

    def _finding(self, action: str, supplier_id: str, text: str, **extra) -> Finding:
        return Finding(agent="prices", action=f"prices.{action}", supplier_id=supplier_id, text=text, **extra)

    def history(self, supplier_id: str) -> Finding:
        records, name = self._tools.records(supplier_id), self._tools.supplier(supplier_id).name
        if not records:
            return self._finding("history", supplier_id, f"No hay histórico de precios de {name}.", missing=["histórico de precios"])
        accumulated = self._tools.accumulated(supplier_id)
        first, last = records[0], records[-1]
        text = f"{name}: {price_text(last.unit_price, last.currency)} por {last.unit} en {last.month}."
        if accumulated:
            text += f" Desde {first.month}, {accumulated.text}."
        return self._finding(
            "history", supplier_id, text,
            figures=[_price(r, r.month) for r in records] + ([accumulated] if accumulated else []),
        )

    def increase(self, supplier_id: str) -> Finding:
        name, change = self._tools.supplier(supplier_id).name, self._tools.change(supplier_id)
        if change is None:
            return self._finding("increase", supplier_id, f"No hay dos meses seguidos de {name} para comparar.",
                                 missing=["precio del mes anterior"])
        before, after, percent = change
        variation = Figure(label="Variación del último mes", value=percent, unit="%",
                           text=money.percent(percent, sign=True), sources=[before.source, after.source])
        if percent == 0:
            text = f"El precio de {name} no ha cambiado en {after.month}."
        else:
            verb = "ha subido" if percent > 0 else "ha bajado"
            text = (
                f"{name} {verb} un {money.percent(abs(percent))} en {after.month}: de "
                f"{price_text(before.unit_price, before.currency)} a {price_text(after.unit_price, after.currency)} por {after.unit}."
            )
            if 0 < percent <= INCREASE_THRESHOLD:
                text += f" No supera el umbral de aviso, que es el {money.percent(INCREASE_THRESHOLD)}."
        return self._finding("increase", supplier_id, text,
                             figures=[_price(before, "Precio anterior"), _price(after, "Precio actual"), variation])

    def impact(self, supplier_id: str) -> Finding:
        """Lo que cuesta al año la última subida, con el volumen de compra de ahora."""
        name, change = self._tools.supplier(supplier_id).name, self._tools.change(supplier_id)
        if change is None:
            return self._finding("impact", supplier_id, f"No se puede calcular el impacto: falta un mes del histórico de {name}.",
                                 missing=["precio del mes anterior"])
        before, after, _ = change
        if after.monthly_volume == 0:
            return self._finding("impact", supplier_id, f"A {name} no le compramos: solo hay una cotización.")
        yearly = money.cents((after.unit_price - before.unit_price) * after.monthly_volume * 12)
        figures = [
            Figure(label="Volumen mensual", value=Decimal(after.monthly_volume), unit=after.unit,
                   text=f"{money.number(Decimal(after.monthly_volume))} al mes", sources=[after.source]),
            Figure(label="Impacto anual", value=yearly, unit=after.currency, text=price_text(yearly, after.currency),
                   sources=[before.source, after.source]),
        ]
        text = (
            f"La última variación de {name} supone {price_text(yearly, after.currency)} al año: "
            f"{price_text(after.unit_price - before.unit_price, after.currency)} por {after.unit}, por "
            f"{money.number(Decimal(after.monthly_volume))} al mes, por 12 meses."
        )
        if after.currency != "EUR":
            in_eur = money.cents(money.to_eur(yearly, after.currency))
            figures.append(Figure(label="Impacto anual en euros", value=in_eur, unit="EUR", text=price_text(in_eur, "EUR"),
                                  sources=[before.source, after.source, FX_SOURCE]))
            text += f" En euros, {price_text(in_eur, 'EUR')}."
        return self._finding("impact", supplier_id, text, figures=figures)

    def compare(self, supplier_id: str) -> Finding:
        """Con los de su misma categoría y país."""
        supplier, own = self._tools.supplier(supplier_id), self._tools.records(supplier_id)
        others = self._tools._session.exec(select(PricedSupplier).where(
            PricedSupplier.category == supplier.category, PricedSupplier.country == supplier.country,
            PricedSupplier.id != supplier.id,
        ).order_by(col(PricedSupplier.id))).all()
        priced = [(other, records[-1]) for other in others if (records := self._tools.records(other.id))]
        if not own or not priced:
            return self._finding(
                "compare", supplier_id, f"No hay otro proveedor de {supplier.category.lower()} en {supplier.country} con precio.",
                missing=["alternativa en la misma categoría y país"],
            )
        current, figures, parts = own[-1], [_price(own[-1], supplier.name)], []
        for other, record in priced:
            gap = money.percent_change(current.unit_price, record.unit_price)
            yearly = money.cents((record.unit_price - current.unit_price) * current.monthly_volume * 12)
            figures += [
                _price(record, other.name),
                Figure(label=f"Diferencia de {other.name}", value=gap, unit="%", text=money.percent(gap, sign=True),
                       sources=[current.source, record.source]),
                Figure(label=f"Diferencia anual con {other.name}", value=yearly, unit=record.currency,
                       text=price_text(yearly, record.currency), sources=[current.source, record.source]),
            ]
            kind = "cotiza" if record.monthly_volume == 0 else "cobra"
            side = "menos" if gap < 0 else "más"
            parts.append(
                f"{other.name} {kind} {price_text(record.unit_price, record.currency)} por {record.unit}, un "
                f"{money.percent(abs(gap))} {side} que {supplier.name}. Con nuestro volumen son "
                f"{price_text(abs(yearly), record.currency)} {side} al año."
            )
        return self._finding("compare", supplier_id, " ".join(parts), figures=figures)
