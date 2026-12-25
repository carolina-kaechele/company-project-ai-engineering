import { expect, test as setup } from "@playwright/test";

import { AUTH_STATE } from "./ports.mjs";

export const TEST_USER = {
  email: "e2e@example.com",
  password: "Password123",
};

// start-api.mjs crea el usuario de test en la BD temporal. Aquí se entra por el formulario de login real.
// El token queda en localStorage y se reutiliza en todos los specs.
setup("login con el usuario de test", async ({ page }) => {
  await page.goto("/login");
  await page.getByLabel("Email").fill(TEST_USER.email);
  await page.getByLabel("Contraseña").fill(TEST_USER.password);
  await page.getByRole("button", { name: "Entrar" }).click();
  await expect(page).toHaveURL("/");

  await page.context().storageState({ path: AUTH_STATE });
});
