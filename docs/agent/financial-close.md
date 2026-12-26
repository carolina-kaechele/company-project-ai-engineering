# Cierre financiero mensual

El tercer día hábil a las 06:00 de Valencia, el agente prepara el cierre del mes anterior: real frente a presupuesto, qué se ha desviado y por qué puede ser. Lo revisa Tom Reeves y solo entonces llega a la dirección.

```mermaid
flowchart LR
  F[ledger.csv<br/>budget.csv<br/>operations.csv] --> I[Entrada: lo que no cuadra se marca]
  I --> C[calculate] --> V[investigate<br/>una vez por desviación] --> A[assemble]
  A --> T[/Tom Reeves/]
  T -->|rechaza, con comentarios| C
  T -->|aprueba| D[8 destinatarios]
```

| Qué | Dónde |
|---|---|
| Partidas, umbral, calendario | `services/api/app/closing/catalog.py` |
| Entrada de los CSV | `ingest.py` |
| Herramientas de cálculo | `calc.py`, `services/api/app/money.py` |
| Agente | `agent.py` |
| Informe en Markdown | `render.py` |
| Programación, revisión y envío | `service.py` |
| Pantalla | `/cierre` |

## Estructura del informe

1. Resumen, cinco líneas como máximo.
2. Resultado consolidado en EUR.
3. Ingresos por línea de negocio, en su moneda y en EUR.
4. Gastos por país, en su moneda.
5. Desviaciones del 5 % o más, cada una con su hipótesis y las cifras que la sostienen.
6. Datos faltantes o dudosos.
7. Trazabilidad: los `entry_id` de cada cifra.

## Herramientas

| Herramienta | Qué calcula |
|---|---|
| `line_results` | Real, presupuesto, desviación absoluta y en %, y si es relevante |
| `totals` | Consolidado en EUR a 0,92 |
| `operations` | Indicadores de una línea: cantidad y precio, previstos y reales |
| `unit_prices` | Precio y cantidad facturados por un proveedor, y a qué precio equivale el presupuesto |
| `entries_by_size` | Los registros más grandes de una partida |

Las dos primeras se ejecutan siempre. Las otras tres las elige el modelo para cada desviación, con **3 pasos como máximo**.

**El modelo no calcula.** Si su hipótesis trae una cifra que no le ha dado una herramienta, o nombra a un cliente, se descarta y el informe dice que no hay explicación. Las cifras no dependen de él: cada informe guarda su huella, y dos cierres de los mismos datos dan la misma.

## Lo que falta

- **Una partida sin registros no es cero.** Pone "Sin registros", no tiene desviación y sale de los dos lados del consolidado: contarla como cero parecería un ahorro.
- **Un registro dudoso no se suma** y se dice por qué: sin importe, con el signo o la moneda cambiados, de otro mes, repetido, sin documento, o con un precio por cantidad que no da el importe.
- **Sin un presupuesto completo no se carga nada:** no habría con qué comparar.
- **Si el día del cierre no hay datos,** avisa a Tom una vez y lo hace cuando llegan.

## Revisión y envío

Tom es una persona concreta (`CLOSE_REVIEWER_EMAIL`), no un rol: ni un administrador ni la CEO pueden aprobar por él. Los destinatarios (`CLOSE_RECIPIENTS`) no ven nada hasta entonces.

Al rechazar, sus comentarios sirven para **volver a redactar las explicaciones**. Las cifras no cambian: para eso hay que corregir los datos y cargarlos otra vez.

Si un envío falla, se repite solo para quien falta.

## Datos sensibles

- La descripción de los registros **no se guarda**. De un ingreso no queda nada; de un proveedor, solo precio y cantidad.
- Los nombres de clientes se leen del archivo original solo para comprobar que no salen en el informe.
- Si Tom nombra a un cliente en su comentario, esa frase no llega al modelo. El informe dice que hay un cliente relevante y remite a él.
- El agente abre la base de datos **en solo lectura**: una escritura falla en la propia base de datos.

Los CSV originales, con nombres de clientes, quedan en `services/api/data/closing/`, fuera de git.

## Probarlo

```bash
cd services/api
uv run seed-close --now --offline   # genera los CSV, los carga e imprime el informe
uv run pytest tests/test_financial_close.py -v
```

Sin `--now`, el informe lo hace la API sola si ya ha pasado el tercer día hábil.

## Pendiente

- **Las hipótesis no se han probado con el modelo real.** Sin modelo, el informe sale igual, sin ellas.
- El tercer día hábil no descuenta festivos.
- Los datos se cargan con un comando. No hay pantalla para subirlos.
- El nombre de un cliente se busca tal y como está en el libro, o por su última palabra. Una abreviatura se escaparía: por eso lo revisa una persona.
