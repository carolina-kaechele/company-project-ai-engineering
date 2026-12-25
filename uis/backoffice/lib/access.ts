// Roles, departamentos y asignaciones (solo admin), y notas internas por departamento.
import { request, type Me } from "@/lib/account";

export const DEPARTMENT_LABELS: Record<string, string> = {
  talent_selection: "Operaciones de selección de talento",
  corporate_training: "Formación corporativa",
  customer_support: "Outsourcing de soporte al cliente",
  sales: "Ventas y desarrollo de negocio",
  marketing: "Marketing y comunicaciones",
  human_resources: "Recursos humanos (interno)",
  technology: "Tecnología e infraestructura",
};
export const ROLE_LABELS: Record<string, string> = {
  employee: "Empleado",
  supervisor: "Supervisor",
  admin: "Admin",
};

export interface Department {
  id: string;
  code: string;
  name: string;
}
export interface Role extends Department {
  rank: number;
}
export interface User {
  id: string;
  email: string;
  role_id: string;
  department_id: string | null;
  is_active: boolean;
}
export interface Report {
  id: string;
  department_id: string;
  title: string;
  body: string;
  created_by: string;
  created_at: string;
}

// Los del BRIEFING se muestran en español mientras nadie los renombre
const SEED_NAMES = new Set([
  "Employee", "Supervisor", "Admin", "Talent Selection Operations", "Corporate Training",
  "Customer Support Outsourcing", "Sales and Business Development", "Marketing and Communications",
  "Human Resources (Internal)", "Technology and Infrastructure",
]);
export const label = ({ code, name }: { code: string; name: string }) =>
  (SEED_NAMES.has(name) && (DEPARTMENT_LABELS[code] ?? ROLE_LABELS[code])) || name;

// ¿Puede ver los datos de este departamento? Igual que Access.sees() en la API
export const sees = (me: Me, departmentCode: string) =>
  me.capabilities.includes("all_departments") || me.department?.code === departmentCode;

const send = (method: string, body: object): RequestInit => ({
  method,
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify(body),
});

export const listUsers = () => request<User[]>("/users");
export const createUser = (data: { email: string; password: string; name: string | null }) =>
  request<User>("/users", send("POST", data));
// Se envía solo lo que cambia: el rol y el departamento son independientes
export const assignUser = (
  id: string,
  change: { role_id: string } | { department_id: string | null },
) => request<User>(`/users/${encodeURIComponent(id)}/assignment`, send("PATCH", change));

export const listRoles = () => request<Role[]>("/roles");
export const createRole = (data: { code: string; name: string; rank: number }) =>
  request<Role>("/roles", send("POST", data));
export const renameRole = (id: string, name: string) =>
  request<Role>(`/roles/${encodeURIComponent(id)}`, send("PUT", { name }));

export const listDepartments = () => request<Department[]>("/departments");
export const createDepartment = (data: { code: string; name: string }) =>
  request<Department>("/departments", send("POST", data));
export const renameDepartment = (id: string, name: string) =>
  request<Department>(`/departments/${encodeURIComponent(id)}`, send("PUT", { name }));

export const listReports = () => request<Report[]>("/internal-reports");
export const createReport = (data: { title: string; body: string }) =>
  request<Report>("/internal-reports", send("POST", data));
export const updateReport = (id: string, data: { title: string; body: string }) =>
  request<Report>(`/internal-reports/${encodeURIComponent(id)}`, send("PUT", data));
