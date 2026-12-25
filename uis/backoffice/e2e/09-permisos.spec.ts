import { expect, test, type Page } from "@playwright/test";

import { API_URL } from "./ports.mjs";

const PASSWORD = "Password123";

async function login(page: Page, email: string) {
  await page.goto("/login");
  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Contraseña").fill(PASSWORD);
  await page.getByRole("button", { name: "Entrar" }).click();
  await expect(page).toHaveURL("/");
}

const menu = (page: Page, name: string) =>
  page.getByRole("navigation").getByRole("link", { name, exact: true });

test("un admin da de alta y asigna rol y departamento por separado", async ({ page }) => {
  await page.goto("/admin/acceso");
  await page.getByLabel("Email", { exact: true }).fill("nueva@example.com");
  await page.getByLabel("Contraseña inicial").fill(PASSWORD);
  await page.getByRole("button", { name: "Dar de alta" }).click();

  const role = page.getByLabel("Rol de nueva@example.com");
  const department = page.getByLabel("Departamento de nueva@example.com");
  await expect(role).toHaveValue("role_employee");
  await expect(department).toHaveValue("");
  await department.selectOption("dept_sales");
  await expect(page.getByText("Departamento de nueva@example.com actualizado.")).toBeVisible();
  await expect(role).toHaveValue("role_employee");
  await role.selectOption("role_supervisor");
  await expect(page.getByText("Rol de nueva@example.com actualizado.")).toBeVisible();
  await expect(department).toHaveValue("dept_sales");
  if (process.env.SCREENSHOTS)
    await page.screenshot({ path: `${process.env.SCREENSHOTS}/usuarios-y-permisos.png` });

  // Quitarse el último admin no se puede
  await page.getByLabel("Rol de e2e-admin@example.com").selectOption("role_employee");
  await expect(page.getByText("Rol de e2e-admin@example.com actualizado.")).toBeVisible();
  await page.getByLabel("Rol de e2e@example.com").selectOption("role_employee");
  await expect(page.getByText("es el único administrador activo")).toBeVisible();
  await expect(page.getByLabel("Rol de e2e@example.com")).toHaveValue("role_admin");
});

test.describe("sin ser admin", () => {
  test.use({ storageState: { cookies: [], origins: [] } });

  test("cada departamento ve lo suyo, en el menú y en la API", async ({ page }) => {
    await login(page, "e2e-soporte@example.com");
    await expect(menu(page, "Incidencias")).toBeVisible();
    for (const name of ["Solicitudes RFP", "Directorio de proveedores", "Usuarios y permisos"]) {
      await expect(menu(page, name)).toHaveCount(0);
    }
    for (const path of ["/admin/acceso", "/rfp", "/proveedores"]) {
      await page.goto(path);
      await expect(page.getByText("Tu rol o tu departamento no dan acceso")).toBeVisible();
    }
    const token = await page.evaluate(() => localStorage.getItem("nexova_token"));
    const headers = { Authorization: `Bearer ${token}` };
    for (const path of ["/users", "/rfp/tickets", "/suppliers"]) {
      expect((await page.request.get(API_URL + path, { headers })).status()).toBe(403);
    }

    // Empleado: ve las incidencias de Soporte, pero no cambia su estado
    await page.goto("/incidencias");
    await expect(page.getByText("Lo cambia un supervisor").first()).toBeVisible();

    await page.goto("/notas");
    await page.getByLabel("Título").fill("Turno de tarde");
    await page.getByLabel("Nota", { exact: true }).fill("Falta una persona el viernes.");
    await page.getByRole("button", { name: "Añadir nota" }).click();
    await expect(page.getByRole("heading", { name: "Turno de tarde" })).toBeVisible();
    await expect(page.getByRole("button", { name: "Editar" })).toHaveCount(0);
  });
});
