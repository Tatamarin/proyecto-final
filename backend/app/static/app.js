const $ = (id) => document.getElementById(id);
const projects = $("projects");
const needs = $("needs");
const stateLabels = {
  GENERATED: "Generado", IN_REVIEW: "En revisión", APPROVED: "Aprobado", REJECTED: "Rechazado",
};
const typeLabels = {positive: "Positivo", negative: "Negativo", boundary: "De frontera"};
const pending = test => ["GENERATED", "IN_REVIEW"].includes(test.status);
let busy = false;
let feedbackTimer;
let needRows = [];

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

async function request(path, method = "GET", body) {
  const response = await fetch(path, {
    method,
    ...(body && {headers: {"Content-Type": "application/json"}, body: JSON.stringify(body)}),
  });
  if (response.ok) return response.json();
  const payload = await response.json().catch(() => ({}));
  const detail = typeof payload.detail === "string" ? payload.detail
    : payload.detail?.map?.(entry => entry.msg).join(". ");
  throw new Error(detail || "La solicitud no pudo completarse.");
}

function node(tag, text, className) {
  const element = document.createElement(tag);
  element.textContent = text ?? "";
  if (className) element.className = className;
  return element;
}

function button(label, action, secondary = false) {
  const element = node("button", label, secondary ? "secondary" : undefined);
  element.type = "button";
  element.addEventListener("click", () => run(action));
  return element;
}

async function run(action) {
  if (busy) return;
  busy = true;
  clearTimeout(feedbackTimer);
  const feedback = $("feedback");
  feedback.classList.remove("error");
  feedback.textContent = "";
  $("project-error").textContent = "";
  document.querySelectorAll(".generation-error").forEach(message => { message.hidden = true; });
  document.querySelector("main").setAttribute("aria-busy", "true");
  const disabled = [...document.querySelectorAll("button:not(:disabled), select:not(:disabled)")];
  disabled.forEach(control => { control.disabled = true; });
  try {
    const message = await action();
    if (message) {
      feedback.textContent = message;
      feedbackTimer = setTimeout(() => { feedback.textContent = ""; }, 3200);
    }
  } catch (error) {
    const target = $("project-dialog").open ? $("project-error") : feedback;
    target.classList.add("error");
    target.textContent = error.message;
  } finally {
    disabled.forEach(control => { control.disabled = false; });
    syncControls();
    document.querySelector("main").removeAttribute("aria-busy");
    busy = false;
  }
}

function bindGeneration(trigger, loading, errorMessage, generate, results) {
  const label = trigger.textContent;
  trigger.addEventListener("click", () => run(async () => {
    trigger.setAttribute("aria-busy", "true");
    trigger.textContent = "Generando…";
    loading.hidden = false;
    if (results) results.hidden = true;
    try {
      return await generate();
    } catch (error) {
      errorMessage.textContent = error.message;
      errorMessage.hidden = false;
    } finally {
      trigger.removeAttribute("aria-busy");
      trigger.textContent = label;
      loading.hidden = true;
      if (results) results.hidden = false;
    }
  }));
}

function syncControls() {
  const hasProject = Boolean(projects.value);
  $("save-need").disabled = !hasProject;
  $("evidence").disabled = !hasProject;
  projects.disabled = projects.options.length < 2;
  needs.disabled = needRows.length < 2;
  $("generate").disabled = !needs.value || $("requirements").dataset.hasRequirements === "true";
}

function showView(matrix) {
  $("work").hidden = matrix;
  $("matrix-panel").hidden = !matrix;
  $("review").hidden = matrix || $("requirements").dataset.hasRequirements !== "true";
  $("work-view").setAttribute("aria-pressed", String(!matrix));
  $("matrix-view").setAttribute("aria-pressed", String(matrix));
}

$("work-view").addEventListener("click", () => showView(false));
$("matrix-view").addEventListener("click", () => showView(true));

function showNeedForm(open) {
  $("new-need").hidden = !open;
  $("active-need").hidden = open;
  $("add-need").hidden = open;
  $("cancel-need").hidden = !needs.value;
}

$("add-need").addEventListener("click", () => {
  showNeedForm(true);
  $("description").focus();
});
$("cancel-need").addEventListener("click", () => showNeedForm(false));

function showDescription(expanded) {
  const description = needRows.find(row => String(row.id) === needs.value)?.description || "";
  const limit = 300;
  $("need-text").textContent = expanded || description.length <= limit
    ? description : `${description.slice(0, limit).trimEnd()}…`;
  $("expand-need").hidden = description.length <= limit;
  $("expand-need").textContent = expanded ? "Leer menos" : "Leer más";
  $("expand-need").setAttribute("aria-expanded", String(expanded));
}

$("expand-need").addEventListener("click", () => {
  showDescription($("expand-need").getAttribute("aria-expanded") !== "true");
});

async function loadProjects(selectedId, needId) {
  const rows = await request("/api/projects");
  projects.replaceChildren(...rows.map(row => new Option(row.name, row.id)));
  const selected = rows.find(row => String(row.id) === String(selectedId));
  if (selected) projects.value = selected.id;
  await loadNeeds(selected ? needId : null);
}

async function loadNeeds(selectedId) {
  needRows = projects.value ? await request(`/api/projects/${projects.value}/needs`) : [];
  needs.replaceChildren(...needRows.map(row => new Option(`#${row.id} · ${row.description.slice(0, 75)}`, row.id)));
  needs.value = selectedId || "";
  await refresh();
}

function selectDefaultNeed(trace) {
  if (needs.value || !needRows.length) return;
  // La API lista las necesidades por ID ascendente. Priorizar las que ya tienen casos.
  const byId = new Map(trace.map(row => [String(row.need_id), row.requirements]));
  const newest = Array.from(needs.options).reverse();
  const selected = newest.find(option => byId.get(option.value)?.some(row => row.tests.length))
    ?? newest.find(option => byId.get(option.value)?.length)
    ?? newest[0];
  needs.value = selected.value;
}

function list(tag, rows) {
  const element = node(tag);
  rows.forEach(row => element.append(node("li", row)));
  return element;
}

function reviewData() {
  const input = $("reviewer");
  const reviewer = input.value.trim();
  if (!reviewer) {
    input.focus();
    throw new Error("Falta el código de revisor.");
  }
  return {reviewer, reason: $("reason").value.trim() || null};
}

async function decide(url, action) {
  await request(`${url}/decision/${action}`, "POST", reviewData());
  $("reason").value = "";
  await refresh();
  return action === "approve" ? "Aprobación registrada." : "Rechazo registrado.";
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
  const actions = node("div", "", "actions");
  const url = `/api/tests/${test.id}`;
  if (test.status !== "APPROVED") actions.append(button("Aprobar caso", () => decide(url, "approve")));
  if (test.status !== "REJECTED") actions.append(button("Rechazar caso", () => decide(url, "reject"), true));
  detail.append(actions);
  entry.append(summary, detail);
  return entry;
}

function showReviewCounts(cases) {
  const remaining = cases.filter(pending).length;
  const accepted = cases.filter(test => test.status === "APPROVED").length;
  const rejected = cases.filter(test => test.status === "REJECTED").length;
  $("case-review").hidden = !cases.length;
  const count = (n, label) => `${n} ${label}${n === 1 ? "" : "s"}`;
  $("review-count").replaceChildren(
    node("strong", count(cases.length, "caso")),
    node("span", count(remaining, "pendiente"), "pending"),
    node("span", count(accepted, "aprobado"), "approved"),
    node("span", count(rejected, "rechazado"), "rejected"),
  );
  $("next-pending").hidden = !remaining;
}

function openCase(entry) {
  showView(false);
  entry.open = true;
  entry.querySelector("summary").focus({preventScroll: true});
  entry.scrollIntoView({block: "start"});
}

function openLinkedCase() {
  const entry = document.getElementById(location.hash.slice(1));
  if (entry?.matches("details.case")) openCase(entry);
}

window.addEventListener("hashchange", openLinkedCase);

$("next-pending").addEventListener("click", () => {
  const entries = [...document.querySelectorAll('.case[data-pending="true"]')];
  if (!entries.length) return;
  const current = entries.findIndex(entry => entry.open);
  const next = entries[(current + 1) % entries.length];
  document.querySelectorAll(".case[open]").forEach(entry => { entry.open = false; });
  history.replaceState(null, "", `#${next.id}`);
  openCase(next);
});

function inputField(label, control, value, options = {}) {
  const wrapper = node("label", label);
  control.value = value;
  Object.assign(control, options);
  wrapper.append(control);
  return wrapper;
}

function editor(requirement) {
  const details = node("details", "", "editor");
  const summary = node("summary", "Editar requisito");
  summary.prepend(icon("edit"));
  details.append(summary);
  const title = node("input");
  const description = node("textarea");
  const criteria = requirement.acceptance_criteria.map(item => ({...item, input: node("textarea")}));
  const form = node("form");
  const save = node("button", "Guardar cambios");
  form.append(
    inputField("Título", title, requirement.title, {required: true, minLength: 3, maxLength: 200}),
    inputField("Descripción", description, requirement.description, {required: true, minLength: 10, maxLength: 10000, rows: 3}),
    ...criteria.map(item => inputField(item.code, item.input, item.description,
      {required: true, minLength: 5, maxLength: 2000, rows: 2})),
    save,
  );
  form.addEventListener("submit", event => {
    event.preventDefault();
    run(async () => {
      await request(`/api/requirements/${requirement.id}`, "PUT", {
        ...reviewData(),
        type: requirement.type, priority: requirement.priority,
        title: title.value, description: description.value,
        acceptance_criteria: criteria.map(item => ({code: item.code, description: item.input.value})),
      });
      $("reason").value = "";
      await refresh();
      return "Cambios guardados.";
    });
  });
  details.append(form);
  return details;
}

function appendTestGeneration(actions, requirement, url) {
  const trigger = node("button", "Generar casos de prueba", "generate-tests");
  trigger.type = "button";
  const loading = node("div", "", "generation-loading");
  loading.setAttribute("role", "status");
  loading.hidden = true;
  loading.textContent = `Generando casos de prueba… · ${requirement.code}`;
  const error = node("p", "", "generation-error");
  error.setAttribute("role", "alert");
  error.hidden = true;
  bindGeneration(trigger, loading, error, async () => {
    const data = await request(`${url}/generate-tests`, "POST");
    await refresh();
    const count = data.count === 1 ? "1 caso generado" : `${data.count} casos generados`;
    return `${count}.`;
  });
  actions.append(trigger, loading, error);
}

function renderRequirement(requirement, cases) {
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
  const url = `/api/requirements/${requirement.id}`;
  const actions = node("div", "", "actions");
  if (!cases.length) {
    article.append(editor(requirement));
    if (requirement.status !== "APPROVED") actions.append(button("Aprobar requisito", () => decide(url, "approve")));
    if (requirement.status !== "REJECTED") actions.append(button("Rechazar requisito", () => decide(url, "reject"), true));
    if (requirement.status === "APPROVED") appendTestGeneration(actions, requirement, url);
  }
  if (cases.length) article.append(node("h4", "Casos de prueba"), ...cases.map(renderCase));
  else article.append(actions);
  return article;
}

function caseLink(needId, test) {
  const link = node("a", test.code, `case-link ${test.status.toLowerCase()}`);
  const url = new URL(location.href);
  url.searchParams.set("necesidad", needId);
  url.hash = `caso-${test.id}`;
  link.href = url;
  link.title = `${test.title} · ${stateLabels[test.status]}`;
  link.setAttribute("aria-label", `${test.code} · ${link.title}`);
  link.addEventListener("click", event => {
    if (event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
    event.preventDefault();
    run(async () => {
      if (String(needId) !== needs.value) {
        needs.value = needId;
        $("generation").replaceChildren();
        await refresh();
      }
      history.replaceState(null, "", url);
      openLinkedCase();
    });
  });
  return link;
}

function renderTrace(trace, metrics) {
  const table = $("trace");
  table.replaceChildren();
  trace.forEach(need => need.requirements.forEach(requirement => {
    requirement.acceptance_criteria.forEach(criterion => {
      const row = node("tr");
      const source = node("td");
      const code = node("code", requirement.code);
      code.title = requirement.title;
      source.append(code, node("small", `#${need.need_id} · ${stateLabels[requirement.status]}`));
      const criterionCell = node("td", criterion.code);
      criterionCell.title = criterion.description;
      const relevant = requirement.tests.filter(test => test.acceptance_criteria_codes.includes(criterion.code));
      const links = node("td");
      if (relevant.length) links.append(...relevant.map(test => caseLink(need.need_id, test)));
      else links.textContent = "—";
      row.append(source, criterionCell, links);
      table.append(row);
    });
  }));
  if (!table.childElementCount) {
    const row = node("tr");
    const cell = node("td", "Sin requisitos");
    cell.colSpan = 3;
    row.append(cell);
    table.append(row);
  }
  const indicators = metrics.quality_indicators;
  const summary = $("metrics");
  summary.replaceChildren();
  const values = [
    ["Requisitos aprobados con casos", metrics.approved_requirements, indicators.requirement_traceability_pct],
    ["Criterios cubiertos", table.querySelector("td:not([colspan])"), indicators.acceptance_criteria_coverage_pct],
    ["Integridad de enlaces", metrics.test_cases, indicators.traceability_integrity_pct],
  ];
  for (const [label, available, value] of values) {
    const item = node("div");
    const bar = node("progress");
    bar.max = 100;
    bar.value = available ? value : 0;
    bar.setAttribute("aria-hidden", "true");
    item.append(node("span", label), node("strong", available ? `${value} %` : "—"), bar);
    summary.append(item);
  }
}

function syncLocation() {
  const url = new URL(location.href);
  if (url.searchParams.get("proyecto") !== projects.value ||
      url.searchParams.get("necesidad") !== needs.value) url.hash = "";
  for (const [key, value] of [["proyecto", projects.value], ["necesidad", needs.value]]) {
    if (value) url.searchParams.set(key, value);
    else url.searchParams.delete(key);
  }
  history.replaceState(null, "", url);
}

async function refresh() {
  const target = $("requirements");
  $("start").hidden = Boolean(projects.value);
  $("workspace").hidden = !projects.value;
  if (!projects.value) {
    syncLocation();
    return;
  }
  $("project-title").textContent = projects.selectedOptions[0].text;
  const path = `/api/projects/${projects.value}`;
  const [requirements, trace, metrics] = await Promise.all([
    request(`${path}/requirements`), request(`${path}/traceability`), request(`${path}/metrics`),
  ]);
  selectDefaultNeed(trace);
  syncLocation();
  const selected = requirements.filter(row => row.need_id === Number(needs.value));
  const cases = await Promise.all(selected.map(row => request(`/api/requirements/${row.id}/tests`)));
  showReviewCounts(cases.flat());
  target.dataset.hasRequirements = String(Boolean(selected.length));
  target.replaceChildren(...selected.map((row, index) => renderRequirement(row, cases[index])));
  $("need-title").textContent = `Necesidad #${needs.value}`;
  showDescription(false);
  showNeedForm(!needs.value);
  $("total").textContent = selected.length;
  $("total").hidden = !selected.length;
  $("generate-panel").hidden = Boolean(selected.length);
  $("generate").hidden = !needs.value;
  $("no-need").hidden = Boolean(needs.value);
  showView(false);
  renderTrace(trace, metrics);
}

projects.addEventListener("change", () => run(async () => {
  $("generation").replaceChildren();
  $("description").value = "";
  $("reason").value = "";
  await loadNeeds();
}));
needs.addEventListener("change", () => run(async () => {
  $("generation").replaceChildren();
  $("reason").value = "";
  await refresh();
}));

const dialog = $("project-dialog");
document.querySelectorAll("[data-new-project]").forEach(trigger => {
  trigger.addEventListener("click", () => {
    $("project-error").textContent = "";
    dialog.showModal();
  });
});
$("cancel-project").addEventListener("click", () => dialog.close());
$("new-project").addEventListener("submit", event => {
  event.preventDefault();
  run(async () => {
    const name = $("project-name").value.trim();
    if (!name) throw new Error("Escribe un nombre para el proyecto.");
    const project = await request("/api/projects", "POST", {name});
    dialog.close();
    $("project-name").value = "";
    $("description").value = "";
    $("reason").value = "";
    $("generation").replaceChildren();
    await loadProjects(project.id);
    $("description").focus();
  });
});
$("new-need").addEventListener("submit", event => {
  event.preventDefault();
  run(async () => {
    const need = await request(`/api/projects/${projects.value}/needs`, "POST", {description: $("description").value});
    $("description").value = "";
    $("reason").value = "";
    $("generation").replaceChildren();
    await loadNeeds(need.id);
    $("generate-panel").scrollIntoView({block: "nearest"});
  });
});

async function generateRequirements() {
  const result = await request(`/api/needs/${needs.value}/generate-requirements`, "POST");
  $("generation").replaceChildren();
  if (result.ambiguities.length) $("generation").append(node("p", "Ambigüedades"), list("ul", result.ambiguities));
  if (result.missing_information.length) $("generation").append(node("p", "Información faltante"), list("ul", result.missing_information));
  await refresh();
  return result.count === 1 ? "1 requisito generado." : `${result.count} requisitos generados.`;
}

bindGeneration($("generate"), $("requirements-loading"), $("generation-error"), generateRequirements, $("requirements"));
$("evidence").addEventListener("click", () => run(async () => {
  const id = projects.value;
  const data = await request(`/api/projects/${id}/evidence`);
  const blob = new Blob([JSON.stringify(data, null, 2) + "\n"], {type: "application/json"});
  const url = URL.createObjectURL(blob);
  const link = node("a");
  link.href = url;
  link.download = `sdlc-ai-proyecto-${id}.json`;
  document.body.append(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}));
run(async () => {
  const runtime = await request("/api/runtime");
  $("provider-status").textContent = runtime.mode === "live" ? runtime.configured_model : "Modo demo";
  $("provider-status").classList.toggle("demo", runtime.mode !== "live");
  const params = new URLSearchParams(location.search);
  await loadProjects(params.get("proyecto"), params.get("necesidad"));
  openLinkedCase();
});
