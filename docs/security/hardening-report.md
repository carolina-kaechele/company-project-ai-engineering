# Endurecimiento de seguridad — Informe

Fecha: 25 de diciembre de 2026 · Rama: `feature/security-hardening` · Para: CTO

**Resultado:** cuatro vulnerabilidades nuevas, todas corregidas y con prueba de antes y después. Ningún secreto en el código ni en el historial. Rotar la clave de sesión ya no cierra ninguna sesión.

Continúa la [auditoría OWASP](./owasp-top10-report.md); aquí solo está lo que aquella no corrigió. Alcance: `services/api` y lo que lo usa.

## Dónde está el riesgo

| Superficie | Por qué importa |
|---|---|
| `POST /auth/login`, `/candidates/login`, `/auth/forgot-password`, `/auth/reset-password`, `/candidates/register`, LinkedIn | Abiertas a cualquiera |
| `PUT /users/{id}`, `/auth/change-password` | Cambian con qué se entra en una cuenta |
| `POST /api/incidents/analyze` | Acepta archivos de 50 MB |
| Bajas de usuarios y proveedores, roles y departamentos | No se pueden deshacer, o dan acceso |
| `/agent`, `/knowledge`, `/chat` | Cada llamada cuesta dinero |

No hay pagos.

## Vulnerabilidades

| | Qué pasaba | Qué podía hacer un atacante | Corrección |
|---|---|---|---|
| **H1** · Alta | Sin límite de intentos en los dos logins | Probar contraseñas hasta acertar, o una muy común en todas las cuentas | 5 fallos por cuenta y 30 en total cada 15 min, desde el mismo origen. Acertar no gasta intentos |
| **H2** · Media | Sin límite en `/auth/forgot-password` | Llenar el buzón de otra persona, gastar la cuota de Resend y anularle cada enlace antes de usarlo | 3 por email y 10 en total cada hora, desde el mismo origen. Es igual si el email no existe |
| **H3** · Alta | `PUT /users/{id}` cambiaba tu contraseña o tu email solo con el token | Convertir una sesión robada de 30 min en la cuenta entera, y dejar fuera a su dueño | Pide la contraseña actual, con 5 intentos cada 15 min. También anula los enlaces de recuperación pendientes |
| **H4** · Alta | El cuerpo se cargaba en memoria antes de mirar la sesión, y el CSV se analizaba en el hilo que atiende a todos | Sin cuenta: gastar toda la memoria con unas pocas peticiones. Con cuenta: parar la API para los demás | Tope de 1 MB (51 MB para el CSV) antes de leer, y análisis en otro hilo |

### Reproducirlo

Cada ataque es un test de [`test_hardening.py`](../../services/api/tests/test_hardening.py), con la petición exacta:

```bash
cd services/api && uv run pytest tests/test_hardening.py -v
```

[Antes: 16 fallan](./evidence/hardening-app-antes.txt) · [Después: 18 pasan](./evidence/hardening-app-despues.txt)

H4, medido contra una API en marcha con [`security_probe.py`](../../scripts/security_probe.py) ([salida](./evidence/hardening-app-memoria.txt)):

| | Antes | Después |
|---|---|---|
| Un desconocido envía 200 MB | La API sube 363 MB de memoria | 413, no sube |
| Peor espera de otra persona mientras se analiza un CSV de 44 MB | 1,53 s | 0,19 s |

## Límites

Todos responden **429** con `Retry-After` en segundos, y el panel lo explica.

| Qué | Límite | Por |
|---|---|---|
| Login | 5 fallos por cuenta y 30 en total / 15 min | Origen |
| Recuperar contraseña | 3 por email y 10 en total / hora | Origen |
| Comprobar la contraseña actual | 5 fallos / 15 min | Usuario |
| Registro de candidatos | 10 / hora | Origen |
| Login con LinkedIn | 20 / min | Origen |
| Cualquier escritura del backoffice | 60 / min | Usuario |
| Preguntas a un modelo | 20 / min | Usuario |

Se cuenta por **origen y cuenta**, no solo por cuenta: si no, cualquiera dejaría fuera a otra persona fallando en su nombre.

## OWASP Top 10 (2025)

| Categoría | Aquí |
|---|---|
| A01 Control de acceso | ✅ H3. Roles y departamentos, en su proyecto |
| A02 Configuración incorrecta | 🟡 `/docs` es público: enseña los endpoints, no datos. Contenedores como root y HTTP sin TLS, pendientes |
| A03 Cadena de suministro | 🟡 `python-jose` y `ecdsa` tienen avisos sin versión corregida, no explotables con HS256. Pasar a PyJWT |
| A04 Criptografía | ✅ Clave de sesión rotable. bcrypt; los tokens de recuperación se guardan como hash |
| A05 Inyección | 🟢 Consultas con parámetros y entradas validadas. La de prompts, en el [informe NIST](./nist-report.md) |
| A06 Diseño inseguro | ✅ H2 y H4 |
| A07 Autenticación | ✅ H1 y H3. 🟡 Sin segundo factor |
| A08 Integridad | 🟢 Dependencias fijadas; el registro de auditoría detecta cambios |
| A09 Registro y alertas | 🟡 Los logins fallidos quedan en el registro, pero nadie recibe un aviso |
| A10 Condiciones excepcionales | ✅ H4. 🟢 Los errores 500 no dan detalles |

## Secretos

- **Historial:** `gitleaks` sobre los 205 commits de todas las ramas, sin hallazgos.
- **Código actual:** sin hallazgos. Lo único que detecta es la sesión temporal de los tests e2e, que está en `.gitignore`.
- **Rotación:** [procedimiento](./secret-rotation.md).

```bash
gitleaks git . --log-opts="--all" --redact
```

## Pendiente

- **Ataques desde muchas IP a la vez:** estos límites van por origen. Hace falta un WAF o un segundo factor.
- **Varios procesos:** los límites están en memoria, así que cada worker tendría los suyos, y se borran al reiniciar. Con más de uno, pasarlos a Redis.
- **Detrás de un proxy:** hay que arrancar uvicorn con `--forwarded-allow-ips` y la IP del proxy. Si no, todos parecerían el mismo origen y se bloquearían entre sí.
- **Registro de candidatos:** el 409 deja saber si un email ya tiene cuenta. Se evita confirmando el email.

## Lo que cambia al actualizar

`PUT /users/{id}` exige `current_password` si cambias **tu propio** email o contraseña. El panel no lo usa, así que no cambia nada en él. Un admin sigue pudiendo cambiar los de otra persona sin saberla.
