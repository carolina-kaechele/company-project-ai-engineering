// Portal de candidatos: cuenta, sesión y LinkedIn (services/api /candidates).
// Tiene su propio token: la sesión de un candidato y la del backoffice no se mezclan.
import { ApiError } from "@/lib/account";
import { API_URL, failedRequestStatus, statusErrorMessage } from "@/lib/api";

const TOKEN_KEY = "nexova_candidate_token";
const OAUTH_KEY = "nexova_oauth";

export interface CandidateMe {
  email: string;
  name: string | null;
  has_password: boolean;
  linked_providers: { provider: string; email_at_link_time: string; linked_at: string }[];
}

export function candidateToken(): string | null {
  try {
    return window.localStorage.getItem(TOKEN_KEY);
  } catch {
    return null;
  }
}

export function setCandidateToken(token: string | null): void {
  try {
    if (token) window.localStorage.setItem(TOKEN_KEY, token);
    else window.localStorage.removeItem(TOKEN_KEY);
  } catch {
    // Sin almacenamiento, la sesión no persiste
  }
}

// Textos propios para los errores con código; el resto, según el status
const MESSAGES: Record<string, string> = {
  not_created: "No se ha podido crear la cuenta con esos datos. Si ya tienes una, entra con ella.",
  linkedin_not_linked:
    "Esa cuenta de LinkedIn no está vinculada a ningún candidato. Regístrate primero y vincúlala desde tu perfil.",
  linkedin_unavailable: "LinkedIn no está disponible ahora mismo. Entra con tu email.",
  linkedin_failed: "LinkedIn no ha confirmado tu identidad. Vuelve a intentarlo.",
  already_linked: "Esa cuenta de LinkedIn ya está vinculada a otra persona, o tú ya tienes otra vinculada.",
  last_access_method: "LinkedIn es tu única forma de entrar. Crea antes una contraseña.",
  invalid_state: "El intento ha caducado o no es válido. Vuelve a empezar.",
  invalid_redirect_uri: "El intento ha caducado o no es válido. Vuelve a empezar.",
};

export class CandidateError extends ApiError {
  constructor(
    status: number,
    readonly code?: string,
  ) {
    super((code && MESSAGES[code]) || statusErrorMessage(status), status);
  }
}

async function call<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers = new Headers(init.headers);
  const token = candidateToken();
  if (token) headers.set("Authorization", `Bearer ${token}`);
  let res: Response;
  try {
    res = await fetch(`${API_URL}/candidates${path}`, {
      ...init,
      headers,
      signal: AbortSignal.timeout(15_000),
    });
  } catch (e) {
    throw new CandidateError(failedRequestStatus(e));
  }
  const body = res.status === 204 ? undefined : await res.json().catch(() => undefined);
  if (!res.ok) throw new CandidateError(res.status, body?.code);
  return body as T;
}

const json = (data: object): RequestInit => ({
  method: "POST",
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify(data),
});

export const getCandidate = () => call<CandidateMe>("/me");
export const unlinkLinkedIn = () => call<void>("/me/linkedin", { method: "DELETE" });

export async function registerCandidate(data: { name: string; email: string; password: string }) {
  setCandidateToken((await call<{ access_token: string }>("/register", json(data))).access_token);
}

export async function loginCandidate(email: string, password: string) {
  const body = new URLSearchParams({ username: email, password });
  setCandidateToken((await call<{ access_token: string }>("/login", { method: "POST", body })).access_token);
}

// --- LinkedIn: dos flujos que solo comparten la ida y la vuelta ---

export type OAuthPurpose = "link" | "login";
const PATHS: Record<OAuthPurpose, string> = { link: "/me/linkedin", login: "/login/linkedin" };

export async function goToLinkedIn(purpose: OAuthPurpose): Promise<void> {
  const { authorization_url, state } = await call<{ authorization_url: string; state: string }>(
    `${PATHS[purpose]}/start`,
    { method: "POST" },
  );
  window.sessionStorage.setItem(OAUTH_KEY, JSON.stringify({ purpose, state }));
  window.location.assign(authorization_url);
}

// Termina el flujo que empezó en ESTA pestaña. El state tiene que ser el mismo: así nadie puede
// enviarte un enlace de vuelta que te meta en su sesión o vincule su LinkedIn a tu cuenta
export async function finishLinkedIn(params: URLSearchParams): Promise<OAuthPurpose> {
  const stored = window.sessionStorage.getItem(OAUTH_KEY);
  window.sessionStorage.removeItem(OAUTH_KEY);
  const { purpose, state } = (stored ? JSON.parse(stored) : {}) as { purpose?: OAuthPurpose; state?: string };
  const code = params.get("code");
  if (!purpose || !state || params.get("state") !== state) throw new CandidateError(400, "invalid_state");
  // Sin code: la persona ha cancelado en LinkedIn
  if (!code) throw new CandidateError(502, "linkedin_failed");
  const redirect_uri = window.location.origin + window.location.pathname;
  const result = await call<{ access_token?: string }>(
    `${PATHS[purpose]}/callback`,
    json({ code, state, redirect_uri }),
  );
  if (purpose === "login") setCandidateToken(result.access_token ?? null);
  return purpose;
}
