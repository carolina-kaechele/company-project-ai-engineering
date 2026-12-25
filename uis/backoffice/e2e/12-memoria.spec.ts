import { expect, test, type Page } from "@playwright/test";

const CORRECTION =
  "En realidad los tickets de nómina para clientes de retail ahora se resuelven en 24 horas, no en 48";
const NOTE = /Nota del equipo \(e2e@example.com, .*\): Los tickets de nómina/;

async function start(page: Page) {
  await page.goto("/soporte");
  const field = page.getByLabel("Empresa cliente");
  const leave = page.getByRole("button", { name: /nueva conversación/i });
  await expect(field.or(leave)).toBeVisible();
  if (await leave.isVisible()) await leave.click();
  await field.fill("Retail Demo");
  await page.getByRole("button", { name: "Empezar conversación" }).click();
  await expect(page.getByText("Conectado")).toBeVisible();
}

async function ask(page: Page, text: string) {
  await expect(page.getByRole("button", { name: "Enviar" })).toBeVisible();
  await page.getByLabel("Mensaje").fill(text);
  await page.getByRole("button", { name: "Enviar" }).click();
}

test("rechazada no se guarda; aprobada se usa en otra conversación y se puede olvidar", async ({ page }) => {
  await start(page);
  await ask(page, CORRECTION);
  await expect(page.getByText("¿Quieres que recuerde esto para la próxima vez?")).toHaveCount(1);
  await ask(page, "no, gracias");
  await expect(page.getByText("De acuerdo, no lo guardo.")).toBeVisible();

  await ask(page, CORRECTION);
  await expect(page.getByText("¿Quieres que recuerde esto para la próxima vez?")).toHaveCount(2);
  await ask(page, "sí, por favor");
  await expect(page.getByText(/Hecho, lo recordaré/)).toBeVisible();
  if (process.env.SCREENSHOTS) await page.screenshot({ path: `${process.env.SCREENSHOTS}/chat.png` });

  await start(page);
  await ask(page, "¿En cuánto se resuelven los tickets de nómina de un cliente de retail?");
  await expect(page.getByText(NOTE)).toBeVisible();

  await page.getByRole("link", { name: "Memoria del agente" }).click();
  await expect(page.getByTestId("memory")).toHaveCount(1);
  await expect(page.getByRole("cell", { name: "Rechazada" })).toBeVisible();
  if (process.env.SCREENSHOTS) await page.screenshot({ path: `${process.env.SCREENSHOTS}/pagina.png` });
  await page.getByRole("button", { name: "Olvidar" }).click();
  await page.getByRole("button", { name: "Sí, olvidar" }).click();
  await expect(page.getByText("Todavía no recuerda nada.")).toBeVisible();
});
