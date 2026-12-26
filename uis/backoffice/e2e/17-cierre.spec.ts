import { expect, test, type Page } from "@playwright/test";

import { signIn } from "./helpers";

const shot = (page: Page, name: string) =>
  process.env.SCREENSHOTS
    ? page.screenshot({ path: `${process.env.SCREENSHOTS}/${name}.png`, fullPage: true })
    : undefined;

test("Tom rastrea una cifra, rechaza, aprueba la versión nueva y entonces la ve Laura", async ({ browser }) => {
  const laura = await signIn(browser, "laura.mendoza@nexova.example", "/cierre");
  await expect(laura.getByText("Todavía no hay informes.")).toBeVisible();

  const tom = await signIn(browser, "tom.reeves@nexova.example", "/cierre");
  await tom.getByRole("link", { name: /Cierre de/ }).click();
  await expect(tom.getByText("Viajes y desplazamientos (España): no hay registros válidos.", { exact: false })).toBeVisible();
  await expect(tom.getByText(/horas facturadas, 4\.200 frente a 4\.750/)).toBeVisible();
  await tom.getByLabel("Registros de Telefonía de soporte (VoxCloud Contact)").click();
  await expect(tom.getByText(/−1\.812,60 USD \(18 × 100,70\)/)).toBeVisible();
  await shot(tom, "informe");

  await tom.getByRole("button", { name: "Rechazar" }).click();
  await tom.getByLabel("Qué hay que cambiar").fill("Explica mejor las horas de soporte");
  await tom.getByRole("button", { name: "Rechazar y pedir otra versión" }).click();
  await expect(tom).toHaveURL("/cierre");
  await expect(tom.getByText("Versión 2 · Pendiente de revisar")).toBeVisible({ timeout: 20_000 });
  await tom.getByRole("link", { name: /Cierre de/ }).first().click();
  await expect(tom.getByText("Revisado con los comentarios recibidos.").first()).toBeVisible();
  await tom.getByRole("button", { name: "Aprobar y enviar" }).click();
  await expect(tom.getByText(/Aprobado y enviado/)).toBeVisible();

  await laura.reload();
  await laura.getByRole("link", { name: /Cierre de/ }).click();
  await expect(laura.getByRole("heading", { name: "Resultado consolidado en EUR" })).toBeVisible();
  await expect(laura.getByLabel(/^Registros de/)).toHaveCount(0);
  await expect(laura.getByText("Explica mejor")).toHaveCount(0);
});

test("ni un administrador que no lo recibe", async ({ page }) => {
  await page.goto("/cierre");
  await expect(page.getByText("Tu rol o tu departamento no dan acceso")).toBeVisible();
  await expect(page.getByRole("link", { name: "Cierre mensual" })).toHaveCount(0);
});
