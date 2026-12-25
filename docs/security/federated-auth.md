# Entrar con LinkedIn

Un candidato puede entrar con LinkedIn **solo si antes lo vinculó desde su perfil**. LinkedIn nunca crea una cuenta. El personal de Nexova no lo usa.

## Los dos flujos

Comparten la ida y la vuelta a LinkedIn, pero no la lógica.

```mermaid
sequenceDiagram
  participant P as Portal
  participant A as API
  participant L as LinkedIn
  Note over P,L: Vincular (con sesión, desde el perfil)
  P->>A: POST /candidates/me/linkedin/start (JWT)
  A-->>P: URL + state, atado a esta persona
  P->>L: autoriza
  L-->>P: code + state
  P->>A: POST /candidates/me/linkedin/callback (JWT)
  A->>L: code → identidad
  A-->>P: vinculado, o 409 si ya es de otra cuenta
```

```mermaid
sequenceDiagram
  participant P as Portal
  participant A as API
  participant L as LinkedIn
  Note over P,L: Entrar (sin sesión)
  P->>A: POST /candidates/login/linkedin/start
  A-->>P: URL + state
  P->>L: autoriza
  L-->>P: code + state
  P->>A: POST /candidates/login/linkedin/callback
  A->>L: code → identidad
  alt ya vinculado
    A-->>P: sesión normal
  else sin vincular
    A-->>P: 403 "Regístrate primero". No se crea nada
  end
```

## Decisiones

- **El email no basta.** Aunque LinkedIn devuelva el email de un candidato, sin vínculo no entra. Si bastara, quien controlase ese email en LinkedIn entraría en su cuenta.
- **`state`**: aleatorio, de un solo uso, caduca a los 10 minutos y solo vale para el flujo y la persona que lo pidieron. El navegador también comprueba que es el suyo.
- **`redirect_uri`**: una sola permitida. Se comprueba antes de hablar con LinkedIn.
- **No se guarda ningún token de LinkedIn**, solo los cinco campos del BRIEFING.
- **La sesión es la misma** que con contraseña: caduca igual, y cambiar la contraseña la cierra.
- **Desvincular** pide confirmación, y no se puede si LinkedIn es la única forma de entrar.
- **Cuentas separadas.** Un candidato lleva `audience = candidate`, no tiene rol y recibe 403 en todo el backoffice, también en el agente y el chat.

Los cuatro eventos del BRIEFING van al registro de auditoría.

## Activarlo

1. En [LinkedIn Developers](https://www.linkedin.com/developers/apps), crea una app y añade el producto *Sign In with LinkedIn using OpenID Connect*.
2. En *Auth*, autoriza esta URL: `http://localhost:3001/auth/callback/linkedin`.
3. Copia el *Client ID* y el *Client Secret* en `services/api/.env`.

Sin las claves, el portal funciona con email y contraseña, y el botón de LinkedIn avisa de que no está disponible.

> El BRIEFING pone el puerto 3000 en `OAUTH_REDIRECT_URI`. Ese puerto es del tracker, una herramienta interna y protegida, así que el portal está en el backoffice (3001), en `/candidatos`. Se cambia en `.env`.

## Probarlo

```bash
cd services/api
uv run seed-candidates                   # Alex, vinculado; Jordan, sin vincular
uv run pytest tests/test_federated.py -v
```

Las pruebas usan un LinkedIn simulado. **No se ha probado contra el real**: hacen falta las claves de la app.
