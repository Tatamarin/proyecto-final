import {node, renderCase, renderRequirementCard} from "./artifacts.js";

// Las letras corresponden a los dos proyectos documentados. Los IDs pueden
// reutilizarse al reiniciar la base local, por lo que también se coteja el nombre.
const sources = [
  {annex: "D", id: 3, name: "Portal de afiliados · Recuperación de acceso", needId: 4},
  {annex: "E", id: 4, name: "Gestión académica · Entrega de trabajos", needId: 5},
];
const studyModel = "gpt-4o-mini-2024-07-18";
const $ = id => document.getElementById(id);
const format = new Intl.NumberFormat("es-CO", {maximumFractionDigits: 2, useGrouping: false});
const number = value => value == null ? "—" : format.format(value);
const actionNames = {APPROVED: "Aprobado", REJECTED: "Rechazado", EDIT: "Editado"};

function selectAnnex() {
  const links = [...document.querySelectorAll("nav a")];
  const selected = links.find(link => link.hash === location.hash) ?? links[0];
  for (const link of links) {
    $(link.hash.slice(1)).hidden = link !== selected;
    if (link === selected) link.setAttribute("aria-current", "page");
    else link.removeAttribute("aria-current");
  }
}

function link(text, href) {
  const anchor = node("a", text);
  anchor.href = href;
  return anchor;
}

function reviewHistory(parent, reviews) {
  for (const review of reviews) {
    const decision = actionNames[review.action] ?? review.action;
    const reason = review.reason ? `. ${review.reason}` : "";
    parent.append(node("p", `${decision} por ${review.reviewer}${reason}`, "review-note"));
  }
}

function renderProject(target, data) {
  const {project, needs, metrics, requirements, test_cases, reviews} = data;
  const count = (n, label) => `${n} ${label}${n === 1 ? "" : "s"}`;
  target.append(node("p", `Proyecto ${project.id} · ${count(metrics.requirements, "requisito")} · ${count(metrics.acceptance_criteria, "criterio")} · ${count(metrics.test_cases, "caso")} de prueba`));
  for (const need of needs) {
    const title = node("div", "", "need");
    title.append(node("p", `Necesidad #${need.id}`, "caption"), node("p", need.description, "description"));
    target.append(title);
    const rows = requirements.filter(row => row.need_id === need.id);
    if (!rows.length) target.append(node("p", "Sin requisitos generados."));
    for (const req of rows) {
      const card = renderRequirementCard(req);
      reviewHistory(card, reviews.filter(review => review.requirement_id === req.id));
      const tests = test_cases.filter(test => test.requirement_id === req.id);
      if (tests.length) card.append(node("h4", "Casos de prueba"));
      else card.append(node("p", "Sin casos de prueba generados.", "review-note"));
      for (const test of tests) {
        const entry = renderCase(test);
        reviewHistory(entry.querySelector(".case-body"), reviews.filter(review => review.test_case_id === test.id));
        card.append(entry);
      }
      target.append(card);
    }

    const views = node("article", "", "panel views");
    const label = node("div");
    label.append(node("h3", `Proyecto ${project.id} · Necesidad #${need.id}`), node("p", need.description));
    const path = `/?proyecto=${project.id}&necesidad=${need.id}`;
    views.append(label, link("Requisitos y casos", path), link("Matriz del proyecto", `${path}&vista=matriz`));
    $("F").append(views);
  }
}

function table(title, headings, rows, totals) {
  const wrap = node("div", "", "panel table-wrap");
  const grid = node("table");
  grid.setAttribute("aria-label", title);
  const head = grid.createTHead().insertRow();
  for (const label of headings) head.append(node("th", label));
  function addRow(parent, values) {
    const row = parent.insertRow();
    for (const cell of values) row.insertCell().append(cell);
  }
  const body = grid.createTBody();
  for (const row of rows) addRow(body, row);
  if (totals) addRow(grid.createTFoot(), totals);
  wrap.append(grid);
  $("G").append(node("h3", title), wrap);
}

function renderMetrics(records) {
  const calls = records.flatMap(data => data.executions.map(call => ({...call, project: data.project.id})));
  calls.sort((a, b) => a.id - b.id);
  const countCases = call => call.output?.test_cases?.length ?? 0;
  const sum = field => calls.every(call => call[field] != null)
    ? number(calls.reduce((acc, call) => acc + call[field], 0)) : "—";
  const batches = calls.filter(call => call.agent_type === "TESTING");
  const cases = batches.reduce((acc, call) => acc + countCases(call), 0);
  const ms = batches.reduce((acc, call) => acc + call.execution_time_ms, 0);
  const rows = calls.map(call => {
    const agent = call.agent_type === "REQUIREMENTS" ? "Requisitos" : "Pruebas";
    const count = call.agent_type === "TESTING" ? countCases(call) : null;
    return [`#${call.id}`, `${call.project} / ${call.need_id}`, agent, call.model, call.prompt_version ?? "—",
      number(call.execution_time_ms),
      number(call.input_tokens), number(call.output_tokens), number(count), count ? number(call.execution_time_ms / count) : "—"];
  });
  if (calls.length) {
    table("Solicitudes al modelo", ["ID", "Proyecto / necesidad", "Agente", "Modelo", "Versión de instrucciones", "Tiempo (ms)",
      "Tokens de entrada", "Tokens de salida", "Casos", "Media (ms/caso)"], rows,
      [`Total (${calls.length})`, "", "", "", "", sum("execution_time_ms"), sum("input_tokens"),
        sum("output_tokens"), cases, cases ? number(ms / cases) : "—"]);
  } else {
    $("G").append(node("p", "Sin ejecuciones exitosas del modelo del estudio."));
  }

  const ratio = (a, b) => b ? `${a}/${b} (${number(100 * a / b)} %)` : "—";
  function indicators(name, m) {
    return [name, ratio(m.complete_requirements, m.requirements), ratio(m.traced_requirements, m.approved_requirements),
      ratio(m.covered_acceptance_criteria, m.acceptance_criteria), ratio(m.valid_test_links, m.test_cases)];
  }
  const total = {};
  for (const {metrics} of records) {
    for (const [key, value] of Object.entries(metrics)) {
      if (typeof value === "number") total[key] = (total[key] ?? 0) + value;
    }
  }
  table("Indicadores actuales", ["Proyecto", "Requisitos completos", "Aprobados con casos", "Criterios cubiertos", "Casos con enlace válido"],
    records.map(data => indicators(`#${data.project.id}`, data.metrics)), indicators("Total disponible", total));
  $("G").append(node("p", "El guion indica que el valor no aplica o no está disponible."));
  const files = node("div", "", "downloads");
  for (const {project} of records) {
    files.append(link(`Descargar JSON del proyecto ${project.id}`, `/api/projects/${project.id}/evidence`));
  }
  $("G").append(files);
}

// La API devuelve todo el proyecto. El informe solo incluye la necesidad
// seleccionada y los artefactos vinculados a sus llamadas al modelo del estudio.
function studyData(data, need) {
  const executions = data.executions.filter(call => call.need_id === need.id &&
    call.model === studyModel && call.status === "SUCCESS");
  const ids = new Set(executions.map(call => call.id));
  const requirements = data.requirements.filter(req => req.need_id === need.id && ids.has(req.execution_id));
  const reqIds = new Set(requirements.map(req => req.id));
  const test_cases = data.test_cases.filter(test => reqIds.has(test.requirement_id) && ids.has(test.execution_id));
  const approved = requirements.filter(req => req.status === "APPROVED");
  const byReq = new Map(requirements.map(req => [req.id, new Set()]));
  for (const test of test_cases) {
    for (const code of test.acceptance_criteria_codes) byReq.get(test.requirement_id).add(code);
  }
  const metrics = {
    requirements: requirements.length,
    complete_requirements: requirements.filter(req => req.title.trim() && req.description.trim() && req.acceptance_criteria.length).length,
    approved_requirements: approved.length,
    traced_requirements: approved.filter(req => byReq.get(req.id).size).length,
    acceptance_criteria: requirements.reduce((sum, req) => sum + req.acceptance_criteria.length, 0),
    covered_acceptance_criteria: requirements.reduce((sum, req) =>
      sum + req.acceptance_criteria.filter(criterion => byReq.get(req.id).has(criterion.code)).length, 0),
    test_cases: test_cases.length,
    valid_test_links: test_cases.filter(test => approved.some(req => req.id === test.requirement_id)).length,
  };
  return {project: data.project, needs: [need], reviews: data.reviews, requirements, test_cases, executions, metrics};
}

async function load({id, name, needId}) {
  const response = await fetch(`/api/projects/${id}/evidence`, {cache: "no-store"});
  if (!response.ok) throw new Error("No se pudo consultar el proyecto.");
  const data = await response.json();
  const need = data.needs?.find(row => row.id === needId && row.project_id === id);
  if (data.project.id !== id || data.project.name !== name || !need) {
    throw new Error("Los datos no corresponden al proyecto del informe.");
  }
  return studyData(data, need);
}

selectAnnex();
window.addEventListener("hashchange", selectAnnex);
const results = await Promise.allSettled(sources.map(load));
const available = [];
results.forEach((result, i) => {
  const {id, annex} = sources[i];
  if (result.status === "fulfilled") {
    renderProject($(annex), result.value);
    available.push(result.value);
  } else {
    for (const page of [annex, "F", "G"]) {
      $(page).append(node("p", `El proyecto ${id} del informe no está disponible.`, "unavailable"));
    }
  }
});
if (available.length) renderMetrics(available);
$("loading").hidden = true;
