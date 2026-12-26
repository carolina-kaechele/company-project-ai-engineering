// Arranca services/api para los tests e2e con una BD temporal propia.
// Nunca usa services/api/data/: NEXOVA_DATA_DIR apunta a una carpeta del sistema que
// se borra en cada ejecución y se rellena con el seed (96 incidencias).
// Nunca usa Supabase: DATABASE_URL apunta a un SQLite de esa misma carpeta (las variables
// del proceso tienen prioridad sobre services/api/.env) y se siembra con seed-inventory.
import { spawn, spawnSync } from "node:child_process";
import { mkdirSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";

import { API_PORT, API_URL, LINKEDIN_PORT, MCP_SECRET, MCP_URL, WEB_URL } from "./ports.mjs";

const here = path.dirname(fileURLToPath(import.meta.url));
const repoRoot = path.resolve(here, "..", "..", "..");
const apiDir = path.join(repoRoot, "services", "api");
const dataDir = path.join(tmpdir(), "nexova-backoffice-e2e");

rmSync(dataDir, { recursive: true, force: true });
mkdirSync(dataDir, { recursive: true });

const env = {
  ...process.env,
  NEXOVA_DATA_DIR: dataDir,
  DATABASE_URL: `sqlite:///${path.join(dataDir, "e2e-inventory.db").split(path.sep).join("/")}`,
  SECRET_KEY: "e2e-secret-key-solo-para-tests-0001",
  CORS_ORIGINS: JSON.stringify([WEB_URL]),
  RESEND_API_KEY: "",
  OAUTH_ISSUER: API_URL,
  MCP_URL,
  MCP_RESOURCE: MCP_URL,
  LINKEDIN_CLIENT_ID: "e2e",
  LINKEDIN_CLIENT_SECRET: "e2e",
  OAUTH_REDIRECT_URI: `${WEB_URL}/auth/callback/linkedin`,
  LINKEDIN_AUTHORIZATION_URL: `http://localhost:${LINKEDIN_PORT}/authorization`,
  LINKEDIN_TOKEN_URL: `http://localhost:${LINKEDIN_PORT}/accessToken`,
  LINKEDIN_USERINFO_URL: `http://localhost:${LINKEDIN_PORT}/userinfo`,
};

// uv run usa el entorno de services/api (lo crea si no existe)
const seed = spawnSync(
  "uv",
  ["run", "python", path.join(repoRoot, "scripts", "seed_incidents.py")],
  { cwd: apiDir, env, stdio: "inherit" },
);
if (seed.status !== 0) {
  console.error("No se ha podido ejecutar el seed de la BD de test.");
  process.exit(seed.status ?? 1);
}

// seed-inventory firma las órdenes con el user_uuid del primer admin activo de TinyDB.
// Se crea con create_user (create-admin pide la contraseña con getpass, que no lee de un pipe).
const admin = spawnSync(
  "uv",
  [
    "run",
    "python",
    "-c",
    [
      "from app.access_catalog import Department, Role",
      "from app.auth_models import UserCreate",
      "from app.services.access import ensure_access_data",
      "from app.services.users import create_user",
      "create_user(UserCreate(email='e2e-admin@example.com', password='Password123'), role=Role.ADMIN, department=Department.TECHNOLOGY)",
      "ensure_access_data()",
      "create_user(UserCreate(email='e2e-soporte@example.com', password='Password123'), department=Department.CUSTOMER_SUPPORT)",
      "create_user(UserCreate(email='e2e-seleccion@example.com', password='Password123'), role=Role.SUPERVISOR, department=Department.TALENT_SELECTION)",
      "create_user(UserCreate(email='e2e-formacion@example.com', password='Password123'), role=Role.SUPERVISOR, department=Department.CORPORATE_TRAINING)",
      "from app.database import create_db_and_tables; create_db_and_tables()",
      "from app.seed_onboarding import run; run('Password123')",
      // Sin ser admin: 09-permisos comprueba qué pasa al quitar al último
      "create_user(UserCreate(email='laura.mendoza@nexova.example', password='Password123'), role=Role.SUPERVISOR, department=Department.TALENT_SELECTION)",
      `import sys; sys.path.insert(0, ${JSON.stringify(repoRoot)})`,
      // El informe se hace aquí: así no depende de si ya ha pasado el tercer día hábil
      "create_user(UserCreate(email='tom.reeves@nexova.example', password='Password123'), department=Department.SALES)",
      "from pathlib import Path; from app import seed_close, seed_contracts; from app.closing import service as closing; from data.eval.offline_backend import offline",
      `m = offline(); m.__enter__(); closing.generate(seed_close.run()); seed_contracts.run(Path(${JSON.stringify(path.join(dataDir, "contracts"))})); m.__exit__(None, None, None)`,
      `import sys; sys.path.insert(0, ${JSON.stringify(path.join(repoRoot, "scripts"))})`,
      `import local_mcp; local_mcp.register_server(${JSON.stringify(MCP_SECRET)})`,
      "create_user(UserCreate(email='e2e@example.com', password='Password123'), role=Role.ADMIN, department=Department.TECHNOLOGY)",
    ].join("; "),
  ],
  { cwd: apiDir, env, stdio: "inherit" },
);
if (admin.status !== 0) {
  console.error("No se ha podido crear el admin de la BD de test.");
  process.exit(admin.status ?? 1);
}

// Inventario (Hito 5): 6 activos, 5 entradas y 3 salidas del BRIEFING
const seedInventory = spawnSync("uv", ["run", "seed-inventory"], {
  cwd: apiDir,
  env,
  stdio: "inherit",
});
if (seedInventory.status !== 0) {
  console.error("No se ha podido sembrar el inventario de la BD de test.");
  process.exit(seedInventory.status ?? 1);
}

// Sin red: el agente usa data/eval/offline_backend.py en lugar del gateway y de Qdrant
const api = spawn(
  "uv",
  [
    "run",
    "python",
    "-c",
    [
      "import sys, uvicorn",
      "sys.path.insert(0, sys.argv[1])",
      "from data.eval.offline_backend import offline",
      "backend = offline()",
      "backend.__enter__()",
      "uvicorn.run('app.main:app', port=int(sys.argv[2]))",
    ].join("; "),
    repoRoot,
    String(API_PORT),
  ],
  { cwd: apiDir, env: { ...env, OFFLINE_TOKEN_DELAY: "0.05" }, stdio: "inherit" },
);
api.on("exit", (code) => process.exit(code ?? 0));
for (const signal of ["SIGINT", "SIGTERM"]) {
  process.on(signal, () => api.kill(signal));
}
