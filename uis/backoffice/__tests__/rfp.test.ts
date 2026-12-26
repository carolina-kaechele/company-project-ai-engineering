/** @jest-environment node */
// lib/sse.ts y lib/rfp.ts contra un servidor HTTP real que corta la conexión.
import { createServer, type IncomingHttpHeaders, type Server, type ServerResponse } from "node:http";
import type { AddressInfo } from "node:net";

const replace = jest.fn();
const storage = new Map([["nexova_token", "jwt-de-prueba"]]);
Object.assign(globalThis, {
  window: {
    addEventListener: jest.fn(),
    removeEventListener: jest.fn(),
    location: { replace },
    localStorage: {
      getItem: (key: string) => storage.get(key) ?? null,
      removeItem: (key: string) => storage.delete(key),
    },
  },
});

const ticket = (n: number) => ({ ticket_id: `tkt_000${n}`, client_name: `Cliente ${n}`, status: "analyzing" });
const frame = (n: number) =>
  `id: ${n}\nevent: rfp_ticket_created\ndata: ${JSON.stringify(ticket(n))}\n\n`;

let server: Server;
let requests: IncomingHttpHeaders[];
let respond: (res: ServerResponse, attempt: number) => void;
let sse: typeof import("@/lib/sse");
let rfp: typeof import("@/lib/rfp");

beforeAll(async () => {
  server = createServer((req, res) => {
    requests.push(req.headers);
    respond(res, requests.length);
  });
  await new Promise<void>((resolve) => server.listen(0, "127.0.0.1", resolve));
  process.env.NEXT_PUBLIC_API_URL = `http://127.0.0.1:${(server.address() as AddressInfo).port}`;
  sse = await import("@/lib/sse");
  rfp = await import("@/lib/rfp");
});
beforeEach(() => {
  requests = [];
});
afterAll(() => {
  server.closeAllConnections();
  server.close();
});

const until = async (condition: () => boolean) => {
  while (!condition()) await new Promise((r) => setTimeout(r, 5));
};

test("tras una caída reintenta con backoff, envía Last-Event-ID y no duplica tickets", async () => {
  respond = (res, attempt) => {
    if (attempt === 2 || attempt === 3) return res.writeHead(503).end();
    res.writeHead(200, { "Content-Type": "text/event-stream" });
    if (attempt === 1) {
      res.write(`id: 0\n: conectado\n\n${frame(1)}`);
      setTimeout(() => res.destroy(), 20); // la red se cae
    } else {
      // El servidor reenvía el 1 además de lo perdido: la UI no lo puede repetir
      res.write(`: keep-alive\n\n${frame(1)}${frame(2)}${frame(3)}`);
    }
  };
  // Como en RfpTickets: los avisos se guardan por ticket_id
  const unseen = new Set<string>();
  const statuses: string[] = [];
  const attempts: number[] = [];
  const stop = sse.connectSse("/rfp/events", {
    onMessage: (m) => unseen.add(JSON.parse(m.data).ticket_id),
    onStatus: (s) => statuses.push(s),
    delay: (attempt) => attempts.push(attempt) && 1,
  });
  await until(() => unseen.size === 3);
  stop();

  expect([...unseen]).toEqual(["tkt_0001", "tkt_0002", "tkt_0003"]);
  expect(attempts).toEqual([0, 1, 2]);
  expect(statuses).toEqual(["connecting", "open", "reconnecting", "reconnecting", "reconnecting", "open"]);
  expect(requests.map((h) => h["last-event-id"])).toEqual([undefined, "1", "1", "1"]);
  expect(requests.every((h) => h.authorization === "Bearer jwt-de-prueba")).toBe(true);
});

test("una conexión muerta en silencio se corta y se reabre", async () => {
  respond = (res, attempt) => {
    res.writeHead(200, { "Content-Type": "text/event-stream" });
    res.write(attempt === 1 ? "id: 7\n: conectado\n\n" : frame(8)); // la primera no dice nada más
  };
  const received: string[] = [];
  const stop = sse.connectSse("/rfp/events", {
    onMessage: (m) => received.push(m.id ?? ""),
    silenceMs: 40,
    delay: () => 1,
  });
  await until(() => received.length > 0);
  stop();
  expect(received[0]).toBe("8");
  expect(requests[1]["last-event-id"]).toBe("7");
});

test("con la sesión caducada va al login y no reintenta", async () => {
  respond = (res) => res.writeHead(401).end();
  sse.connectSse("/rfp/events", { onMessage: jest.fn(), delay: () => 1 });
  await until(() => replace.mock.calls.length > 0);
  await new Promise((r) => setTimeout(r, 30));
  expect(replace).toHaveBeenCalledWith("/login");
  expect(requests).toHaveLength(1);
});

test("el backoff crece hasta el máximo", () => {
  const delays = [0, 1, 2, 3, 4, 5, 10].map((n) => sse.backoffDelay(n, () => 0.5));
  expect(delays).toEqual([1000, 2000, 4000, 8000, 16000, 30000, 30000]);
});

test("un evento partido en varios trozos se entrega entero", async () => {
  const bytes = new TextEncoder().encode(frame(1));
  const body = new ReadableStream<Uint8Array>({
    start(controller) {
      for (const byte of bytes) controller.enqueue(Uint8Array.of(byte));
      controller.close();
    },
  });
  const messages = [];
  for await (const m of sse.readSse(body)) messages.push(m);
  expect(messages).toEqual([{ id: "1", event: "rfp_ticket_created", data: JSON.stringify(ticket(1)) }]);
});

test("lo que hay que corregir a mano sale de los tres evaluadores", () => {
  const passed = { pass: true, score: 70, missing_aspects: [], rule_ids: [], violations: [] };
  expect(rfp.problems({ readability: passed, relevance: passed, compliance: passed })).toEqual([]);
  expect(
    rfp.problems({
      readability: { pass: false, score: 20 },
      relevance: { pass: false, missing_aspects: ["Turnos"] },
      compliance: { pass: false, rule_ids: ["a"], violations: [{ rule_id: "a", message: "Falta el SLA" }] },
    }),
  ).toEqual(["Falta el SLA", "Falta tratar: Turnos", "Cuesta leerlo: frases largas o palabras difíciles"]);
});
