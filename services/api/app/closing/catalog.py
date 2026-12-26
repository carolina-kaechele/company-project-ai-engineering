"""Partidas, umbral, calendario y destinatarios del BRIEFING de financial-close."""
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

RELEVANT = Decimal(5)  # % igual o superior, a favor o en contra
SPAIN, USA = "España", "Estados Unidos"
CURRENCY = {SPAIN: "EUR", USA: "USD"}
INCOME = "ingresos"
MAX_STEPS = 3  # pasos del agente por desviación


@dataclass(frozen=True)
class Line:
    """Una partida del informe. `key` es la que llevan el libro y el presupuesto."""
    country: str
    business_line: str
    category: str
    name: str
    # Indicadores de operations.csv que la explican: (cantidad, precio)
    drivers: tuple[str, str] | None = None

    @property
    def key(self) -> str:
        return f"{self.country}/{self.business_line}/{self.category}"

    @property
    def is_income(self) -> bool:
        return self.category == INCOME

    @property
    def currency(self) -> str:
        return CURRENCY[self.country]


LINES = (
    Line(SPAIN, "seleccion", INCOME, "Selección de talento", ("procesos_cerrados", "honorario_medio")),
    Line(USA, "soporte", INCOME, "Soporte externalizado", ("horas_facturadas", "tarifa_hora")),
    Line(SPAIN, "formacion", INCOME, "Formación corporativa", ("dias_impartidos", "ingreso_medio_dia")),
    Line(SPAIN, "seleccion", "plataforma_busqueda", "Plataforma de búsqueda (JobReach Pro)"),
    Line(SPAIN, "seleccion", "evaluacion_psicometrica", "Evaluación psicométrica (AssessPro)"),
    Line(SPAIN, "formacion", "salas_formacion", "Salas de formación (Espacios Turia)"),
    Line(SPAIN, "general", "nomina", "Nómina"),
    Line(SPAIN, "general", "alquiler", "Alquiler de oficinas"),
    Line(SPAIN, "general", "marketing", "Marketing"),
    Line(SPAIN, "general", "viajes", "Viajes y desplazamientos"),
    Line(USA, "soporte", "telefonia", "Telefonía de soporte (VoxCloud Contact)"),
    Line(USA, "general", "nomina", "Nómina"),
    Line(USA, "general", "alquiler", "Alquiler de oficinas"),
)
BY_KEY = {line.key: line for line in LINES}

METRIC_NAMES = {
    "procesos_cerrados": "procesos cerrados", "honorario_medio": "honorario medio por proceso",
    "horas_facturadas": "horas facturadas", "tarifa_hora": "tarifa por hora",
    "dias_impartidos": "días de formación impartidos", "ingreso_medio_dia": "ingreso medio por día",
}

_MADRID = ZoneInfo("Europe/Madrid")


def previous_month(day: date) -> str:
    return f"{day.replace(day=1) - timedelta(days=1):%Y-%m}"


def due_at(month: str) -> datetime:
    """Tercer día hábil del mes siguiente, a las 06:00 de Valencia. No descuenta festivos."""
    year, number = map(int, month.split("-"))
    day = date(year + number // 12, number % 12 + 1, 1)
    working = 0
    while True:
        working += day.weekday() < 5
        if working == 3:
            return datetime.combine(day, time(6, 0), tzinfo=_MADRID)
        day += timedelta(days=1)


_MONTHS = "enero febrero marzo abril mayo junio julio agosto septiembre octubre noviembre diciembre".split()


def month_name(month: str) -> str:
    year, number = month.split("-")
    return f"{_MONTHS[int(number) - 1]} de {year}"
