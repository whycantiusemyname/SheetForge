"use strict";
const $ = (id) => document.getElementById(id);
const el = (tag, text, cls) => {
  const n = document.createElement(tag);
  if (text !== undefined) n.textContent = text;
  if (cls) n.className = cls;
  return n;
};
const paths = {
  qr_v3:
    "M3 3H9V9H3ZM15 3H21V9H15ZM3 15H9V21H3ZM14 14H17V17H14ZM21 14V17M14 21H17M21 21H21.1",
  weighted: "M4 20V13H8V20ZM10 20V4H14V20ZM16 20V9H20V20Z",
  routes:
    "M9 6A3 3 0 1 1 3 6A3 3 0 1 1 9 6M15 18A3 3 0 1 1 21 18A3 3 0 1 1 15 18M9 6H17A3 3 0 0 1 17 12H7A3 3 0 0 0 7 18H15",
  diamond: "M12 2L22 12L12 22L2 12ZM12 8L16 12L12 16L8 12Z",
  formula: "M4 20Q8 22 9 17L12 6Q13 2 17 4M6 10H15M14 14L20 20M20 14L14 20",
  rows: "M3 4H21V9H3ZM3 15H21V20H3Z",
  time: "M21 12A9 9 0 1 1 3 12A9 9 0 1 1 21 12M12 6V12L16 14",
  pulse: "M2 12H7L10 4L14 20L17 12H22",
  zoom: "M16 16L22 22M18 10A8 8 0 1 1 2 10A8 8 0 1 1 18 10M6 10H14M10 6V14",
  book: "M12 6Q7 3 2 5V19Q7 17 12 20Q17 17 22 19V5Q17 3 12 6V20",
  library: "M3 4H10V11H3ZM14 4H21V11H14ZM3 15H10V21H3ZM14 15H21V21H14Z",
  down: "M6 9L12 15L18 9",
  arrow: "M3 12H21M15 6L21 12L15 18",
  play: "M6 4L20 12L6 20Z",
  sheet: "M14 2H4V22H20V8ZM14 2V8H20M8 12H16M8 16H16M12 12V19",
  code: "M7 6L1 12L7 18M17 6L23 12L17 18M14 3L10 21",
  reset: "M3 4V10H9M3 10A9 9 0 1 1 5 18",
  copy: "M9 9H21V21H9ZM5 15H3V3H15V5",
  expand: "M9 3H3V9M15 3H21V9M3 15V21H9M21 15V21H15",
  shrink: "M3 9H9V3M15 3V9H21M3 15H9V21M15 21V15H21",
  sync: "M3 4V10H9M3 10A9 9 0 0 1 19 6M21 20V14H15M21 14A9 9 0 0 1 5 18",
  inputs: "M3 5H21V19H3ZM7 9H11M7 14H17",
  settings: "M3 7H8M12 7H21M3 17H13M17 17H21M8 5H12V9H8ZM13 15H17V19H13Z",
  grid: "M3 3H21V21H3ZM3 10H21M10 3V21",
  chart: "M4 19V12M10 19V4M16 19V9M22 19V14",
  shield: "M12 2L21 6V11Q21 18 12 22Q3 18 3 11V6ZM8 12L11 15L16 9",
  close: "M5 5L19 19M19 5L5 19",
  download: "M12 3V15M7 10L12 15L17 10M3 15V21H21V15",
  check: "M4 12L10 18L20 6",
};
const svgNS = "http://www.w3.org/2000/svg";
function icon(name) {
  const svg = document.createElementNS(svgNS, "svg"),
    path = document.createElementNS(svgNS, "path");
  for (const [a, v] of Object.entries({
    viewBox: "0 0 24 24",
    class: "icon",
    fill: "none",
    stroke: "currentColor",
    "stroke-width": "1.8",
    "stroke-linecap": "round",
    "stroke-linejoin": "round",
    "aria-hidden": "true",
  }))
    svg.setAttribute(a, v);
  path.setAttribute("d", paths[name]);
  svg.append(path);
  return svg;
}
document
  .querySelectorAll("[data-icon]")
  .forEach((n) => n.prepend(icon(n.dataset.icon)));

let expiry;
let token = "",
  examples = [],
  revision = 0,
  busy = false,
  schema = null,
  active = null;
const source = $("source"),
  samplePicker = $("example");
const drafts = new Map();
let edited = false;
function markEdited() {
  edited = true;
  invalidate();
}
function badge(text, cls = "") {
  $("status").textContent = text;
  $("status").className = cls;
}
function tab(plan) {
  $("viewPlan").setAttribute("aria-pressed", String(plan));
  $("viewOutput").setAttribute("aria-pressed", String(!plan));
  $("metrics").hidden = !plan;
  $("outputs").hidden = plan;
}
function invalidate() {
  revision++;
  for (const id of ["result", "busy", "error", "download"]) $(id).hidden = true;
  $("download").removeAttribute("href");
  $("export").hidden = false;
  clearTimeout(expiry);
  $("viewOutput").disabled = $("viewPlan").disabled = true;
  tab(false);
  $("empty").hidden = busy;
  badge(busy ? "Working…" : "Edited");
  if (busy) {
    $("busy").hidden = false;
    $("busy").textContent =
      "Finishing the previous request. Its output will be discarded.";
  }
}
function lock(on) {
  busy = on;
  $("presets")
    .querySelectorAll("button")
    .forEach((n) => (n.disabled = on));
  if (!on)
    for (const id of ["preview", "export"]) $(id).classList.remove("running");
  $("result").setAttribute("aria-busy", String(on));
  for (const id of ["sync", "preview", "export", "reset", "example"])
    $(id).disabled = on;
}
function jump(line) {
  const rows = source.value.split("\n");
  const start = rows.slice(0, line - 1).reduce((n, s) => n + s.length + 1, 0);
  source.focus();
  source.setSelectionRange(start, start + (rows[line - 1] || "").length);
  source.scrollTop = Math.max(
    0,
    (line - 4) * parseFloat(getComputedStyle(source).lineHeight),
  );
}
function error(info) {
  $("busy").hidden =
    $("empty").hidden =
    $("result").hidden =
    $("download").hidden =
      true;
  $("error").hidden = false;
  $("error").textContent =
    typeof info === "string"
      ? info
      : [info.message, info.hint].filter(Boolean).join("\n");
  badge(info.kind || "Check input", "fail");
  if (info.line) {
    jump(info.line);
    $("position").textContent =
      "Line " + info.line + ", UTF-8 column " + info.column;
  }
}
function position() {
  const before = source.value.slice(0, source.selectionStart).split("\n");
  $("position").textContent =
    "Ln " + before.length + ", Col " + (Array.from(before.at(-1)).length + 1);
}
function align() {
  $("lines").scrollTop = $("highlight").scrollTop = source.scrollTop;
  $("highlight").scrollLeft = source.scrollLeft;
}
// Token colors are only a reading aid. Python parsing stays on the server.
function paint() {
  const text = source.value,
    count = text.split("\n").length;
  $("modified").hidden = text === active?.source;
  $("linecount").textContent = count + " lines";
  $("lines").textContent = Array.from({ length: count }, (_, i) => i + 1).join(
    "\n",
  );
  const fragment = document.createDocumentFragment();
  const lex =
    /#.*|"(?:\\.|[^"\\\n])*"|'(?:\\.|[^'\\\n])*'|\b(?:0x[\da-fA-F]+|0b[01]+|\d[\d_]*)\b|\b[A-Za-z_]\w*\b/g;
  let at = 0;
  for (const part of text.matchAll(lex)) {
    const word = part[0];
    let cls;
    if (word.startsWith("#")) cls = "comment";
    else if (/^["']/.test(word)) cls = "str";
    else if (/^\d/.test(word)) cls = "num";
    else if (
      /^(def|if|elif|else|while|for|in|and|not|or|return|assert|continue|break|True|False|None|pass)$/.test(
        word,
      )
    )
      cls = "kw";
    else if (
      /^(int|bool|str|tuple|range|len|min|max|abs|ord|chr|sum|zip|enumerate|any|all|reversed)$/.test(
        word,
      )
    )
      cls = "builtin";
    else if (text[part.index + word.length] === "(") cls = "fn";
    if (!cls) continue;
    fragment.append(text.slice(at, part.index), el("span", word, cls));
    at = part.index + word.length;
  }
  fragment.append(text.slice(at) + "\n");
  $("highlight").replaceChildren(fragment);
  align();
  position();
}
let paintFrame;
source.addEventListener("input", () => {
  markEdited();
  cancelAnimationFrame(paintFrame);
  paintFrame = requestAnimationFrame(paint);
});
source.addEventListener("scroll", align);
source.addEventListener("selectionchange", position);
let leaveEditor = false;
source.addEventListener("keydown", (e) => {
  const allowTab = leaveEditor;
  leaveEditor = e.key === "Escape";
  if (e.key !== "Tab" || allowTab || e.isComposing) return;
  const start = source.selectionStart,
    end = source.selectionEnd;
  if (start === end && e.shiftKey) return;
  e.preventDefault();
  if (start === end) source.setRangeText("    ", start, end, "end");
  else {
    // A selection ending at the start of a line excludes that line.
    const text = source.value;
    const first = text.slice(0, start).lastIndexOf("\n") + 1;
    const next = text.indexOf("\n", end - 1);
    const last = next < 0 ? text.length : next;
    const block = text.slice(first, last);
    const edited = e.shiftKey
      ? block.replace(/^(?: {1,4}|\t)/gm, "")
      : block.replace(/^/gm, "    ");
    source.setRangeText(edited, first, last, "select");
  }
  markEdited();
  paint();
});
function expand() {
  const full = document.querySelector(".editor").classList.toggle("full");
  for (const node of document.querySelectorAll("header, .actions, aside, footer"))
    node.inert = full;
  const toggle = $("expand");
  toggle.setAttribute("aria-pressed", String(full));
  toggle.title = full ? "Restore editor (Esc)" : "Expand the editor";
  toggle.setAttribute("aria-label", toggle.title);
  toggle.replaceChildren(icon(full ? "shrink" : "expand"));
  source.focus();
  align();
}
$("expand").onclick = expand;
document.addEventListener("keydown", (e) => {
  if (document.querySelector("dialog[open]")) return;
  if (e.key === "Escape" && document.querySelector(".full")) expand();
  if ((e.ctrlKey || e.metaKey) && e.key === "Enter") {
    e.preventDefault();
    if (document.querySelector(".full")) expand();
    $("preview").click();
  }
});
$("copy").onclick = async () => {
  try {
    await navigator.clipboard.writeText(source.value);
    $("copy").replaceChildren(icon("check"));
    setTimeout(() => $("copy").replaceChildren(icon("copy")), 1400);
  } catch {
    source.focus();
    source.select();
  }
};
for (const [id, target] of [
  ["guide", "help"],
  ["settings", "options"],
  ["reset", "restore"],
]) {
  $(id).onclick = () => $(target).showModal();
}
document
  .querySelectorAll(".close")
  .forEach((n) => (n.onclick = () => n.closest("dialog").close()));
$("viewPlan").onclick = () => tab(true);
$("viewOutput").onclick = () => tab(false);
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
  }).catch(() => {
    throw "Cannot reach the local Studio. Check that the service is running, then retry.";
  });
  if (response.status === 403 || response.status === 503) {
    // A restart on the same local port rotates the session token. Keep edits
    // in this tab and let the user retry instead of replaying a compilation.
    for (let attempt = 0; attempt < 2; attempt++) {
      const reply = await fetch("/api/config", { redirect: "error" }).catch(
        () => null,
      );
      // A pooled connection to the old server closes with a final 503.
      if (reply?.status === 503) continue;
      if (!reply?.ok) break;
      const config = await reply.json().catch(() => null);
      if (typeof config?.token !== "string" || !config.token || config.token === token)
        break;
      token = config.token;
      throw "Studio restarted. Your draft is intact. Retry the operation.";
    }
  }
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
  if (!info.inputs.length)
    $("inputs").append(el("span", "This function takes no inputs.", "sub"));
  for (const port of info.inputs) {
    const label = el("label");
    const heading = el("span", undefined, "input-heading");
    heading.append(el("span", port.name));
    label.append(heading);
    // A single-line input can silently turn a pasted newline into a space.
    const isText = port.kind === "Text" && !port.shape.length;
    const input = el(port.shape.length || isText ? "textarea" : "input");
    input.setAttribute("aria-label", port.name);
    input.dataset.name = port.name;
    input.dataset.text = String(isText);
    if (isText) {
      input.rows = 1;
      input.spellcheck = false;
    }
    const value = Object.hasOwn(values, port.name)
      ? values[port.name]
      : zero(port);
    input.value = input.dataset.text === "true" ? value : JSON.stringify(value);
    input.dataset.type = port.type;
    if (port.kind === "Word") input.dataset.wordBits = String(port.capacity);
    if (values instanceof Map && values.get(port.name)?.type === port.type) {
      input.value = values.get(port.name).raw;
    }
    input.addEventListener("input", () =>
      input.removeAttribute("aria-invalid"),
    );
    input.addEventListener("input", markEdited);
    if (port.shape.length) input.rows = port.shape.length === 1 ? 1 : 3;
    if (input.dataset.text === "true" && port.capacity) {
      const meter = el("span", undefined, "chars");
      const count = () => {
        meter.textContent =
          Array.from(input.value).length + " / " + port.capacity;
        meter.classList.toggle(
          "over",
          Array.from(input.value).length > port.capacity,
        );
      };
      input.addEventListener("input", count);
      count();
      heading.append(meter);
    }
    heading.append(el("small", port.type));
    label.append(input);
    $("inputs").append(label);
  }
}
function values() {
  const result = Object.create(null);
  for (const node of $("inputs").querySelectorAll("input,textarea")) {
    const raw = node.value;
    if (node.dataset.text === "true") {
      result[node.dataset.name] = raw;
      continue;
    }
    // Reject fractions and exponents before JSON.parse can round them.
    if (!/^(?:true|false|[-0-9,\s\[\]])+$/.test(raw)) {
      node.setAttribute("aria-invalid", "true");
      throw `Input ${node.dataset.name}: use integers or booleans. Decimals and exponents are not supported.`;
    }
    const bits = Number(node.dataset.wordBits);
    const min = bits ? 0 : -9999999;
    const max = bits ? 2 ** bits - 1 : 9999999;
    for (const [token] of raw.matchAll(/-?[0-9]+/g)) {
      const n = Number(token);
      if (!Number.isSafeInteger(n) || n < min || n > max) {
        node.setAttribute("aria-invalid", "true");
        throw `Input ${node.dataset.name}: ${node.dataset.type} requires values from ${min} to ${max}.`;
      }
    }
    try {
      result[node.dataset.name] = JSON.parse(raw);
    } catch {
      node.setAttribute("aria-invalid", "true");
      throw `Input ${node.dataset.name}: enter valid JSON (integers, true/false or arrays).`;
    }
  }
  return result;
}

function flattenRows(value, coords = []) {
  if (!Array.isArray(value[0])) return [[coords, value]];
  return value.flatMap((v, i) => flattenRows(v, [...coords, i]));
}
function matrix(port, value) {
  const fig = el("figure", undefined, "render"),
    canvas = el("canvas");
  const [h, w] = port.shape,
    scale = 12,
    border = 4;
  canvas.width = (w + 2 * border) * scale;
  canvas.height = (h + 2 * border) * scale;
  canvas.setAttribute("aria-label", port.name + " bitmap, " + w + " by " + h);
  canvas.setAttribute("role", "img");
  const ctx = canvas.getContext("2d");
  ctx.fillStyle = "#fff";
  ctx.fillRect(0, 0, canvas.width, canvas.height);
  ctx.fillStyle = "#101714";
  value.forEach((row, y) =>
    row.forEach((v, x) => {
      if (v === 1 || v === true)
        ctx.fillRect((x + border) * scale, (y + border) * scale, scale, scale);
    }),
  );
  const frame = el("button", undefined, "frame");
  frame.type = "button";
  frame.setAttribute("aria-label", "Enlarge " + port.name + " bitmap");
  frame.title = "Enlarge matrix";
  frame.append(canvas);
  frame.onclick = () => {
    const copy = canvas.cloneNode(false);
    copy.getContext("2d").drawImage(canvas, 0, 0);
    $("largeImage").replaceChildren(copy);
    $("inspectImage").showModal();
  };
  fig.append(
    frame,
    el("figcaption", port.name + "  ·  " + w + " × " + h),
    icon("zoom"),
  );
  return fig;
}
function bars(values) {
  const chart = document.createElementNS(svgNS, "svg");
  chart.classList.add("spark");
  chart.setAttribute("viewBox", "0 0 " + values.length * 10 + " 44");
  chart.setAttribute("preserveAspectRatio", "none");
  chart.setAttribute("aria-hidden", "true");
  const top = Math.max(0, ...values),
    bottom = Math.min(0, ...values);
  const y = (v) => 42 - (40 * (v - bottom)) / (top - bottom || 1);
  values.forEach((v, i) => {
    const bar = document.createElementNS(svgNS, "rect");
    for (const [attr, n] of Object.entries({
      x: 10 * i + 1,
      y: Math.min(y(0), y(v)),
      width: 8,
      height: Math.max(1, Math.abs(y(v) - y(0))),
      rx: 1,
      fill: v < 0 ? "#db9375" : "#40ab88",
    }))
      bar.setAttribute(attr, n);
    chart.append(bar);
  });
  const box = el("div", undefined, "plot"),
    note = el("div", undefined, "range");
  const min = Math.min(...values),
    max = Math.max(...values);
  note.textContent = "min " + min + "   /   max " + max;
  box.append(chart, note);
  function mark(i) {
    const bar = chart.children[i];
    for (const child of chart.children)
      child.classList.toggle("lit", bar === child);
    note.textContent = bar
      ? "[" + i + "]  =  " + values[i]
      : "min " + min + "   /   max " + max;
  }
  chart.addEventListener("pointermove", (e) => {
    const bounds = chart.getBoundingClientRect();
    mark(
      Math.floor((values.length * (e.clientX - bounds.left)) / bounds.width),
    );
  });
  chart.addEventListener("pointerleave", () => mark(-1));
  return box;
}
function readout(port, value, compact) {
  const box = el("div", undefined, "value");
  const title = el("strong", port.name),
    type = el("small", port.type);
  if (!Array.isArray(value)) {
    box.append(
      title,
      type,
      el(
        "pre",
        typeof value === "string" ? JSON.stringify(value) : String(value),
      ),
    );
    return box;
  }
  const details = el("details"),
    summary = el("summary"),
    scroll = el("div", undefined, "scroll");
  summary.append(title, type, icon("down"));
  details.append(summary, scroll);
  const rows =
    port.shape.length === 1
      ? value.map((v, i) => [[i], [v]])
      : flattenRows(value);
  const table = el("table");
  rows.slice(0, 256).forEach(([coord, row]) => {
    const tr = el("tr");
    tr.append(el("th", "[" + coord.join(",") + "]"));
    row.forEach((v) => tr.append(el("td", String(v))));
    table.append(tr);
  });
  scroll.append(table);
  if (rows.length > 256)
    scroll.append(el("p", "Showing 256 of " + rows.length + " rows.", "sub"));
  details.open = !compact;
  box.append(details);
  if (value.length <= 100 && value.every(Number.isInteger))
    box.append(bars(value));
  return box;
}
function plan(result) {
  const c = result.cost,
    root = $("metrics");
  root.replaceChildren(el("h3", "Formula breakdown"));
  function row(name, suffix) {
    const div = el("div", undefined, "metric");
    div.append(name, el("b", suffix));
    root.append(div);
  }
  const fmt = (n) => n.toLocaleString("en-US");
  row("Helpers", fmt(c.helper_formulas));
  row("Result cells", fmt(c.result_formulas));
  row("Bitmap view", fmt(c.bitmap_formulas));
  row("Expanded block visits", fmt(c.expanded_visits));
  row("Visits with these inputs", fmt(result.steps));
  if (c.hotspots.length) root.append(el("h3", "Largest source locations"));
  for (const h of c.hotspots) {
    const line = /Python (\d+):/.exec(h.origin);
    let label = h.origin;
    if (line) {
      label = el("button", h.origin);
      label.onclick = () => jump(Number(line[1]));
    }
    row(label, fmt(h.rows) + " rows · " + fmt(h.formulas) + " formulas");
  }
  $("stats").replaceChildren();
  for (const [label, n] of [
    ["Formulas", fmt(c.formulas)],
    ["Helper rows", fmt(c.helper_rows)],
    result.elapsed_s === undefined
      ? ["IR visits", fmt(result.steps)]
      : ["Elapsed", Number(result.elapsed_s).toFixed(2) + " s"],
  ]) {
    const div = el("div", undefined, "stat");
    const caption = el("span", label);
    caption.prepend(
      icon(
        {
          Formulas: "formula",
          "Helper rows": "rows",
          "IR visits": "pulse",
          Elapsed: "time",
        }[label],
      ),
    );
    div.append(caption, el("strong", n));
    $("stats").append(div);
  }
}
function display(result, sample = false) {
  $("empty").hidden = $("busy").hidden = $("error").hidden = true;
  $("result").hidden = false;
  $("viewPlan").disabled = $("viewOutput").disabled = false;
  const ok = result.status === "RETURNED";
  badge(
    sample ? "Sample result" : ok ? "IR · RETURNED" : result.status,
    !ok ? "fail" : sample ? "" : "ok",
  );
  const outputs = $("outputs"),
    values = el("div", undefined, "readouts");
  outputs.className = "";
  outputs.replaceChildren();
  const ports = result.interface.outputs.filter((p) =>
    Object.hasOwn(result.outputs, p.name),
  );
  const image = ports.find(
    (p) => p.name === $("bitmap").value.trim() && p.shape.length === 2,
  );
  if (image) {
    outputs.className = "withgrid" + (ports.length === 1 ? " onlygrid" : "");
    outputs.append(matrix(image, result.outputs[image.name]));
  }
  if (result.fault) {
    const f = result.fault;
    values.append(
      el("h3", result.status),
      el("p", [f.origin, f.message].filter(Boolean).join(" · ")),
    );
  }
  for (const p of ports)
    if (p !== image) values.append(readout(p, result.outputs[p.name], !!image));
  outputs.append(values);
  plan(result);
  if (result.download) {
    $("download").href = result.download;
    $("download").download = "SheetForge.xlsx";
    $("download").hidden = false;
    $("export").hidden = true;
    expiry = setTimeout(
      () => {
        $("download").hidden = true;
        $("download").removeAttribute("href");
        $("export").hidden = false;
      },
      29 * 60 * 1000,
    );
  }
}
$("download").onclick = async (event) => {
  event.preventDefault();
  const { href, download } = $("download");
  const rev = revision;
  try {
    // Another tab can evict this file before the local expiry timer fires.
    const response = await fetch(href);
    if (!response.ok) throw response.status;
    const blob = await response.blob();
    // An explicit click still owns this file after edits to the next program.
    const save = el("a");
    save.href = URL.createObjectURL(blob);
    save.download = download;
    save.click();
    setTimeout(() => URL.revokeObjectURL(save.href), 60000);
  } catch (reason) {
    if (rev !== revision) return;
    invalidate();
    error(
      reason === 404
        ? "This download expired. Click Compile XLSX to generate it again."
        : "Download failed. Check the local Studio connection, then compile again.",
    );
  }
};
function preserved() {
  const data = new Map();
  for (const n of $("inputs").querySelectorAll("[data-name]")) {
    data.set(n.dataset.name, { raw: n.value, type: n.dataset.type });
  }
  return data;
}
function waiting(text) {
  $("empty").hidden = true;
  $("busy").hidden = false;
  $("busy").textContent = text;
  badge("Working…");
}
async function inspect(defaults) {
  lock(true);
  const rev = revision;
  waiting("Reading the function signature…");
  try {
    const info = await post("/api/inspect", { source: source.value });
    if (rev !== revision) return;
    form(info, defaults);
    if (defaults instanceof Map) values();
    $("busy").hidden = true;
    $("empty").hidden = false;
    badge("Ready");
  } catch (e) {
    if (rev === revision) error(e);
  } finally {
    lock(false);
    if (rev !== revision) invalidate();
  }
}
async function run(mode) {
  if (busy) return;
  invalidate();
  lock(true);
  $(mode).classList.add("running");
  const rev = revision;
  waiting(
    mode === "export"
      ? "Compiling formulas and auditing the workbook…"
      : "Running the IR and planning Excel formulas…",
  );
  try {
    const info = await post("/api/inspect", { source: source.value });
    if (rev !== revision) return;
    if (
      !schema ||
      JSON.stringify(schema.inputs) !== JSON.stringify(info.inputs)
    ) {
      form(info, preserved());
      throw "The signature changed. Check the refreshed inputs and try again.";
    }
    schema = info;
    $("function").textContent = info.name;
    for (const key of ["steps", "maxRows"]) {
      const field = $(key);
      const value = Number(field.value);
      if (
        field.value &&
        (!field.checkValidity() || value < 1 || value > Number(field.dataset.max))
      )
        throw "Check the numeric limits under Options.";
    }
    const data = {
      source: source.value,
      values: values(),
      steps: $("steps").value ? Number($("steps").value) : null,
      max_rows: $("maxRows").value ? Number($("maxRows").value) : null,
      bitmap: $("bitmap").value.trim() || null,
    };
    const result = await post("/api/" + mode, data);
    if (rev === revision) {
      display(result);
      if (matchMedia("(max-width:880px)").matches)
        $("result").closest(".output").scrollIntoView({ block: "start" });
    }
  } catch (e) {
    if (rev === revision) error(e);
  } finally {
    lock(false);
    if (rev !== revision) invalidate();
  }
}
for (const id of ["steps", "maxRows", "bitmap"])
  $(id).addEventListener("input", markEdited);
$("sync").onclick = () => {
  invalidate();
  inspect(preserved());
};
$("preview").onclick = () => run("preview");
$("export").onclick = () => run("export");
function choose() {
  // Keep unfinished input text, even when it cannot be parsed yet.
  if (active && edited)
    drafts.set(active.id, {
      source: source.value,
      schema,
      values: preserved(),
      steps: $("steps").value,
      maxRows: $("maxRows").value,
      bitmap: $("bitmap").value,
    });
  active = examples.find((e) => e.id === samplePicker.value);
  const draft = drafts.get(active.id);
  edited = !!draft;
  $("presets")
    .querySelectorAll("button")
    .forEach((btn) =>
      btn.setAttribute(
        "aria-pressed",
        String(btn.dataset.example === active.id),
      ),
    );
  invalidate();
  source.value = draft?.source ?? active.source;
  source.scrollTop = source.scrollLeft = 0;
  source.setSelectionRange(0, 0);
  $("filename").textContent = active.id + ".py";
  $("steps").value = draft?.steps ?? (active.steps || "");
  $("maxRows").value = draft?.maxRows ?? "";
  $("bitmap").value = draft?.bitmap ?? (active.bitmap || "");
  paint();
  if (draft?.schema) {
    form(draft.schema, draft.values);
    $("bitmap").value = draft.bitmap;
    badge("Draft");
  } else if (!draft && active.sample) {
    form(active.sample.interface, active.values);
    display(active.sample, true);
  } else {
    // An edit can supersede the initial signature request before it returns.
    schema = null;
    $("inputs").replaceChildren();
    $("function").textContent = "";
    inspect(active.values);
  }
}
$("confirmReset").onclick = () => {
  $("restore").close();
  drafts.delete(active.id);
  edited = false;
  choose();
};
samplePicker.onchange = choose;
lock(true);
fetch("/api/config")
  .then((r) => r.json())
  .then((config) => {
    token = config.token;
    examples = config.examples;
    samplePicker.replaceChildren(
      ...examples.map((e) => new Option(e.title, e.id)),
    );
    for (const example of examples) {
      const btn = el("button", example.title);
      btn.prepend(icon(paths[example.id] ? example.id : "code"));
      btn.dataset.example = example.id;
      btn.onclick = () => {
        if (active?.id === example.id || busy) return;
        samplePicker.value = example.id;
        choose();
      };
      $("presets").append(btn);
    }
    lock(false);
    choose();
  })
  .catch(() => {
    lock(true);
    error(
      "The local service is unavailable. Restart python -m sheetforge.studio and reload.",
    );
  });
