import { expect, test } from "@playwright/test";

import { API_URL } from "./ports.mjs";

// Alta directa en la API: simula que otra persona registra la RFP
async function register(page: import("@playwright/test").Page, client_name: string) {
  const token = await page.evaluate(() => localStorage.getItem("nexova_token"));
  const res = await page.request.post(`${API_URL}/rfp/tickets`, {
    headers: { Authorization: `Bearer ${token}` },
    data: { client_name, client_hq: "Miami", services_requested: ["soporte"] },
  });
  expect(res.status()).toBe(201);
}

test("el dashboard muestra una RFP nueva sin recargar", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByText("En directo")).toBeVisible();
  await register(page, "NubeSoft");
  await expect(page.getByText("Ha llegado 1 RFP nueva. Requiere procesamiento.")).toBeVisible();
  await expect(page.getByText("NubeSoft", { exact: false })).toHaveCount(1);
  if (process.env.SCREENSHOTS) await page.screenshot({ path: `${process.env.SCREENSHOTS}/dashboard-rfp-nueva.png` });
});

test("tras una caída se reconecta, recupera lo perdido y no duplica", async ({ page, context }) => {
  await page.goto("/rfp");
  await expect(page.getByText("En directo")).toBeVisible();
  await register(page, "Antes del corte");
  await expect(page.getByText("Antes del corte")).toBeVisible();

  await context.setOffline(true);
  await expect(page.getByText("Sin conexión. Reconectando…")).toBeVisible({ timeout: 15_000 });
  await register(page, "Durante el corte");
  if (process.env.SCREENSHOTS) await page.screenshot({ path: `${process.env.SCREENSHOTS}/rfp-sin-conexion.png` });
  await expect(page.getByText("Durante el corte")).toHaveCount(0);

  await context.setOffline(false);
  await expect(page.getByText("En directo")).toBeVisible({ timeout: 20_000 });
  await expect(page.getByText("Durante el corte")).toHaveCount(1);
  await expect(page.getByText("Antes del corte")).toHaveCount(1);
});
