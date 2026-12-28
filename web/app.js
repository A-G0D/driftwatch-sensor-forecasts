"use strict";
const $ = (id) => document.getElementById(id);
const all = (sel) => [...document.querySelectorAll(sel)];
const paths = {
  up: "M8 7l4-4 4 4M12 3v12M4 14v6h16v-6",
  down: "M8 11l4 4 4-4M12 3v12M4 16v4h16v-4",
  sliders: "M3 7h4m4 0h10M3 17h10m4 0h4M7 5v4h4V5ZM13 15v4h4v-4Z",
};
for (const el of all("[data-icon]"))
  el.innerHTML =
    '<svg height="16" width="16" aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round"><path d="' +
    paths[el.dataset.icon] +
    '"/></svg>';
const fmt = (x) =>
  x == null
    ? "—"
    : Math.abs(x) >= 1e5 || (Math.abs(x) > 0 && Math.abs(x) < 0.001)
      ? x.toExponential(2)
      : Number(x.toFixed(3)).toString();
const pct = (x) => (x == null ? "—" : (x * 100).toFixed(1) + "%");
const signed = (x) => (x == null ? "—" : (x > 0 ? "+" : "") + fmt(x));
const dateFormats = new Map();
function pretty(s, year = false) {
  const key = String(year) + (R.quality.seconds < 60);
  if (!dateFormats.has(key))
    dateFormats.set(
      key,
      new Intl.DateTimeFormat("en-GB", {
        timeZone: "UTC",
        day: "2-digit",
        month: "short",
        year: year ? "numeric" : undefined,
        hour: "2-digit",
        minute: "2-digit",
        second: R.quality.seconds < 60 ? "2-digit" : undefined,
        hourCycle: "h23",
      }),
    );
  return dateFormats.get(key).format(new Date(s));
}
const cadence = (n) =>
  n % 86400 === 0
    ? n / 86400 + "d"
    : n % 3600 === 0
      ? n / 3600 + "h"
      : n % 60 === 0
        ? n / 60 + "m"
        : n + "s";
const table = (headers, rows) =>
  "<table><thead><tr>" +
  headers.map((x) => "<th>" + x + "</th>").join("") +
  "</tr></thead><tbody>" +
  rows.join("") +
  "</tbody></table>";
const row = (values, attr = "") =>
  "<tr " +
  attr +
  ">" +
  values.map((x) => "<td>" + x + "</td>").join("") +
  "</tr>";
const stat = (label, value, desc) =>
  '<div class="stat"><span>' +
  label +
  "</span><strong>" +
  value +
  "</strong><p>" +
  desc +
  "</p></div>";
const esc = (x) =>
  x.replaceAll("&", "&amp;").replaceAll("<", "&lt;").replaceAll(">", "&gt;");
let R,
  raw,
  kind = "pump",
  sensor = 0,
  selected = 0,
  flags = [],
  lo = 0,
  hi = 0,
  hover = null,
  drag = null,
  active = "investigate",
  busy = false;
const score = (p) => (p.top == null ? 0 : Math.abs(p.score[p.top]));
function lock(on) {
  busy = on;
  for (const id of ["sample", "import", "setup", "export", "submit"])
    $(id).disabled = on || (!R && id === "export");
  $("submit").textContent = on ? "Running…" : "Run analysis";
}
function error(e) {
  const el = $($("config").open ? "formerror" : "notice");
  el.textContent = e.message;
  el.hidden = false;
}
async function request(route, bytes, params) {
  const res = await fetch("/api/" + route + "?" + new URLSearchParams(params), {
    method: "POST",
    headers: { "Content-Type": "text/csv" },
    body: bytes,
  });
  if (!res.ok) throw Error((await res.json()).error || "Request failed");
  return route === "run" ? res.json() : res.blob();
}
async function run(source, params = {}, file = null) {
  if (busy) return;
  lock(true);
  $("notice").hidden = $("formerror").hidden = true;
  try {
    if (file && file.size > 3 * 1024 ** 2) throw Error("CSV exceeds 3 MiB.");
    let data = raw;
    if (file) data = await file.arrayBuffer();
    else if (source !== kind || !R) {
      const resp = await fetch("/" + source + ".csv");
      if (!resp.ok) throw Error("Could not load the example.");
      data = await resp.arrayBuffer();
    }
    const result = await request("run", data, params);
    raw = data;
    R = result;
    kind = source;
    if (file) {
      $("sample").querySelector('[value="custom"]')?.remove();
      $("sample").add(new Option(file.name, "custom"));
    } else if (kind !== "custom")
      $("sample").querySelector('[value="custom"]')?.remove();
    $("sample").value = kind;
    $("config").close();
    sensor = 0;
    hover = drag = null;
    lo = 0;
    hi = R.points.length - 1;
    flags = R.points
      .map((p, i) => i)
      .filter((i) => R.points[i].flag)
      .sort((a, b) => score(R.points[b]) - score(R.points[a]));
    selected = flags[0] ?? hi;
    sensor = R.points[selected].top ?? 0;
    const q = R.quality;
    $("title").textContent = $("sample").selectedOptions[0].text;
    $("badge").textContent =
      kind === "custom"
        ? "Uploaded CSV"
        : kind === "beijing"
          ? "UCI dataset"
          : "Synthetic";
    $("subtitle").textContent =
      R.windows.train[0].slice(0, 10) +
      " – " +
      R.windows.test[1].slice(0, 10) +
      " UTC  ·  " +
      q.rows.toLocaleString("en-US") +
      " records  ·  " +
      R.names.length +
      " sensors  ·  " +
      cadence(q.seconds) +
      " grid";
    $("foot").innerHTML =
      "Driftwatch " +
      R.version +
      " &nbsp; / &nbsp; Local session · No upload history · Export includes the original CSV." +
      (kind === "beijing"
        ? '<p>Adapted from <a href="https://doi.org/10.24432/C5RK5G">Chen, S. (2017), Beijing Multi-Site Air Quality</a>, UCI, <a href="https://creativecommons.org/licenses/by/4.0/">CC BY 4.0</a>. Aotizhongxin, Jan–Mar 2016, selected fields with UTC+8 timestamps.</p>'
        : "");
    for (const id of ["sensor", "forwardSensor"]) {
      $(id).replaceChildren(...R.names.map((name, i) => new Option(name, i)));
      $(id).onchange = () => {
        sensor = +$(id).value;
        render();
      };
    }
    $("interval").textContent = R.settings.level + "%";
    $("results").hidden = false;
    events(0);
    tab("investigate");
  } catch (e) {
    $("sample").value = kind;
    error(e);
  } finally {
    lock(false);
  }
}
$("sample").onchange = () => run($("sample").value);
$("export").onclick = async () => {
  lock(true);
  $("notice").hidden = true;
  try {
    const blob = await request("export", raw, R.settings);
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = "driftwatch-" + R.sha256.slice(0, 8) + ".zip";
    a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 5000);
  } catch (e) {
    error(e);
  } finally {
    lock(false);
  }
};
function configure(upload) {
  $("modalTitle").textContent = upload ? "Import CSV" : "Run settings";
  $("formerror").hidden = true;
  $("upload").hidden = !upload;
  $("file").required = upload;
  $("settings").reset();
  if (!upload && R)
    for (const [k, v] of Object.entries(R.settings))
      $("settings").elements[k].value = v;
  $("config").showModal();
}
$("setup").onclick = () => configure(false);
$("import").onclick = () => configure(true);
all(".close").forEach((el) => (el.onclick = () => $("config").close()));
$("settings").onsubmit = (e) => {
  e.preventDefault();
  const file = $("upload").hidden ? null : $("file").files[0];
  run(file ? "custom" : kind, Object.fromEntries(new FormData(e.target)), file);
};
function tab(name) {
  if (!R) return;
  active = name;
  all("nav button").forEach((b) => {
    b.classList.toggle("on", b.dataset.tab === name);
    $(b.dataset.tab).hidden = b.dataset.tab !== name;
  });
  render();
}
all("nav button").forEach((b) => (b.onclick = () => tab(b.dataset.tab)));
function render() {
  const m = R.metrics[sensor],
    s = R.settings,
    q = R.quality;
  $("sensor").value = $("forwardSensor").value = sensor;
  const best = m.naive.mae <= m.seasonal.mae ? "naive" : "seasonal";
  const gain = m[best].mae ? 1 - m.ridge.mae / m[best].mae : null;
  const relation =
    gain == null
      ? "Baseline MAE is zero"
      : pct(Math.abs(gain)) +
        (gain >= 0 ? " lower" : " higher") +
        " vs " +
        best;
  $("metrics").innerHTML =
    stat("Ridge MAE · " + esc(R.names[sensor]), fmt(m.ridge.mae), relation) +
    stat(
      "Interval coverage",
      pct(m.coverage),
      s.level + "% target · " + m.test + " observed",
    ) +
    stat(
      "Flagged timestamps",
      flags.length,
      R.points.filter((p) => p.residual_flag).length +
        " residual · " +
        (flags.length - R.points.filter((p) => p.residual_flag).length) +
        " run only",
    ) +
    stat(
      "Forecast horizon",
      cadence(q.seconds * s.horizon),
      s.horizon + " steps · " + s.season + " per season",
    );
  if (active === "investigate") {
    // Preserve the event table and its scroll position while scrubbing.
    $("events").querySelector(".picked")?.classList.remove("picked");
    $("events")
      .querySelector('[data-point="' + selected + '"]')
      ?.classList.add("picked");
    setRange();
  }
  if (active === "forecast") forward();
  if (active === "evaluation") evaluation();
}
function inspect(i) {
  const p = R.points[i],
    j = sensor;
  $("prev").disabled = selected === 0;
  $("next").disabled = selected === R.points.length - 1;
  const rank = R.names
    .map((n, k) => k)
    .sort((a, b) => Math.abs(p.score[b]) - Math.abs(p.score[a]));
  const tag =
    p.actual[j] == null
      ? "Missing"
      : p.reason[j]
        ? p.reason[j]
        : p.flag
          ? "Other sensor flagged"
          : "Within threshold";
  $("inspector").innerHTML = `<p>${pretty(p.time, true)} UTC</p>
 <div class="row spread"><h3 class="clip">${esc(R.names[j])}</h3><span class="tag ${p.flag ? "hot" : ""}">${tag}</span></div>
 <div class="reading"><strong>${fmt(p.actual[j])}</strong> observed
 <div class="row"><div><p>Predicted</p><b>${fmt(p.ridge[j])}</b></div><div><p>Residual</p><b>${signed(p.residual[j])}</b></div></div>
 <p>${R.settings.level}% interval &nbsp; ${fmt(p.low[j])} to ${fmt(p.high[j])}</p></div>
 <h3>Sensor deviations</h3><p>Ranked by absolute robust z-score</p>
 ${rank.map((k) => `<button class="rank ${k === j ? "on" : ""}" data-sensor="${k}" title="${esc(R.names[k])}"><span>${esc(R.names[k])}</span><i><em class="${p.score[k] < 0 ? "neg" : ""}" style="width:${(100 * Math.abs(p.score[k])) / Math.max(...p.score.map(Math.abs), R.settings.threshold)}%"></em></i><b>${p.score[k] == null ? "—" : Math.abs(p.score[k]) > 999 ? p.score[k].toExponential(1) : p.score[k].toFixed(1)}</b></button>`).join("")}
 <div class="note">Origin &nbsp; ${pretty(p.origin)} UTC<br>${p.age[j] ? "Last reading " + p.age[j] + " steps before origin." : "Reading available at origin."}${p.label == null ? "" : "<br>Reference label &nbsp; " + (p.label ? "Anomaly" : "Normal")}</div>`;
}
$("inspector").onclick = (e) => {
  const b = e.target.closest("[data-sensor]");
  if (b) {
    sensor = +b.dataset.sensor;
    render();
  }
};
const pageSize = 50;
function events(page) {
  const list = flags.slice();
  if ($("sort").value === "time") list.sort((a, b) => a - b);
  if ($("sort").value === "new") list.sort((a, b) => b - a);
  $("flagcount").textContent = flags.length;
  const first = page * pageSize;
  const last = Math.min(list.length, first + pageSize);
  $("pagination").hidden = list.length <= pageSize;
  $("pageLabel").textContent = first + 1 + "–" + last + " of " + list.length;
  $("older").disabled = first === 0;
  $("more").disabled = last === list.length;
  $("older").onclick = () => events(page - 1);
  $("more").onclick = () => events(page + 1);
  $("events").scrollTop = 0;

  $("events").innerHTML = !list.length
    ? "<p>No flags in the test window.</p>"
    : table(
        [
          "Time (UTC)",
          "Top sensor",
          "Rule",
          "Observed",
          "Ridge",
          "Residual",
          "Robust z",
          ...(R.detection ? ["Label"] : []),
        ],
        list.slice(first, last).map((i) => {
          const p = R.points[i],
            j = p.top;
          return row(
            [
              '<button class="link">' + pretty(p.time, true) + "</button>",
              esc(R.names[j]),
              p.reason[j],
              fmt(p.actual[j]),
              fmt(p.ridge[j]),
              signed(p.residual[j]),
              '<span class="tag hot">' + p.score[j].toFixed(1) + "</span>",
              ...(R.detection ? [p.label ? "Anomaly" : "Normal"] : []),
            ],
            'data-point="' +
              i +
              '" class="' +
              (selected === i ? "picked" : "") +
              '"',
          );
        }),
      );
}
$("sort").onchange = () => events(0);
$("events").onclick = (e) => {
  const tr = e.target.closest("[data-point]");
  if (tr) {
    select(+tr.dataset.point, R.points[+tr.dataset.point].top);
    $("investigate").scrollIntoView({ behavior: "smooth" });
  }
};
function forward() {
  const j = sensor;
  $("futureCaption").textContent =
    "Issued " +
    pretty(R.future[0].origin, true) +
    " UTC. Each lead uses its own ridge fit and " +
    R.settings.level +
    "% calibration interval.";
  $("futureTable").innerHTML = table(
    ["Time (UTC)", "Ridge", "Lower", "Upper", "Naive", "Seasonal"],
    R.future.map((p) =>
      row([
        pretty(p.time, true),
        ...["ridge", "low", "high", "naive", "seasonal"].map((k) =>
          fmt(p[k][j]),
        ),
      ]),
    ),
  );
  draw();
}
function evaluation() {
  const q = R.quality,
    d = R.detection,
    s = R.settings;
  const box = (title, contents) =>
    '<section class="panel box"><h2>' +
    title +
    "</h2>" +
    contents +
    "</section>";
  const grid = (cols, rows) =>
    '<div class="scroll">' + table(cols, rows) + "</div>";
  const metricRows = R.metrics.map((m, i) => {
    const min = Math.min(
      ...["ridge", "naive", "seasonal"].map((k) => m[k].mae),
    );
    return row([
      esc(R.names[i]),
      m.test,
      ...["ridge", "naive", "seasonal"].map((k) =>
        m[k].mae === min
          ? '<span class="good">' + fmt(min) + "</span>"
          : fmt(m[k].mae),
      ),
      ...["ridge", "naive", "seasonal"].map((k) => fmt(m[k].rmse)),
      pct(m.coverage),
      fmt(m.width),
    ]);
  });
  $("evaluation").innerHTML =
    box(
      "Rolling-origin backtest",
      "<p>Forecasts use only readings available " +
        s.horizon +
        " steps before each target. Lowest MAE per sensor is highlighted. Errors and interval widths use sensor units.</p>" +
        grid(
          [
            "Sensor",
            "Scored",
            "Ridge MAE",
            "Naive MAE",
            "Seasonal MAE",
            "Ridge RMSE",
            "Naive RMSE",
            "Seasonal RMSE",
            "Coverage",
            "Mean width",
          ],
          metricRows,
        ),
    ) +
    box(
      "Interval calibration",
      "<p>Each rolling interval averages the fixed radius and the radius from the latest " +
        R.window +
        " available absolute errors at issue time. Compare coverage with " +
        s.level +
        "%. Lower interval scores reward narrower bands and penalize misses.</p>" +
        grid(
          [
            "Sensor",
            "Fixed coverage",
            "Rolling coverage",
            "Fixed width",
            "Rolling width",
            "Fixed score",
            "Rolling score",
          ],
          R.metrics.map((m, i) =>
            row([
              esc(R.names[i]),
              pct(m.fixed.coverage),
              pct(m.coverage),
              fmt(m.fixed.width),
              fmt(m.width),
              fmt(m.fixed.interval_score),
              fmt(m.interval_score),
            ]),
          ),
        ),
    ) +
    box(
      "Chronology",
      grid(
        ["Window", "First tick (UTC)", "Last tick (UTC)"],
        Object.entries(R.windows).map(([k, t]) =>
          row([k, pretty(t[0], true), pretty(t[1], true)]),
        ),
      ) +
        "<p>The first 60% fits ridge on past readings and seasonal features. The next 15% calibrates absolute errors and sensor scores. The final 25% tests frozen models as observations arrive. Each boundary skips " +
        (s.horizon - 1) +
        " target steps to keep the forecast origin outside earlier fitting windows or at their last tick.</p><p>Naive carries the latest value at origin. Seasonal uses the reading " +
        s.season +
        " ticks before the target. Features carry forward across gaps. Missing targets are excluded for all models. Interval coverage may shift over time.</p>",
    ) +
    box(
      "Anomaly detection",
      "<p>Each signed residual is centered by its calibration median and divided by scaled median absolute deviation. Any absolute score ≥ " +
        s.threshold +
        " flags a residual. Sustained flags require " +
        R.run_length +
        " consecutive scores of the same sign beyond the sensor’s run limit. A flatline requires the same number of identical readings on a sensor without such a run before testing. Missing readings break runs. Flags identify deviations and require investigation.</p>" +
        (d
          ? grid(
              [
                "Detector",
                "Precision",
                "Recall",
                "True positives",
                "False positives",
                "Missed",
                "True negatives",
              ],
              [R.residual_detection, d].map((v, i) =>
                row([
                  i ? "Combined" : "Residual only",
                  pct(v.precision),
                  pct(v.recall),
                  v.tp,
                  v.fp,
                  v.fn,
                  v.tn,
                ]),
              ),
            )
          : "<p>No labels supplied. Detection precision and recall are unknown.</p>"),
    ) +
    box(
      "Input quality",
      "<p>" +
        q.rows +
        " records · " +
        q.steps +
        " grid steps · " +
        q.empty_ticks +
        " empty ticks · " +
        q.shifted +
        " readings rounded up · " +
        q.merged +
        " merged · " +
        (q.reordered ? "sorted on import" : "already sorted") +
        "</p><p>UTC grid starts at the first timestamp. Last non-empty value wins within a tick.</p>" +
        grid(
          [
            "Sensor",
            "Missing ticks",
            "Training targets",
            "Calibration targets",
            "Residual median",
            "Robust scale",
            "Run limit",
            "Flatline check",
          ],
          R.metrics.map((m, i) =>
            row([
              esc(R.names[i]),
              q.missing[i],
              m.train,
              m.calibration,
              fmt(m.bias),
              fmt(m.scale),
              fmt(m.run_limit),
              m.flatline_enabled ? "On" : "Off",
            ]),
          ),
        ) +
        '<p style="overflow-wrap:anywhere">Input SHA-256 &nbsp; ' +
        R.sha256 +
        "</p>",
    );
}
function frame(id, height, count) {
  const el = $(id),
    w = el.clientWidth,
    dpr = window.devicePixelRatio || 1;
  el.width = Math.round(w * dpr);
  el.height = Math.round(height * dpr);
  el.style.height = height + "px";
  const ctx = el.getContext("2d");
  ctx.scale(dpr, dpr);
  ctx.font = "11px Arial";
  ctx.textBaseline = "middle";
  const left = w < 500 ? 63 : 86,
    right = w - 17;
  const dx = (right - left) / count;
  return { ctx, w, left, right, dx, x: (i) => left + (i + 0.5) * dx };
}
function line(ctx, coords, color, width = 1, dash = []) {
  ctx.beginPath();
  ctx.setLineDash(dash);
  ctx.strokeStyle = color;
  ctx.lineWidth = width;
  let move = true;
  for (const [x, y] of coords) {
    if (y == null) {
      move = true;
      continue;
    }
    if (move) ctx.moveTo(x, y);
    else ctx.lineTo(x, y);
    move = false;
  }
  ctx.stroke();
  ctx.setLineDash([]);
}
function circle(ctx, x, y, col, r) {
  ctx.beginPath();
  ctx.arc(x, y, r, 0, Math.PI * 2);
  ctx.fillStyle = col;
  ctx.fill();
  ctx.lineWidth = 1.4;
  ctx.strokeStyle = "#fff";
  ctx.stroke();
}
function trace(forward = false) {
  const history = forward
    ? R.points.slice(-Math.max(12, R.future.length * 2))
    : null;
  const data = forward ? [...history, ...R.future] : R.points.slice(lo, hi + 1);
  const start = forward ? history.length : 0;
  const height = forward ? 278 : 244;
  const { ctx, w, left, right, x, dx } = frame(
    forward ? "outlook" : "trace",
    height,
    data.length,
  );
  const j = sensor,
    top = 18,
    bottom = height - 32;
  const values = data
    .flatMap((p, i) => [
      p.actual?.[j],
      ...(i >= start ? [p.low[j], p.high[j]] : []),
    ])
    .filter(Number.isFinite);
  const min = Math.min(...values),
    max = Math.max(...values),
    margin = (max - min) * 0.09 || 1;
  const y = (v) =>
    v == null
      ? null
      : bottom -
        ((v - min + margin) / (max - min + margin * 2)) * (bottom - top);
  ctx.fillStyle = "#66778d";
  ctx.textAlign = "right";
  for (let i = 0; i <= 4; i++) {
    const value = min + ((max - min) * i) / 4;
    if (max === min && i > 0) break;
    line(
      ctx,
      [
        [left, y(value)],
        [right, y(value)],
      ],
      "#e5eaf1",
    );
    ctx.fillText(
      max - min > 4 && Math.abs(value) < 10000 ? value.toFixed(1) : fmt(value),
      left - 9,
      y(value),
      left - 10,
    );
  }
  const ticks = Math.min(
    data.length - 1,
    Math.max(
      1,
      Math.floor((right - left) / (R.quality.seconds < 60 ? 117 : 100)) - 1,
    ),
  );
  for (let k = 0; k <= ticks; k++) {
    const i = Math.round(((data.length - 1) * k) / ticks);
    const stamp = pretty(data[i].time);
    ctx.textAlign = k === 0 ? "left" : k === ticks ? "right" : "center";
    ctx.fillText(
      stamp,
      k === 0 ? left : k === ticks ? right : x(i),
      bottom + 18,
      100,
    );
  }
  const points = (key) =>
    data.map((p, i) => [x(i), y(p[key]?.[j])]).slice(start);
  const bounds = [...points("high"), ...points("low").reverse()];
  ctx.beginPath();
  for (const [a, b] of bounds) ctx.lineTo(a, b);
  ctx.closePath();
  ctx.fillStyle = "rgba(60,122,255,.19)";
  ctx.fill();
  const ridge = points("ridge");
  if (forward) {
    const a = x(start) - dx / 2;
    line(
      ctx,
      [
        [a, top],
        [a, bottom],
      ],
      "#8292ab",
      1,
      [4, 4],
    );
    if (start === data.length - 1) line(ctx, bounds, "#7094f6", 6);
    for (const [xx, yy] of ridge) circle(ctx, xx, yy, "#285dea", 3.5);
  }
  line(ctx, ridge, "#285dea", 1.9, [5, 3]);
  const obs = data.map((p, i) => [x(i), y(p.actual?.[j])]);
  line(ctx, obs, "#1a3456", 1.85);
  obs.forEach(([xx, yy], i) => {
    if (yy === null) return;
    if (dx > 15 || (obs[i - 1]?.[1] == null && obs[i + 1]?.[1] == null))
      circle(ctx, xx, yy, "#1a3456", 3);
    if (!forward && data[i].reason[j]) circle(ctx, xx, yy, "#eb5b32", 4.7);
  });
  if (!forward) {
    const i = (hover ?? selected) - lo;
    const p = data[i],
      a = x(i);
    if (!p) return;
    line(
      ctx,
      [
        [a, top],
        [a, bottom],
      ],
      "#7a8aa4",
      1,
      [3, 3],
    );
    circle(ctx, a, y(p.ridge[j]), "#285dea", 4);
    if (p.actual[j] != null)
      circle(ctx, a, y(p.actual[j]), p.reason[j] ? "#eb5b32" : "#1a3456", 5.4);
    if (drag != null && hover != null) {
      ctx.fillStyle = "#2959df20";
      ctx.fillRect(x(drag - lo), top, a - x(drag - lo), bottom - top);
    }
  }
}
function heat() {
  const { ctx, w, x, dx, left } = frame(
    "heat",
    R.names.length * 23,
    hi - lo + 1,
  );
  ctx.textAlign = "left";
  R.names.forEach((name, j) => {
    const top = j * 23;
    ctx.fillStyle = j === sensor ? "#2356d8" : "#52657c";
    ctx.fillText(name, 0, top + 11, left - 5);
    for (let i = lo; i <= hi; i++) {
      const z = R.points[i].score[j];
      ctx.fillStyle = z == null ? "#d5dbe4" : z < 0 ? "#326dd7" : "#e65d36";
      ctx.globalAlpha =
        z == null
          ? 1
          : Math.min(
              1,
              0.055 +
                0.945 * Math.pow(Math.abs(z) / R.settings.threshold, 1.55),
            );
      ctx.fillRect(x(i - lo) - dx / 2, top + 2, Math.max(1, dx - 0.35), 18);
    }
    ctx.globalAlpha = 1;
  });
  const a = x((hover ?? selected) - lo);
  ctx.strokeStyle = "#182e55";
  ctx.lineWidth = 1.3;
  ctx.strokeRect(
    a - Math.max(2, dx / 2),
    1,
    Math.max(4, dx),
    R.names.length * 23 - 2,
  );
}
function draw() {
  if (!R) return;
  if (active === "forecast") trace(true);
  if (active === "investigate") {
    trace();
    heat();
  }
}
function zoom(n) {
  n = n || R.points.length;
  lo = Math.max(0, Math.min(R.points.length - n, selected - Math.floor(n / 2)));
  hi = Math.min(lo + n - 1, R.points.length - 1);
  setRange();
}
function setRange() {
  all("[data-range]").forEach((b) =>
    b.classList.toggle(
      "on",
      +b.dataset.range === (hi - lo + 1 === R.points.length ? 0 : hi - lo + 1),
    ),
  );
  hover = drag = null;
  inspect(selected);
  const visible = R.points.slice(lo, hi + 1);
  const missing = visible.filter((p) => p.actual[sensor] === null).length;
  $("extent").textContent =
    "Test window · " +
    visible.length +
    " steps · " +
    visible.filter((p) => p.flag).length +
    " flagged";
  $("quality").textContent = missing + " missing readings · Input quality ↗";
  $("pan").hidden = visible.length === R.points.length;
  $("pan").max = R.points.length - visible.length;
  $("pan").value = lo;
  draw();
}
all("[data-range]").forEach((b) => (b.onclick = () => zoom(+b.dataset.range)));
$("reset").onclick = () => zoom(0);
$("quality").onclick = () => tab("evaluation");
$("pan").oninput = () => {
  const offset = +$("pan").value - lo;
  lo += offset;
  hi += offset;
  selected += offset;
  render();
};
function select(i, j = sensor) {
  selected = Math.max(0, Math.min(R.points.length - 1, i));
  sensor = j;
  hover = drag = null;
  if (selected < lo || selected > hi) zoom(hi - lo + 1);
  render();
}
$("next").onclick = () => select(selected + 1);
$("prev").onclick = () => select(selected - 1);
$("trace").onkeydown = (e) => {
  if (["ArrowRight", "ArrowLeft"].includes(e.key)) {
    e.preventDefault();
    select(selected + (e.key === "ArrowRight" ? 1 : -1));
  }
};
for (const id of ["trace", "heat"]) {
  const el = $(id);
  const at = (e) => {
    const w = el.clientWidth,
      left = w < 500 ? 63 : 86;
    return Math.min(
      hi,
      Math.max(
        lo,
        lo +
          Math.floor(
            ((e.clientX - el.getBoundingClientRect().left - left) /
              (w - left - 17)) *
              (hi - lo + 1),
          ),
      ),
    );
  };
  el.onpointermove = (e) => {
    const i = at(e);
    if (i === hover) return;
    hover = i;
    inspect(i);
    draw();
  };
  el.onpointerleave = el.onpointercancel = () => {
    hover = drag = null;
    inspect(selected);
    draw();
  };
  el.onpointerdown = (e) => {
    el.setPointerCapture(e.pointerId);
    drag = at(e);
  };
  el.onpointerup = (e) => {
    if (drag == null) return;
    const i = at(e);
    if (Math.abs(i - drag) >= 5) {
      lo = Math.min(i, drag);
      hi = Math.max(i, drag);
      if (selected < lo || selected > hi) selected = lo;
      setRange();
      render();
    } else
      select(
        i,
        id === "heat"
          ? Math.max(
              0,
              Math.min(
                R.names.length - 1,
                Math.floor((e.clientY - el.getBoundingClientRect().top) / 23),
              ),
            )
          : sensor,
      );
  };
}
window.addEventListener("resize", draw);
run("pump");
