import { expect, test } from "@playwright/test";

test("lo que se hace aparece en el registro, se filtra y se comprueba", async ({ page }) => {
  await page.goto("/notas");
  await page.getByLabel("Título").fill("Nota auditada");
  await page.getByLabel("Nota", { exact: true }).fill("x");
  await page.getByRole("button", { name: "Añadir nota" }).click();
  await expect(page.getByRole("heading", { name: "Nota auditada" })).toBeVisible();

  await page.goto("/auditoria");
  const rows = page.getByTestId("audit-row");
  await expect(rows.first()).toContainText("Creó una nota interna");
  await expect(rows.first()).toContainText("e2e@example.com");

  await page.getByRole("button", { name: "Comprobar que nadie lo ha tocado" }).click();
  await expect(page.getByText(/Registro intacto: \d+ entradas/)).toBeVisible();
  if (process.env.SCREENSHOTS) await page.screenshot({ path: `${process.env.SCREENSHOTS}/registro.png` });

  await page.getByLabel("Acción").selectOption("auth.login_succeeded");
  await page.getByRole("button", { name: "Buscar" }).click();
  await expect(rows.first()).toContainText("Inició sesión");
  await expect(page.getByTestId("audit-row").filter({ hasText: "Creó una nota" })).toHaveCount(0);
});
