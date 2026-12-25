"use client";

import { useEffect, useRef, useState, type FormEvent } from "react";

import { errorMessage } from "@/lib/account";
import {
  EMPTY_CHAT,
  MESSAGE_MAX,
  applyEvent,
  connectChat,
  createChatSession,
  type ChatConnection,
  type ChatMessage,
  type ChatState,
} from "@/lib/chat";
import type { ConnectionStatus } from "@/lib/sse";

// La conversación abierta sobrevive a una recarga de la página
const SESSION_KEY = "nexova_chat_session";

function storedSession(): string | null {
  try {
    return window.sessionStorage.getItem(SESSION_KEY);
  } catch {
    return null;
  }
}

function storeSession(id: string | null) {
  try {
    if (id) window.sessionStorage.setItem(SESSION_KEY, id);
    else window.sessionStorage.removeItem(SESSION_KEY);
  } catch {
    // Sin almacenamiento la conversación solo dura lo que la página
  }
}

const button =
  "rounded-md px-4 py-2 font-semibold focus:ring-2 focus:ring-[#ECA400] focus:outline-hidden disabled:opacity-60";
const primary = `${button} bg-[#001D4A] text-white hover:bg-[#27476E]`;
const secondary = `${button} border border-[#001D4A] text-[#001D4A] hover:bg-slate-100`;
const input =
  "w-full rounded-md border border-slate-300 bg-white px-3 py-2 text-slate-900 focus:ring-2 focus:ring-[#ECA400] focus:outline-hidden disabled:bg-slate-100";

export function SupportChat() {
  // undefined: aún no se ha mirado sessionStorage (no existe en el servidor)
  const [sessionId, setSessionId] = useState<string | null | undefined>(undefined);

  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect -- solo existe en el navegador
    setSessionId(storedSession());
  }, []);

  function change(id: string | null) {
    storeSession(id);
    setSessionId(id);
  }

  if (sessionId === undefined) return null;
  return sessionId ? (
    <Conversation key={sessionId} sessionId={sessionId} onLeave={() => change(null)} />
  ) : (
    <StartChat onStart={change} />
  );
}

function StartChat({ onStart }: { onStart: (id: string) => void }) {
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);

  async function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const clientId = String(new FormData(event.currentTarget).get("client_id")).trim();
    if (!clientId) return;
    setLoading(true);
    setError("");
    try {
      onStart(await createChatSession(clientId));
    } catch (e) {
      setError(errorMessage(e));
      setLoading(false);
    }
  }

  return (
    <form onSubmit={onSubmit} className="space-y-3 rounded-lg border border-slate-200 bg-white p-5 shadow-sm">
      <label className="block text-sm font-medium text-slate-800">
        Empresa cliente
        <input name="client_id" required maxLength={100} className={`${input} mt-1`} />
      </label>
      <button type="submit" disabled={loading} className={primary}>
        {loading ? "Abriendo…" : "Empezar conversación"}
      </button>
      {error && <p role="alert" className="text-red-800">{error}</p>}
    </form>
  );
}

function Conversation({ sessionId, onLeave }: { sessionId: string; onLeave: () => void }) {
  const [chat, setChat] = useState<ChatState>(EMPTY_CHAT);
  const [status, setStatus] = useState<ConnectionStatus>("connecting");
  const [draft, setDraft] = useState("");
  const [error, setError] = useState("");
  const connection = useRef<ChatConnection>(null);
  const log = useRef<HTMLDivElement>(null);
  const leave = useRef(onLeave);

  useEffect(() => {
    const current = connectChat(sessionId, {
      onStatus: setStatus,
      onNotFound: () => leave.current(),
      onEvent: (event) => {
        if (event.event === "error") setError(event.data.message);
        else setChat((state) => applyEvent(state, event));
      },
    });
    connection.current = current;
    return () => current.close();
  }, [sessionId]);

  useEffect(() => {
    log.current?.scrollTo({ top: log.current.scrollHeight });
  }, [chat]);

  const open = status === "open";
  const last = chat.messages.at(-1);
  const waiting = chat.answering && last?.role === "user";

  function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const text = draft.trim();
    if (!text || !open) return;
    setError("");
    // Escribir mientras responde es interrumpir: aborta la respuesta y pregunta esto
    if (chat.answering) connection.current?.interrupt(text);
    else connection.current?.sendMessage(text);
    setDraft("");
  }

  return (
    <div className="flex h-[70vh] flex-col rounded-lg border border-slate-200 bg-white shadow-sm">
      <div className="flex items-center justify-between gap-3 border-b border-slate-200 px-4 py-2 text-sm text-slate-600">
        <p role="status">
          {open ? "Conectado" : status === "connecting" ? "Conectando…" : "Sin conexión. Reconectando…"}
        </p>
        <button type="button" onClick={onLeave} className="rounded-sm font-medium text-[#006992] underline focus:ring-2 focus:ring-[#ECA400] focus:outline-hidden">
          Nueva conversación
        </button>
      </div>

      <div ref={log} role="log" aria-busy={chat.answering} aria-label="Conversación" tabIndex={0} className="flex-1 space-y-3 overflow-y-auto p-4 focus:ring-2 focus:ring-[#ECA400] focus:outline-hidden">
        {chat.messages.length === 0 && open && (
          <p className="text-slate-600">
            Pregunta por un ticket, por el stock o por los servicios de Nexova.
          </p>
        )}
        {chat.messages
          // La respuesta sin texto todavía se muestra como «Escribiendo…»
          .filter((m) => m.text)
          .map((m) => <Bubble key={m.message_id} message={m} />)}
        {(waiting || (chat.answering && !last?.text)) && (
          <p className="text-sm text-slate-600">Escribiendo…</p>
        )}
      </div>

      <form onSubmit={onSubmit} className="border-t border-slate-200 p-4">
        {error && <p role="alert" className="mb-2 text-red-800">{error}</p>}
        <label htmlFor="chat-message" className="sr-only">
          Mensaje
        </label>
        <div className="flex flex-wrap gap-2 sm:flex-nowrap">
          <input
            id="chat-message"
            value={draft}
            onChange={(e) => setDraft(e.target.value)}
            maxLength={MESSAGE_MAX}
            autoComplete="off"
            placeholder={chat.answering ? "Escribe para interrumpir y preguntar otra cosa" : "Escribe tu pregunta"}
            className={input}
          />
          {chat.answering && (
            <button type="button" disabled={!open} onClick={() => connection.current?.interrupt()} className={secondary}>
              Detener
            </button>
          )}
          <button type="submit" disabled={!open || !draft.trim()} className={primary}>
            {chat.answering ? "Interrumpir" : "Enviar"}
          </button>
        </div>
      </form>
    </div>
  );
}

function Bubble({ message }: { message: ChatMessage }) {
  const mine = message.role === "user";
  return (
    <div className={mine ? "flex justify-end" : "flex"}>
      <div
        className={`max-w-[85%] rounded-lg px-4 py-2 whitespace-pre-line ${
          mine ? "bg-[#001D4A] text-white" : "bg-slate-100 text-slate-900"
        }`}
      >
        <span className="sr-only">{mine ? "Tú: " : "Agente: "}</span>
        {message.text}
        {message.status === "interrupted" && (
          <p className="mt-1 text-sm font-medium text-amber-900">Respuesta interrumpida</p>
        )}
      </div>
    </div>
  );
}
