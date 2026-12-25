import { EMPTY_FILTERS, auditQuery, describeDetail } from "@/lib/audit";

test("solo envía los filtros con valor", () => {
  expect(auditQuery(EMPTY_FILTERS)).toBe("");
  expect(auditQuery({ ...EMPTY_FILTERS, actor: " megan ", action: "user.created" }, 40)).toBe(
    "actor=megan&action=user.created&before_id=40",
  );
});

test("«hasta» incluye el día entero", () => {
  const query = new URLSearchParams(auditQuery({ ...EMPTY_FILTERS, from: "2026-12-25", to: "2026-12-25" }));
  const hours = (Date.parse(query.get("until")!) - Date.parse(query.get("since")!)) / 3_600_000;
  expect(hours).toBe(24);
});

test("un cambio se lee como antes → después", () => {
  expect(describeDetail({ before: "open", after: "resolved" })).toBe("open → resolved");
  expect(describeDetail({ before: { role_id: "role_employee" }, after: { role_id: null } })).toBe("role_employee → —");
  expect(describeDetail({ on_behalf_of: "id-interno", reason: "resultado: ok" })).toBe("resultado: ok");
  expect(describeDetail({})).toBe("");
});
