import path from "node:path";

import { expect, test, type Browser, type Page } from "@playwright/test";

const PDFS = path.resolve(__dirname, "..", "..", "..", "tests", "fixtures", "rfp");
const shot = (page: Page, name: string) =>
  process.env.SCREENSHOTS
    ? page.screenshot({ path: `${process.env.SCREENSHOTS}/${name}.png`, fullPage: true })
    : undefined;

// Cada responsable en su propia sesión
async function as(browser: Browser, email: string, goTo = "/aprobaciones"): Promise<Page> {
  const page = await (await browser.newContext({ storageState: { cookies: [], origins: [] } })).newPage();
  await page.goto("/login");
  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Contraseña").fill("Password123");
  await page.getByRole("button", { name: "Entrar" }).click();
  await expect(page).toHaveURL("/");
  await page.goto(goTo);
  return page;
}

async function upload(page: Page, number: number) {
  await page.goto("/rfp");
  await page.getByLabel(/RFP en PDF/).setInputFiles(path.join(PDFS, `nexova-request-${number}.pdf`));
  await page.getByRole("button", { name: "Subir y analizar" }).click();
  await expect(page.getByText(/tkt_\d+ · Pendiente de aprobación/)).toBeVisible({ timeout: 30_000 });
  return page.url();
}

// La última: los specs anteriores dejan otras RFP pendientes
const lastReview = (page: Page) => page.locator("main section").last();

test("cada responsable firma su parte y sale la propuesta", async ({ page, browser }) => {
  const url = await upload(page, 1);

  // Formación aprueba mientras Selección sigue pendiente
  const elena = await as(browser, "e2e-formacion@example.com");
  await expect(lastReview(elena).getByRole("heading", { name: /Vantex.* · Capacitación/ })).toBeVisible();
  await expect(elena.getByRole("heading", { name: /· Selección/ })).toHaveCount(0);
  await lastReview(elena).getByRole("button", { name: "Aprobar", exact: true }).click();
  await page.goto(url);
  await expect(page.getByText("Aprobada por e2e-formacion@example.com")).toBeVisible();
  await expect(page.getByText("Pendiente de que la apruebe Javier Almeida")).toBeVisible();
  await expect(page.getByRole("heading", { name: "Propuesta final" })).toHaveCount(0);

  // Selección pide un cambio, lo ve y corrige a mano
  const javier = await as(browser, "e2e-seleccion@example.com");
  await lastReview(javier).getByRole("button", { name: "Pedir cambios" }).click();
  await lastReview(javier).getByLabel("Qué hay que cambiar").fill("Explica la terna de finalistas");
  await lastReview(javier).getByRole("button", { name: "Pedir los cambios" }).click();
  const edit = lastReview(javier).getByRole("button", { name: "Corregir y aprobar" });
  await expect(edit).toBeVisible({ timeout: 20_000 });
  await shot(javier, "aprobar");
  await edit.click();
  const text = lastReview(javier).getByLabel("Texto de la propuesta");
  await text.fill(`${await text.inputValue()}\nPresentamos tres finalistas por puesto.`);
  await lastReview(javier).getByRole("button", { name: "Guardar y aprobar" }).click();

  await expect(async () => {
    await page.goto(url);
    await expect(page.getByRole("heading", { name: "Propuesta final" })).toBeVisible({ timeout: 2_000 });
  }).toPass({ timeout: 20_000 });
  await expect(page.getByText(/· Terminada/)).toBeVisible();
  await expect(page.getByRole("region", { name: "Propuesta final" })).toContainText("Presentamos tres finalistas por puesto.");
  const download = page.waitForEvent("download");
  await page.getByRole("button", { name: "Descargar propuesta" }).click();
  expect((await download).suggestedFilename()).toMatch(/^propuesta-tkt_\d+\.md$/);
  await shot(page, "propuesta-final");
});

test("una sección rechazada se queda parada hasta que Ventas la reabre", async ({ page, browser }) => {
  const url = await upload(page, 1);
  const javier = await as(browser, "e2e-seleccion@example.com");
  await lastReview(javier).getByRole("button", { name: "Rechazar" }).click();
  await lastReview(javier).getByLabel("Por qué la rechazas").fill("Sin equipo este mes");
  await lastReview(javier).getByRole("button", { name: "Rechazar la sección" }).click();

  await expect(async () => {
    await page.goto(url);
    await expect(page.getByText("Rechazada por e2e-seleccion@example.com")).toBeVisible({ timeout: 2_000 });
  }).toPass({ timeout: 20_000 });
  await expect(page.getByText("Sin equipo este mes")).toBeVisible();
  await page.getByLabel("Qué ha cambiado para volver a pedirla").fill("El cliente espera a mayo");
  await page.getByRole("button", { name: "Volver a pedir la aprobación" }).click();
  await expect(page.getByText("Ventas lo ha reabierto: El cliente espera a mayo")).toBeVisible({ timeout: 20_000 });
});

test("un empleado no aprueba propuestas", async ({ browser }) => {
  const page = await as(browser, "e2e-soporte@example.com");
  await expect(page.getByText("Tu rol o tu departamento no dan acceso")).toBeVisible();
  await expect(page.getByRole("link", { name: "Aprobar propuestas" })).toHaveCount(0);
});
