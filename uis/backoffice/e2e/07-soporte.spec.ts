import { expect, test, type Page } from "@playwright/test";

const QUESTION = "¿Qué garantía de reemplazo tiene un candidato de headhunting?";

async function start(page: Page) {
  await page.goto("/soporte");
  await page.getByLabel("Empresa cliente").fill("CloudBase Ltd");
  await page.getByRole("button", { name: "Empezar conversación" }).click();
  await expect(page.getByText("Conectado")).toBeVisible();
}

async function ask(page: Page, text: string, button = "Enviar") {
  await page.getByLabel("Mensaje").fill(text);
  await page.getByRole("button", { name: button }).click();
}

const answers = (page: Page) => page.getByRole("log").locator("div", { hasText: /^Agente: / }).locator("visible=true");
const answerText = async (page: Page, n: number) =>
  (await page.locator("[role=log] .bg-slate-100").nth(n).innerText()).replace("Agente: ", "");

test("la respuesta crece token a token y se puede interrumpir", async ({ page }) => {
  await start(page);
  await ask(page, QUESTION);
  await expect(answers(page).first()).toBeVisible();
  const before = await answerText(page, 0);
  await expect.poll(() => answerText(page, 0).then((t) => t.length)).toBeGreaterThan(before.length);

  await ask(page, "en realidad, ¿en qué estado está el ticket 82?", "Interrumpir");
  await expect(page.getByText("Respuesta interrumpida")).toHaveCount(1);
  await expect(page.getByText("Ticket NXV-000082: resuelto")).toBeVisible();
  await expect(page.getByRole("button", { name: "Enviar" })).toBeVisible();
  if (process.env.SCREENSHOTS) await page.screenshot({ path: `${process.env.SCREENSHOTS}/chat-interrumpido.png` });

  // El parcial no vuelve a crecer
  const partial = await answerText(page, 0);
  await page.waitForTimeout(500);
  expect(await answerText(page, 0)).toBe(partial);
});

test("al volver de una caída restaura el hilo completo", async ({ page, context }) => {
  await start(page);
  await ask(page, QUESTION);
  await expect(answers(page).first()).toBeVisible();
  await context.setOffline(true);
  await expect(page.getByText("Sin conexión. Reconectando…")).toBeVisible();
  await context.setOffline(false);
  await expect(page.getByText("Conectado")).toBeVisible({ timeout: 15_000 });
  await expect(page.getByRole("button", { name: "Enviar" })).toBeVisible({ timeout: 15_000 });
  await expect(page.getByText(QUESTION)).toHaveCount(1);
  // La generación siguió en el servidor: llega entera, con su última línea
  await expect(page.getByText("Fuente: pricing-model / Headhunting ejecutivo")).toBeVisible();

  await page.reload();
  await expect(page.getByText(QUESTION)).toBeVisible();
});
