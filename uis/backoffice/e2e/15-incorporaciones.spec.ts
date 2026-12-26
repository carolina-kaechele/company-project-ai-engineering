import { readFileSync } from "node:fs";
import path from "node:path";

import { expect, test, type Page } from "@playwright/test";

import { signIn } from "./helpers";

const BANK = Object.values(
  JSON.parse(readFileSync(path.resolve(__dirname, "../../../docs/onboarding/comprobaciones.json"), "utf-8")) as Record<
    string,
    { question: string; options: string[] }[]
  >,
).flat();
const shot = (page: Page, name: string) =>
  process.env.SCREENSHOTS
    ? page.screenshot({ path: `${process.env.SCREENSHOTS}/${name}.png`, fullPage: true })
    : undefined;

// Contesta la comprobación; `wrong` primeras, mal
async function check(page: Page, wrong = 0) {
  const questions = page.getByRole("form", { name: "Comprobación" }).getByRole("group");
  await expect(questions.first()).toBeVisible();
  for (let i = 0; i < (await questions.count()); i++) {
    const question = questions.nth(i);
    const title = (await question.locator("legend").innerText()).replace(/^\d+\. /, "");
    const { options } = BANK.find((q) => q.question === title)!;
    await question.getByLabel(options[i < wrong ? 1 : 0], { exact: true }).check();
  }
  await page.getByRole("button", { name: "Comprobar" }).click();
}

test("una incorporación entera, con repaso, duda y las dos aprobaciones", async ({ browser }) => {
  const lucia = await signIn(browser, "lucia.ferrer@nexova.example", "/mi-incorporacion");
  await expect(lucia.getByRole("heading", { name: "Ahora: La empresa" })).toBeVisible();

  // Falla, repasa lo que ha fallado y repite con otras preguntas
  await check(lucia, 3);
  await expect(lucia.getByRole("region", { name: "Lo que tienes que repasar" })).toBeVisible({ timeout: 10_000 });
  await expect(lucia.getByText("¿Quién dirige Nexova desde su fundación?")).toBeVisible();

  // Una duda cubierta y otra que no lo está
  await lucia.getByLabel("Tu duda").fill("¿Dónde está la sede?");
  await lucia.getByRole("button", { name: "Preguntar" }).click();
  await expect(lucia.getByText("Fuente: La empresa · Valencia y Miami")).toBeVisible({ timeout: 10_000 });
  await lucia.getByLabel("Tu duda").fill("¿Puedo llevar a mi perro a la oficina?");
  await lucia.getByRole("button", { name: "Preguntar" }).click();
  await expect(lucia.getByText("No está en la documentación oficial. Se la he pasado a Recursos Humanos.")).toBeVisible({ timeout: 10_000 });
  await shot(lucia, "mi-incorporacion");

  await check(lucia);
  await expect(lucia.getByRole("heading", { name: "Ahora: Cómo operamos" })).toBeVisible({ timeout: 10_000 });
  await check(lucia);
  await expect(lucia.getByRole("heading", { name: "Ahora: Tu función" })).toBeVisible({ timeout: 10_000 });
  await check(lucia);
  await expect(lucia.getByText("Falta que tu responsable lo apruebe.")).toBeVisible({ timeout: 10_000 });

  const javier = await signIn(browser, "javier.almeida@nexova.example", "/incorporaciones");
  await expect(javier.getByRole("link", { name: "Nora Vidal" })).toHaveCount(0); // no es de su equipo
  await javier.getByRole("link", { name: "Lucía Ferrer" }).click();
  await javier.getByRole("button", { name: "Aprobar" }).click();
  await expect(javier.getByRole("heading", { name: "Cómo trabajamos" })).toBeVisible({ timeout: 10_000 });

  await lucia.reload();
  await expect(lucia.getByText("Tu herramienta en Selección: el ATS")).toBeVisible();
  await check(lucia);
  await expect(lucia.getByRole("heading", { name: "Ahora: Lineamientos" })).toBeVisible({ timeout: 10_000 });
  await check(lucia);
  await expect(lucia.getByText("Falta que Patricia Solís apruebe el cierre.")).toBeVisible({ timeout: 10_000 });

  const patricia = await signIn(browser, "patricia.solis@nexova.example", "/incorporaciones");
  await patricia.getByRole("link", { name: "Lucía Ferrer" }).click();
  await expect(patricia.getByText("Solicitados: ATS, Slack, Google Workspace.")).toBeVisible();
  await patricia.getByRole("textbox", { name: "Respuesta" }).fill("Los viernes, sí.");
  await patricia.getByRole("button", { name: "Responder" }).click();
  await expect(patricia.getByRole("textbox", { name: "Respuesta" })).toHaveCount(0);
  await shot(patricia, "cierre");
  await patricia.getByRole("button", { name: "Aprobar" }).click();
  await expect(patricia.getByRole("heading", { name: "Terminada" })).toBeVisible({ timeout: 10_000 });
  await lucia.reload();
  await expect(lucia.getByRole("heading", { name: "Has terminado tu incorporación" })).toBeVisible();
});

test("RR. HH. ve quién está bloqueado, por qué y a quién se ha avisado", async ({ browser }) => {
  const patricia = await signIn(browser, "patricia.solis@nexova.example", "/incorporaciones");
  await expect(patricia.getByRole("region", { name: "Bloqueadas" }).getByRole("link", { name: "Nora Vidal" })).toBeVisible();
  await expect(patricia.getByRole("region", { name: "En marcha" }).getByRole("link", { name: "Daniel Ortega" })).toBeVisible();
  await shot(patricia, "incorporaciones");
  await patricia.getByRole("link", { name: "Nora Vidal" }).click();
  await expect(patricia.getByText(/No se pueden pedir todavía\. Falta completar: Acuerdo de confidencialidad y Lineamientos/)).toBeVisible();
  await expect(patricia.getByText(/A Roberto Díaz/)).toBeVisible();
  await expect(patricia.getByText(/A Patricia Solís/)).toBeVisible();
  await patricia.getByRole("button", { name: "Marcar el acuerdo como firmado" }).click();
  await expect(patricia.getByRole("heading", { name: "La empresa" })).toBeVisible({ timeout: 10_000 });
});

test("quien no se está incorporando lo ve claro", async ({ browser }) => {
  const page = await signIn(browser, "e2e-soporte@example.com", "/mi-incorporacion");
  await expect(page.getByText("No tienes ninguna incorporación en marcha.")).toBeVisible();
  await page.goto("/incorporaciones");
  await expect(page.getByText("Tu rol o tu departamento no dan acceso")).toBeVisible();
});
