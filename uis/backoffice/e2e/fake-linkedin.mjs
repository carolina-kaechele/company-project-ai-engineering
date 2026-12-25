// LinkedIn de mentira para los tests e2e: autoriza sin preguntar a la persona que se haya
// elegido con POST /identity {sub, email}. Implementa las tres URLs que usa la API.
import { createServer } from "node:http";

import { LINKEDIN_PORT } from "./ports.mjs";

let identity = { sub: "li-sub-unknown-999", email: "desconocido@linkedin.example" };

createServer((req, res) => {
  const url = new URL(req.url, `http://localhost:${LINKEDIN_PORT}`);
  const json = (body) => {
    res.writeHead(200, { "Content-Type": "application/json" });
    res.end(JSON.stringify(body));
  };
  if (url.pathname === "/authorization") {
    const back = new URL(url.searchParams.get("redirect_uri"));
    back.searchParams.set("code", "codigo");
    back.searchParams.set("state", url.searchParams.get("state"));
    res.writeHead(302, { Location: back.href });
    res.end();
  } else if (url.pathname === "/accessToken") json({ access_token: "token" });
  else if (url.pathname === "/userinfo") json(identity);
  else if (url.pathname === "/identity") {
    let body = "";
    req.on("data", (chunk) => (body += chunk));
    req.on("end", () => {
      identity = JSON.parse(body);
      json(identity);
    });
  } else json({ ok: true });
}).listen(LINKEDIN_PORT);
