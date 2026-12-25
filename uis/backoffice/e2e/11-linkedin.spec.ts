import { expect, test, type Page } from "@playwright/test";

import { LINKEDIN_PORT } from "./ports.mjs";

test.use({ storageState: { cookies: [], origins: [] } });

const asLinkedInUser = (page: Page, sub: string) =>
  page.request.post(`http://localhost:${LINKEDIN_PORT}/identity`, {
    data: { sub, email: `${sub}@linkedin.example` },
  });

async function register(page: Page, email: string) {
  await page.goto("/candidatos/registro");
  await page.getByLabel("Nombre").fill("Jordan Lee");
  await page.getByLabel("Email").fill(email);
  await page.getByLabel(/Contraseña/).fill("Password123");
  await page.getByRole("button", { name: "Crear cuenta" }).click();
  await expect(page.getByRole("heading", { name: "Jordan Lee" })).toBeVisible();
}

test("un LinkedIn sin vincular no entra ni crea cuenta", async ({ page }) => {
  await asLinkedInUser(page, "li-sub-unknown-999");
  await page.goto("/candidatos/entrar");
  await page.getByRole("button", { name: "Continuar con LinkedIn" }).click();
  await expect(page.getByRole("heading", { name: "Todavía no tienes cuenta con ese LinkedIn" })).toBeVisible();
  await expect(page.getByRole("link", { name: "Registrarme" })).toBeVisible();
  if (process.env.SCREENSHOTS) await page.screenshot({ path: `${process.env.SCREENSHOTS}/rechazado.png` });
  expect(await page.evaluate(() => localStorage.getItem("nexova_candidate_token"))).toBeNull();
});

test("vincular desde el perfil, entrar con LinkedIn y desvincular", async ({ page }) => {
  await asLinkedInUser(page, "li-jordan");
  await register(page, "jordan@example.com");
  await page.getByRole("button", { name: "Vincular LinkedIn" }).click();
  await expect(page.getByText("LinkedIn vinculado. Ya puedes entrar con él.")).toBeVisible();
  await expect(page.getByText("li-jordan@linkedin.example")).toBeVisible();
  if (process.env.SCREENSHOTS) await page.screenshot({ path: `${process.env.SCREENSHOTS}/vinculado.png` });

  await page.getByRole("button", { name: "Cerrar sesión" }).click();
  await page.getByRole("button", { name: "Continuar con LinkedIn" }).click();
  await expect(page.getByRole("heading", { name: "Jordan Lee" })).toBeVisible();

  await page.getByRole("button", { name: "Desvincular LinkedIn" }).click();
  await page.getByRole("button", { name: "Sí, desvincular" }).click();
  await expect(page.getByRole("button", { name: "Vincular LinkedIn" })).toBeVisible();
});

test("un enlace de vuelta ajeno no inicia sesión ni vincula nada", async ({ page }) => {
  await page.goto("/auth/callback/linkedin?code=codigo&state=de-otra-persona");
  await expect(page.getByText("El intento ha caducado o no es válido")).toBeVisible();
});
