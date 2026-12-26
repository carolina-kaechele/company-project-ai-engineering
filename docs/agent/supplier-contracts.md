# Precios y contratos de proveedores

Avisa cuando un proveedor sube el precio, dice si su contrato lo permite y cuánto cuesta, y prepara el resumen para renegociar. Nada llega a un proveedor sin firma.

```mermaid
flowchart LR
  Q[Pregunta] --> S{Supervisor}
  S -->|Task| P[Especialista de precios<br/>histórico y comparativas]
  S -->|Task| C[Especialista de contratos<br/>términos y cláusulas]
  P -->|Finding| S
  C -->|Finding| S
  S -->|basta, o límite| R[Respuesta con sus fuentes]
  M[Revisión cada 10 minutos] --> S
  R -.-> B[Borrador] --> H[/Javier Almeida, y Laura Mendoza<br/>si pasa de 150.000 EUR/]
```

| Qué | Dónde |
|---|---|
| Umbrales y límites | `services/api/app/contracts/catalog.py` |
| Entrada de CSV y PDF | `ingest.py` |
| Especialistas | `prices.py`, `legal.py` |
| Supervisor, revisión de subidas y resumen | `supervisor.py` |
| Alertas y mensajes | `service.py` |
| Cuentas | `services/api/app/money.py` |
| Pantalla | `/contratos` |

## Por qué varios agentes

Son dos oficios con fuentes distintas: uno mira filas de precios, otro lee cláusulas. Pero las preguntas que importan ("¿esta subida está permitida?") necesitan a los dos. Separados, cada uno ve solo lo suyo y no puede equivocarse con lo del otro. El coste es tener que acordar qué se pasan y poner un límite de consultas.

En las [incorporaciones](./onboarding.md) se eligió lo contrario, porque ahí hay una sola cosa que hacer en cada momento.

## Lo que se pasan

**Entra `Task`:** `action`, `supplier_id` y, si hace falta, `percent` (la subida que se plantea) o `situation` (una duda abierta sobre el contrato).

| Especialista | Acciones | Qué puede leer |
|---|---|---|
| Precios | `history`, `increase`, `impact`, `compare` | Proveedores e histórico |
| Contratos | `increase`, `deadlines`, `exit`, `clause` | Términos y cláusulas |

**Sale `Finding`:** `text`, `verdict`, `figures` (cada cifra con sus filas o cláusulas), `clauses` (contrato, cláusula, página y cita) y `missing`, lo que no consta.

El supervisor no ve ni el histórico ni los contratos. Hace **6 consultas como máximo**, en 3 rondas, y nunca repite una.

## Qué hace el modelo y qué no

| Modelo | Código |
|---|---|
| Extraer los términos de un PDF | Comprobar cada uno contra su cita |
| Elegir a qué especialista preguntar | Todas las cuentas |
| Buscar la cláusula de una duda abierta | Decidir si una subida está permitida |
| Una frase de conclusión, si hay varias respuestas | Rechazarla si trae una cifra nueva |

Las alertas y el resumen para renegociar **no usan el modelo**.

## Lectura de los contratos

1. El PDF se parte en cláusulas numeradas, cada una con su página.
2. La que lleva una cuenta, un correo, un teléfono o una persona de contacto **se descarta ahí**: ni se guarda ni la ve el modelo.
3. El modelo extrae vencimiento, preaviso, revisión de precio, salida y valor anual, con la frase literal.
4. Si la frase no está en esa cláusula, o una cifra o fecha no está en la frase, el término queda **dudoso** y no se decide nada con él.
5. Lo que el contrato no trata queda como que no está.

## Reglas

| Aviso | Cuándo |
|---|---|
| Subida | Más del 3 % frente al mes anterior, **o cualquiera que el contrato no permita** |
| Vencimiento | 90 y 30 días antes. Al cargar un contrato que ya está dentro, solo el más cercano |
| Preaviso | 15 días antes de la fecha límite |

VoxCloud tiene dos límites: el IPC de Estados Unidos (2,9 %) y un máximo del 4 %. Cuenta el menor.

## Mensajes a proveedores

- Los firma Javier Almeida. Si el contrato vale más de 150.000 EUR al año, también Laura Mendoza. **Si el valor no consta, también.**
- Son esas dos personas, por su correo (`OPERATIONS_APPROVER_EMAIL` y `CEO_EMAIL`), no cualquiera con su rol.
- **La aplicación no envía nada.** Cuando está firmado, se copia. Tampoco guarda a quién escribir.
- Lo que hable de candidatos o clientes se quita, y se avisa de que se ha quitado. El filtro mira esas palabras y los nombres de clientes de las RFP: a uno que no conozca y que nadie llame "cliente" no lo reconoce. Por eso lo lee una persona antes.

## Probarlo

```bash
cd services/api
uv run seed-contracts --offline   # genera los CSV y los cuatro PDF, y los carga
uv run pytest tests/test_supplier_contracts.py -v
```

Sin `--offline`, el modelo real lee los contratos.

## Pendiente

- **No se ha probado con el modelo real.** Si extrae mal un término se marca como dudoso, pero hay que ver cuántas veces pasa.
- El histórico y los contratos se cargan con un comando. No hay pantalla para subirlos.
- Un PDF escaneado, o sin cláusulas numeradas, se rechaza.
