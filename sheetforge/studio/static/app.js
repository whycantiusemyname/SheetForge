"use strict";
const $ = (id) => document.getElementById(id);
let token = "",
  examples = [],
  revision = 0,
  schema = null,
  busy = false;
const el = (tag, text) => {
  const node = document.createElement(tag);
  if (text !== undefined) node.textContent = text;
  return node;
};
function invalidate() {
  revision++;
  $("result").hidden = true;
  $("download").hidden = true;
  $("download").removeAttribute("href");
  $("error").hidden = true;
  $("position").textContent = "";
}
function lines() {
  $("lines").textContent = $("source")
    .value.split("\n")
    .map((_, i) => i + 1)
    .join("\n");
}
function error(info) {
  $("result").hidden = true;
  $("download").hidden = true;
  $("error").hidden = false;
  $("error").textContent =
    typeof info === "string"
      ? info
      : `${info.kind}: ${info.message}\n${info.hint}`;
  if (info.line) {
    const parts = $("source").value.split("\n");
    const start = parts
      .slice(0, info.line - 1)
      .reduce((n, l) => n + l.length + 1, 0);
    $("source").focus();
    $("source").setSelectionRange(
      start,
      start + (parts[info.line - 1] || "").length,
    );
    $("position").textContent =
      `Line ${info.line}, UTF-8 column ${info.column}`;
  }
}
async function post(path, data) {
  const body = JSON.stringify(data);
  if (new Blob([body]).size > 1048576)
    throw "The request exceeds 1 MiB. Reduce the source or input arrays.";
  const response = await fetch(path, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      "X-SheetForge-Token": token,
    },
    body,
  });
  const result = await response.json();
  if (!response.ok) throw result.error;
  return result;
}
function zero(port, axis = 0) {
  if (axis < port.shape.length)
    return Array.from({ length: port.shape[axis] }, () => zero(port, axis + 1));
  return port.kind === "Text" ? "" : port.kind === "Bool" ? false : 0;
}
function form(info, values = {}) {
  if (
    !info.outputs.some(
      (p) => p.name === $("bitmap").value.trim() && p.shape.length === 2,
    )
  )
    $("bitmap").value = "";
  schema = info;
  $("function").textContent = info.name;
  $("inputs").replaceChildren();
  for (const port of info.inputs) {
    const label = el("label", port.name);
    label.append(el("small", port.type));
    const input = el(port.shape.length ? "textarea" : "input");
    input.dataset.name = port.name;
    input.dataset.text = String(port.kind === "Text" && !port.shape.length);
    const value = Object.hasOwn(values, port.name)
      ? values[port.name]
      : zero(port);
    input.value = input.dataset.text === "true" ? value : JSON.stringify(value);
    input.addEventListener("input", invalidate);
    label.append(input);
    $("inputs").append(label);
  }
}
function values() {
  const result = {};
  for (const node of $("inputs").querySelectorAll("input,textarea")) {
    try {
      result[node.dataset.name] =
        node.dataset.text === "true" ? node.value : JSON.parse(node.value);
    } catch {
      throw `Input ${node.dataset.name}: enter valid JSON (integers, true/false or arrays).`;
    }
  }
  return result;
}
async function inspect(defaults) {
  const rev = revision;
  try {
    const info = await post("/api/inspect", { source: $("source").value });
    if (rev === revision) form(info, defaults);
  } catch (err) {
    if (rev === revision) error(err);
  }
}
function flattenRows(value, coords = []) {
  if (!Array.isArray(value[0])) return [[coords, value]];
  return value.flatMap((v, i) => flattenRows(v, [...coords, i]));
}
function display(result) {
  $("result").hidden = false;
  $("status").textContent =
    result.status +
    (result.fault ? ` · ${result.fault.origin} ${result.fault.message}` : "");
  $("outputs").replaceChildren();
  for (const port of result.interface.outputs) {
    if (!Object.hasOwn(result.outputs, port.name)) continue;
    const value = result.outputs[port.name],
      section = el("div");
    section.className = "output";
    section.append(el("strong", `${port.name} · ${port.type}`));
    if (port.name === $("bitmap").value.trim() && port.shape.length === 2) {
      const canvas = el("canvas"),
        scale = 8;
      canvas.width = port.shape[1] * scale;
      canvas.height = port.shape[0] * scale;
      const ctx = canvas.getContext("2d");
      ctx.fillStyle = "white";
      ctx.fillRect(0, 0, canvas.width, canvas.height);
      ctx.fillStyle = "#111";
      value.forEach((row, y) =>
        row.forEach((v, x) => {
          if (v === 1 || v === true)
            ctx.fillRect(x * scale, y * scale, scale, scale);
        }),
      );
      section.append(canvas);
    } else if (Array.isArray(value)) {
      const table = el("table");
      const rows =
        port.shape.length === 1
          ? value.map((v, i) => [[i], [v]])
          : flattenRows(value);
      rows.slice(0, 256).forEach(([coord, row]) => {
        const tr = el("tr");
        tr.append(el("th", `[${coord.join(",")}]`));
        row.forEach((v) => tr.append(el("td", String(v))));
        table.append(tr);
      });
      section.append(table);
      if (rows.length > 256)
        section.append(
          el(
            "p",
            `Preview shows 256 of ${rows.length} rows; the workbook contains every row.`,
          ),
        );
    } else
      section.append(
        el(
          "pre",
          typeof value === "string" ? JSON.stringify(value) : String(value),
        ),
      );
    $("outputs").append(section);
  }
  const c = result.cost;
  $("metrics").textContent =
    `${c.formulas.toLocaleString()} formulas · ${c.helper_rows.toLocaleString()} helper rows\n${c.expanded_visits.toLocaleString()} expanded visits · ${result.steps.toLocaleString()} visits for these inputs\n${result.elapsed_s}s · helpers ${c.helper_formulas} / results ${c.result_formulas} / bitmap ${c.bitmap_formulas}\nLargest source locations:\n${c.hotspots.map((h) => `${h.origin}: ${h.rows} rows, ${h.formulas} formulas`).join("\n")}`;
  if (result.download) {
    $("download").href = result.download;
    $("download").hidden = false;
    $("download").download = "SheetForge.xlsx";
  }
}
async function run(mode) {
  if (busy) return;
  invalidate();
  const rev = revision;
  busy = true;
  $("example").disabled = $("sync").disabled = true;
  $("preview").disabled = $("export").disabled = true;
  $("busy").textContent =
    mode === "export"
      ? "Compiling native formulas and auditing the workbook…"
      : "Computing IR and planning the workbook…";
  try {
    const info = await post("/api/inspect", { source: $("source").value });
    if (rev !== revision) return;
    if (
      !schema ||
      JSON.stringify(info.inputs) !== JSON.stringify(schema.inputs)
    ) {
      form(info);
      throw "The signature changed. Check the generated inputs, then compile again.";
    }
    schema = info;
    $("function").textContent = info.name;
    const data = {
      source: $("source").value,
      values: values(),
      steps: $("steps").value ? Number($("steps").value) : null,
      max_rows: $("maxRows").value ? Number($("maxRows").value) : null,
      bitmap: $("bitmap").value.trim() || null,
    };
    const result = await post(`/api/${mode}`, data);
    if (rev === revision) display(result);
  } catch (err) {
    if (rev === revision) error(err);
  } finally {
    busy = false;
    $("example").disabled = $("sync").disabled = false;
    $("preview").disabled = $("export").disabled = false;
    $("busy").textContent =
      rev === revision
        ? ""
        : "Source or inputs changed. Compile again for the current version.";
  }
}
$("source").addEventListener("input", () => {
  invalidate();
  lines();
});
$("source").addEventListener("scroll", () => {
  $("lines").scrollTop = $("source").scrollTop;
});
$("source").addEventListener("keydown", (e) => {
  if (e.key === "Tab") {
    e.preventDefault();
    const s = e.target,
      start = s.selectionStart,
      end = s.selectionEnd;
    s.setRangeText("    ", start, end, "end");
    invalidate();
    lines();
  }
});
for (const id of ["steps", "maxRows", "bitmap"])
  $(id).addEventListener("input", invalidate);
$("sync").addEventListener("click", () => {
  const defaults = schema
    ? (() => {
        try {
          return values();
        } catch {
          return {};
        }
      })()
    : {};
  invalidate();
  inspect(defaults);
});
$("preview").addEventListener("click", () => run("preview"));
$("export").addEventListener("click", () => run("export"));
async function choose() {
  const example = examples.find((e) => e.id === $("example").value);
  invalidate();
  $("source").value = example.source;
  $("steps").value = example.steps || "";
  $("maxRows").value = "";
  $("bitmap").value = example.bitmap || "";
  lines();
  await inspect(example.values);
}
$("example").addEventListener("change", choose);
fetch("/api/config")
  .then((r) => r.json())
  .then((config) => {
    token = config.token;
    examples = config.examples;
    for (const item of examples) {
      const option = el("option", item.title);
      option.value = item.id;
      $("example").append(option);
    }
    choose();
  })
  .catch(() =>
    error(
      "The local service is unavailable. Restart python -m sheetforge.studio and reload.",
    ),
  );
