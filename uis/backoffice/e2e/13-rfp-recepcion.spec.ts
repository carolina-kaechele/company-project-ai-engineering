import path from "node:path";

import { expect, test, type Page } from "@playwright/test";

const PDFS = path.resolve(__dirname, "..", "..", "..", "tests", "fixtures", "rfp");

async function upload(page: Page, number: number) {
  await page.goto("/rfp");
  await page.getByLabel(/RFP en PDF/).setInputFiles(path.join(PDFS, `nexova-request-${number}.pdf`));
  await page.getByRole("button", { name: "Subir y analizar" }).click();
}

test("RFP formal: Ventas ve qué pedir a quién", async ({ page }) => {
  await upload(page, 1);
  await expect(page.getByRole("heading", { name: "Vantex Retail Group, S.A." })).toBeVisible({ timeout: 20_000 });
  await expect(page.getByRole("heading", { name: "Selección: pídeselo a Javier Almeida" })).toBeVisible({ timeout: 20_000 });
  await expect(page.getByRole("heading", { name: "Capacitación: pídeselo a Elena Vargas" })).toBeVisible();
  await expect(page.getByRole("heading", { name: /Roberto Díaz/ })).toHaveCount(0);
  if (process.env.SCREENSHOTS) await page.screenshot({ path: `${process.env.SCREENSHOTS}/rfp-formal.png`, fullPage: true });
});

test("RFP informal: solo Soporte", async ({ page }) => {
  await upload(page, 2);
  await expect(page.getByRole("heading", { name: "Soporte: pídeselo a Roberto Díaz" })).toBeVisible({ timeout: 20_000 });
  await expect(page.getByRole("heading", { name: /pídeselo a/ })).toHaveCount(1);
});

test("el borrador se corrige solo hasta pasar la evaluación", async ({ page }) => {
  await upload(page, 2);
  await expect(page.getByText("Pasa la evaluación, versión 2")).toBeVisible({ timeout: 20_000 });
  await expect(page.getByText(/SLA de respuesta de 24 horas/)).toBeVisible();
  if (process.env.SCREENSHOTS) await page.screenshot({ path: `${process.env.SCREENSHOTS}/borrador.png`, fullPage: true });
});

test("un proveedor que se anuncia se descarta y se dice por qué", async ({ page }) => {
  await upload(page, 3);
  await expect(page.getByText(/No es una RFP:/)).toBeVisible({ timeout: 20_000 });
  if (process.env.SCREENSHOTS) await page.screenshot({ path: `${process.env.SCREENSHOTS}/rfp-descartada.png` });
  await page.getByRole("link", { name: "Todas las solicitudes" }).click();
  await expect(page.getByText("Descartada")).toBeVisible();
});
