import { expect, test, type Page } from "@playwright/test";

import { signIn } from "./helpers";

const shot = (page: Page, name: string) =>
  process.env.SCREENSHOTS
    ? page.screenshot({ path: `${process.env.SCREENSHOTS}/${name}.png`, fullPage: true })
    : undefined;

test("Javier ve la subida, pregunta y prepara un mensaje que firman dos", async ({ browser }) => {
  const javier = await signIn(browser, "javier.almeida@nexova.example", "/contratos");
  await expect(javier.getByRole("row", { name: /JobReach Pro/ })).toContainText("El contrato no la permite");
  await expect(javier.getByRole("row", { name: /TalentPool/ })).toContainText("Sin contrato");
  await javier.getByLabel(/Por ejemplo/).fill("¿Hasta cuándo podemos cancelar JobReach Pro sin quedar atados otro año?");
  await javier.getByRole("button", { name: "Preguntar" }).click();
  const answer = javier.getByRole("status");
  await expect(answer).toContainText("Para no renovarlo hay que avisar como tarde el");
  await answer.getByText("De dónde sale").click();
  await expect(answer).toContainText("CT-NX-01, cláusula 3, página 1: «El contrato se renueva automáticamente");
  await shot(javier, "precios-y-contratos");

  await javier.getByRole("row", { name: /JobReach Pro/ }).getByRole("link").click();
  await javier.getByRole("button", { name: "Preparar resumen" }).click();
  await expect(javier.getByText(/^Reclama la subida: el contrato no la permite/)).toBeVisible();
  await javier.getByLabel(/Algo que quieras añadir/).fill("Esperamos respuesta esta semana. Nuestro cliente Acme usa 12 licencias.");
  await javier.getByRole("button", { name: "Preparar borrador" }).click();
  const message = javier.getByRole("article");
  await expect(message).toContainText("Esperamos respuesta esta semana.");
  await expect(message).toContainText("He quitado lo que hablaba de candidatos o de clientes");
  await expect(message).not.toContainText("Acme");
  await message.getByRole("button", { name: "Aprobar" }).click();
  await expect(message).toContainText("Falta que lo apruebe laura.mendoza@nexova.example");
  await expect(message.getByRole("button", { name: "Copiar mensaje" })).toHaveCount(0);

  const laura = await signIn(browser, "laura.mendoza@nexova.example", "/contratos/NX-S01");
  await laura.getByRole("article").getByRole("button", { name: "Aprobar" }).click();
  await expect(laura.getByRole("button", { name: "Copiar mensaje" })).toBeVisible();
  await laura.getByRole("button", { name: "Preparar resumen" }).click();
  await expect(laura.getByText(/TalentPool Network cotiza/)).toBeVisible();
  await shot(laura, "proveedor");
});

test("RR. HH. no ve los contratos", async ({ browser }) => {
  const patricia = await signIn(browser, "patricia.solis@nexova.example", "/contratos");
  await expect(patricia.getByText("Tu rol o tu departamento no dan acceso")).toBeVisible();
  await expect(patricia.getByRole("link", { name: "Precios y contratos" })).toHaveCount(0);
});
