const stateLabels = {
  GENERATED: "Generado", IN_REVIEW: "En revisión", APPROVED: "Aprobado", REJECTED: "Rechazado",
};
const typeLabels = {positive: "Positivo", negative: "Negativo", boundary: "De frontera"};
const pending = test => ["GENERATED", "IN_REVIEW"].includes(test.status);

function node(tag, text, className) {
  const element = document.createElement(tag);
  element.textContent = text ?? "";
  if (className) element.className = className;
  return element;
}

function icon(id) {
  const ns = "http://www.w3.org/2000/svg";
  const svg = document.createElementNS(ns, "svg");
  const use = document.createElementNS(ns, "use");
  use.setAttribute("href", `#${id}`);
  svg.setAttribute("aria-hidden", "true");
  svg.append(use);
  return svg;
}

function statusBadge(item) {
  const label = pending(item) ? "Pendiente" : stateLabels[item.status];
  const badge = node("span", label, `status ${item.status.toLowerCase()}`);
  if (item.model) badge.title = `Modelo · ${item.model}`;
  return badge;
}

function list(tag, rows) {
  const element = node(tag);
  rows.forEach(row => element.append(node("li", row)));
  return element;
}

function renderCase(test) {
  const entry = node("details", "", "case");
  entry.id = `caso-${test.id}`;
  entry.dataset.pending = String(pending(test));
  const summary = node("summary");
  summary.append(icon("down"), node("code", test.code), node("span", test.title), statusBadge(test));
  const detail = node("div", "", "case-body");
  detail.append(node("p", `${typeLabels[test.type]} · ${test.acceptance_criteria_codes.join(", ")}`, "case-meta"));
  if (test.preconditions.length) detail.append(node("h4", "Precondiciones"), list("ul", test.preconditions));
  if (test.test_data.length) detail.append(node("h4", "Datos de prueba"), list("ul", test.test_data));
  detail.append(node("h4", "Pasos"), list("ol", test.steps.map(step => step.description)),
    node("h4", "Resultado esperado"), node("p", test.expected_result));
  entry.append(summary, detail);
  return entry;
}

function renderRequirementCard(requirement) {
  const article = node("article", "", "requirement panel");
  const heading = node("div", "", "requirement-heading");
  heading.append(node("code", requirement.code), statusBadge(requirement));
  const criteria = node("ul", "", "criteria");
  for (const item of requirement.acceptance_criteria) {
    const row = node("li");
    row.append(node("code", item.code), node("span", item.description));
    criteria.append(row);
  }
  article.append(heading, node("h3", requirement.title), node("p", requirement.description),
    node("h4", "Criterios de aceptación"), criteria);
  return article;
}

export {icon, list, node, pending, renderCase, renderRequirementCard, stateLabels};
