/* Indicator board: cards (#/) and detail views (#/mvrv ...). Data: data/indicators.json, made by engine/board.py.
   The page only draws; every number comes from the engine. */
(function () {
  "use strict";
  const LW = window.LightweightCharts;
  const app = document.getElementById("app");
  const asofEl = document.getElementById("asof");
  const DAY = 86400;
  const C = { red: "#E5484D", blue: "#4A90E2", orange: "#E8743B", green: "#2BB673", band: "#1F4A35", brown: "#5A2E1C", white: "#DADADA", grid: "#262626" };
  const AXIS_W = window.innerWidth < 600 ? 62 : 92;   // price axis width, equal on stacked charts
  const REDUCED = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;

  let D = null;          // indicators.json
  let failed = null;
  let charts = [];       // live chart instances of the current view
  let cameFromHome = false;
  const roiState = { key: null, off: {} };

  // ------------------------------------------------------------------ small helpers
  const esc = (s) => String(s == null ? "" : s).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
  const usd = (v) => v == null ? "-" : v >= 100 ? "$" + Math.round(v).toLocaleString("en-US") : v >= 1 ? "$" + v.toFixed(2) : "$" + Number(v.toPrecision(2));
  const pctR = (r) => { const v = (r - 1) * 100; if (Math.abs(v) < 0.05) return "0%"; return (v >= 0 ? "+" : "") + (Math.abs(v) >= 100 ? Math.round(v).toLocaleString("en-US") : v.toFixed(Math.abs(v) < 10 ? 1 : 0)) + "%"; };
  const toTime = (s) => Date.parse(s + "T00:00:00Z") / 1000;
  const dateOf = (t) => new Date(t * 1000).toISOString().slice(0, 10);
  const kstToday = () => new Date(Date.now() + 9 * 3600e3).toISOString().slice(0, 10);
  const ageDays = (s) => s ? Math.round((toTime(kstToday()) - toTime(s)) / DAY) : null;
  const md = (s) => s ? `${Number(s.slice(5, 7))}/${Number(s.slice(8, 10))}` : "";
  const kstStamp = (iso) => { if (!iso) return ""; const k = new Date(Date.parse(iso) + 9 * 3600e3).toISOString(); return `${md(k)} ${k.slice(11, 16)}`; };
  const asofOf = (src) => D.sources[src] ? md(D.sources[src].last_date) : "";
  const koDate = (s) => { const [y, m, d] = s.split("-").map(Number); return `${y}년 ${m}월 ${d}일`; };

  function staleBadge(srcKey) {
    const s = D.sources[srcKey];
    if (!s) return "";
    const a = ageDays(s.last_date);
    return a != null && a > s.max_age_days ? `<span class="stale">${a}일 전 데이터</span>` : "";
  }
  function ratesStale() {
    const r = D.rates;
    if (!r) return "";
    const max = D.sources.rates.max_age_days;
    return Object.values(r.countries).map((c) => {
      if (c.manual) return `<span class="stale manual">${esc(c.name)} 수동 입력값</span>`;
      const a = ageDays(c.last_date);
      return a > max ? `<span class="stale">${esc(c.name)} ${a}일 전 데이터</span>` : "";
    }).join(" ");
  }

  // daily arrays (continuous days from daily.start)
  let T0 = 0, N = 0;
  const idxOf = (t) => Math.round((t - T0) / DAY);
  const timeOf = (i) => T0 + i * DAY;

  function runsOf(arr, pred, from, to) {
    const out = [];
    let s = -1;
    for (let i = from; i <= to; i++) {
      const ok = arr[i] != null && pred(arr[i]);
      if (ok && s < 0) s = i;
      if (!ok && s >= 0) { out.push([s, i - 1]); s = -1; }
    }
    if (s >= 0) out.push([s, to]);
    return out;
  }

  // ------------------------------------------------------------------ svg sparklines (cards)
  const W = 1000, H = 300;
  function pathOf(pts) {
    let d = "", pen = false;
    for (const p of pts) {
      if (!p || p[1] == null || !isFinite(p[1])) { pen = false; continue; }
      d += (pen ? "L" : "M") + p[0].toFixed(1) + "," + p[1].toFixed(1) + " ";
      pen = true;
    }
    return d.trim();
  }
  function logY(lo, hi, top = 12, bot = 12) {
    const a = Math.log(lo), b = Math.log(hi);
    return (v) => v > 0 ? H - bot - (Math.log(v) - a) / (b - a) * (H - top - bot) : null;
  }
  function linY(lo, hi, top = 12, bot = 12) { return (v) => v == null ? null : H - bot - (v - lo) / (hi - lo) * (H - top - bot); }
  function range(arrs) {
    let lo = Infinity, hi = -Infinity;
    for (const a of arrs) for (const v of a) if (v != null && isFinite(v)) { if (v < lo) lo = v; if (v > hi) hi = v; }
    return [lo, hi];
  }
  // sample a daily array between i0..i1 to <= 400 points
  function sampled(arr, i0, i1, y) {
    const step = Math.max(1, Math.ceil((i1 - i0) / 400));
    const pts = [];
    for (let i = i0; i <= i1; i += step) pts.push([(i - i0) / (i1 - i0) * W, y(arr[i])]);
    if ((i1 - i0) % step) pts.push([W, y(arr[i1])]);
    return pts;
  }
  function zoneRects(rs, i0, i1, fill) {
    return rs.map(([a, b]) => {
      const x = (a - i0) / (i1 - i0) * W, w = Math.max(1.5, (b - a + 1) / (i1 - i0) * W);
      return `<rect x="${x.toFixed(1)}" y="0" width="${w.toFixed(1)}" height="${H}" fill="${fill}"/>`;
    }).join("");
  }
  const svg = (inner) => `<svg class="spark" viewBox="0 0 ${W} ${H}" preserveAspectRatio="none" aria-hidden="true">${inner}</svg>`;
  const line = (d, color, w = 1.6, dash) => `<path d="${d}" fill="none" stroke="${color}" stroke-width="${w}"${dash ? ` stroke-dasharray="${dash}"` : ""} vector-effect="non-scaling-stroke"/>`;

  // ------------------------------------------------------------------ cards
  const LABEL_CLASS = (l) => l.startsWith("UP") ? "up" : l.startsWith("DOWN") ? "down" : "";

  function cardMa() {
    const m = D.ma;
    const rows = m.rows.map((r) => `<div><span>${esc(r.name)}</span><span class="lbl ${LABEL_CLASS(r.label)}">${esc(r.label_ko)}</span></div>`).join("");
    return card("ma", "한눈 정리", "이평선 배열 · 6개 자산", `<div class="ma-grid">${rows}</div>`,
      `<span class="word">${esc(m.title)}</span><span class="st">4시간봉 기준</span>${m.stale ? '<span class="stale">일부 오래된 데이터</span>' : ""}`, m.hand,
      "한눈 정리 열기", kstStamp(D.generated_at));
  }

  function cardMvrv() {
    const d = D.daily, m = D.mvrv;
    const [lo, hi] = range([d.price]);
    const y = logY(lo, hi);
    const zones = zoneRects(runsOf(d.mvrv, (v) => v < 1, 0, N - 1), 0, N - 1, C.band);
    return card("mvrv", "MVRV", "시가총액 ÷ 실현시가총액", svg(zones + line(pathOf(sampled(d.price, 0, N - 1, y)), C.blue)),
      num(m.value.toFixed(3)) + status(m.status, m.met) + staleBadge("coinmetrics"), m.hand, "MVRV 자세히 보기", asofOf("coinmetrics"));
  }

  function cardReal() {
    const d = D.daily, r = D.realized;
    const i0 = Math.max(0, idxOf(toTime("2024-01-01"))), i1 = N - 1;
    const [lo, hi] = range([d.price.slice(i0), d.real.slice(i0), [r.floor.lo]]);
    const y = logY(lo * 0.95, hi * 1.05);
    const yh = y(r.floor.hi), yl = y(r.floor.lo);
    const band = `<rect x="850" y="${yh.toFixed(1)}" width="150" height="${(yl - yh).toFixed(1)}" fill="${C.brown}"/>`;
    return card("real", "실현 가격 · 추정 저점", "2024년부터",
      svg(band + line(pathOf(sampled(d.real, i0, i1, y)), C.white, 1.2, "4 4") + line(pathOf(sampled(d.price, i0, i1, y)), C.blue)),
      num(usd(r.floor.mid)) + status(r.status) + staleBadge("coinmetrics"), r.hand, "실현 가격과 추정 저점 자세히 보기", asofOf("coinmetrics"));
  }

  function cardRisk() {
    const d = D.daily, k = D.risk;
    const i0 = d.risk.findIndex((v) => v != null), i1 = N - 1;
    const [lo, hi] = range([d.price.slice(i0)]);
    const y = logY(lo, hi), yr = linY(0, 100, 6, 6);
    const zones = zoneRects(runsOf(d.risk, (v) => v < 10, i0, i1), i0, i1, C.band);
    return card("risk", "온체인 리스크 지수", "자체 계산 · 0~100",
      svg(zones + line(pathOf(sampled(d.risk, i0, i1, yr)), C.orange, 1) + line(pathOf(sampled(d.price, i0, i1, y)), C.blue)),
      num(String(k.display)) + status(k.status, k.met) + staleBadge("coinmetrics"), k.hand, "온체인 리스크 지수 자세히 보기", asofOf("coinmetrics"));
  }

  function holderSeries() {
    const h = D.daily.holders || [];
    const i0 = Math.max(0, idxOf(toTime(h[0][0]))), i1 = N - 1;
    const lth = new Array(N).fill(null), sth = new Array(N).fill(null);
    for (const [ds, l, s] of h) { const i = idxOf(toTime(ds)); if (i >= 0 && i < N) { lth[i] = l; sth[i] = s; } }
    return { i0, i1, lth, sth };
  }

  function cardHolders() {
    const hd = D.holders;
    if (!hd) return "";
    const d = D.daily, { i0, i1, lth, sth } = holderSeries();
    const [lo, hi] = range([d.price.slice(i0), lth.slice(i0), sth.slice(i0)]);
    const y = logY(lo, hi);
    return card("holders", "단기·장기 보유자 평단", "약 1주 지연",
      svg(line(pathOf(sampled(sth, i0, i1, y)), C.orange, 1.3) + line(pathOf(sampled(lth, i0, i1, y)), C.white, 1.3, "4 4")
        + line(pathOf(sampled(d.price, i0, i1, y)), C.blue)),
      `<span class="word">${esc(hd.big)}</span>` + status(hd.status) + staleBadge("holders"), hd.hand, "보유자 평단 자세히 보기", asofOf("holders"));
  }

  function cardRoi() {
    const r = D.roi;
    const lines = r.anchors.fed.lines;
    if (!r.value || lines.length < 2) return "";
    const show = lines.slice(-2);
    const [lo, hi] = range(show.map((l) => l.values));
    const y = logY(Math.min(lo, 1) * 0.95, Math.max(hi, 1) * 1.05);
    const xs = (i) => i / r.days * W;
    const paths = show.map((l, k) => line(pathOf(l.values.map((v, i) => [xs(i), y(v)])), k ? C.green : C.orange, k ? 2.4 : 1.4)).join("");
    const zero = y(1).toFixed(1);
    return card("roi", "기준점 이후 ROI", "연준 첫 금리 인상",
      svg(`<line x1="0" x2="${W}" y1="${zero}" y2="${zero}" stroke="#333" vector-effect="non-scaling-stroke"/>` + paths),
      `<span class="num" style="color:${r.value.startsWith("-") ? C.red : "#FFFFFF"}">${esc(r.value)}</span>` + status(r.status) + staleBadge("coinmetrics"), r.hand,
      "기준점 이후 수익률 자세히 보기", asofOf("coinmetrics"));
  }

  function rateDaily(c, from, key) {
    // expand change points to one value per day from `from` to the last step (today's data date)
    const out = [];
    const st = c[key || "steps"];
    let j = 0;
    for (let t = toTime(from); t <= toTime(st[st.length - 1][0]); t += DAY) {
      while (j + 1 < st.length && toTime(st[j + 1][0]) <= t) j++;
      if (toTime(st[j][0]) <= t) out.push({ time: t, value: st[j][1] });
    }
    return out;
  }
  const RATE_COLOR = { US: C.blue, JP: C.orange, KR: C.white };

  function cardRates() {
    const r = D.rates;
    if (!r) return "";
    const from = "2010-01-01";
    const series = Object.entries(r.countries).map(([k, c]) => [k, rateDaily(c, from)]);
    if (r.countries.US.steps_lo) series.push(["US_L", rateDaily(r.countries.US, from, "steps_lo")]);
    const t0 = toTime(from), t1 = Math.max(...series.map(([, s]) => s[s.length - 1].time));
    const [lo, hi] = range(series.map(([, s]) => s.map((p) => p.value)));
    const y = linY(Math.min(0, lo) - 0.2, hi + 0.3);
    const x = (t) => (t - t0) / (t1 - t0) * W;
    const paths = series.map(([k, s]) => {
      const step = Math.max(1, Math.ceil(s.length / 500));
      const pts = s.filter((_, i) => i % step === 0 || i === s.length - 1).map((p) => [x(p.time), y(p.value)]);
      return line(pathOf(pts), RATE_COLOR[k] || C.blue, k === "US" ? 1.6 : k === "US_L" ? 0.9 : 1.3, k === "KR" ? "4 4" : null);
    }).join("");
    return card("rates", "기준금리", "미국 · 일본 · 한국", svg(paths),
      num(r.value) + status(r.status) + ratesStale(), r.hand, "기준금리 자세히 보기", asofOf("rates"));
  }

  const num = (s) => `<span class="num">${esc(s)}</span>`;
  const status = (s, met) => `<span class="st${met ? " met" : ""}">${met ? "● " : ""}${esc(s)}</span>`;

  function card(view, title, sub, visual, valueHtml, hand, aria, asof) {
    return `<button class="card" data-view="${view}" aria-label="${esc(aria)}">
      <div class="card-h"><b>${esc(title)}</b><span>${esc(sub)}${asof ? `<em class="asof-c">기준 ${esc(asof)}</em>` : ""}</span></div>
      ${visual}
      <div class="val">${valueHtml}</div>
      <div class="hand">${esc(hand)}</div>
    </button>`;
  }

  function renderHome() {
    if (!D) {
      app.innerHTML = failed ? errorHtml() : `<div class="grid" aria-busy="true">${Array.from({ length: 7 }, () =>
        `<div class="card sk-card"><div class="sk" style="width:45%;height:16px"></div><div class="sk" style="height:150px"></div>
         <div class="sk" style="width:35%;height:30px"></div><div class="sk" style="width:75%;height:16px"></div></div>`).join("")}</div>`;
      return;
    }
    const parts = [cardMa, cardMvrv, cardReal, cardRisk, cardHolders, cardRoi, cardRates].map((f) => {
      try { return f(); } catch (e) { console.error(e); return ""; }
    });
    app.innerHTML = `<div class="grid fade">${parts.join("")}</div>`;
    app.querySelectorAll(".card[data-view]").forEach((b) => b.addEventListener("click", () => {
      const v = b.dataset.view;
      if (v === "ma") { location.href = "desk.html#BTC"; return; }
      cameFromHome = true;
      location.hash = "#/" + v;
    }));
  }

  const errorHtml = () => `<p class="error">데이터를 불러오지 못했어요 (${esc(failed)}). 잠시 뒤 새로고침해 주세요.</p>`;

  // ------------------------------------------------------------------ charts
  function merge(a, b) {
    for (const k in b) {
      if (b[k] && typeof b[k] === "object" && !Array.isArray(b[k]) && a[k] && typeof a[k] === "object") merge(a[k], b[k]);
      else a[k] = b[k];
    }
    return a;
  }
  function mkChart(el, extra) {
    const host = document.createElement("div");
    host.className = "lw";
    el.appendChild(host);
    const c = LW.createChart(host, merge({
      width: el.clientWidth, height: el.clientHeight,
      layout: { background: { type: LW.ColorType.Solid, color: "transparent" }, textColor: "#8A8A8A", fontSize: 11,
        fontFamily: getComputedStyle(document.body).getPropertyValue("--mono") || "monospace" },
      grid: { vertLines: { visible: false }, horzLines: { color: C.grid } },
      rightPriceScale: { borderColor: "#2A2A2A", minimumWidth: AXIS_W, scaleMargins: { top: 0.06, bottom: 0.06 } },
      leftPriceScale: { borderColor: "#2A2A2A", minimumWidth: AXIS_W, scaleMargins: { top: 0.06, bottom: 0.06 } },
      timeScale: { borderColor: "#2A2A2A", rightOffset: 4, minBarSpacing: 0.02 },
      crosshair: { mode: LW.CrosshairMode.Normal, vertLine: { color: "#5A5A5A", labelBackgroundColor: "#333" },
        horzLine: { color: "#5A5A5A", labelBackgroundColor: "#333" } },
      handleScroll: { vertTouchDrag: false },
      localization: { locale: "ko-KR", dateFormat: "yyyy-MM-dd" },
    }, extra || {}));
    // explicit size (not autoSize) so fitContent works right away; follow the box on resize
    const ro = new ResizeObserver(() => c.applyOptions({ width: el.clientWidth, height: el.clientHeight }));
    ro.observe(el);
    c._ro = ro;
    charts.push(c);
    return c;
  }
  // whole series plus a little room on the left, so the first year label is not cut ("0년")
  function fitPad(c, n, el) {
    const plotW = Math.max(150, el.clientWidth - AXIS_W);
    const pad = n * 34 / (plotW - 34);   // about 34px empty on the left, enough for a "2010년" label
    c.timeScale().setVisibleLogicalRange({ from: -pad, to: n - 1 + 4 });
  }
  function dropChart(c) { if (c._ro) c._ro.disconnect(); c.remove(); }
  const fmtPrice = { type: "custom", minMove: 0.0001, formatter: (v) => usd(v) };
  function addLine(c, data, o) {
    const s = c.addLineSeries(Object.assign({ lineWidth: 2, priceLineVisible: false, lastValueVisible: false,
      crosshairMarkerRadius: 3, priceFormat: fmtPrice }, o));
    s.setData(data);
    return s;
  }
  // daily array -> series data between i0..i1 (skips nulls)
  function sdata(arr, i0, i1) {
    const out = [];
    for (let i = i0; i <= i1; i++) if (arr[i] != null) out.push({ time: timeOf(i), value: arr[i] });
    return out;
  }

  // Tooltip: items = [{label, color, get(time) -> value|null, f(value) -> text}]
  function tooltip(c, el, items, head) {
    const tip = document.createElement("div");
    tip.className = "tip";
    el.appendChild(tip);
    c.subscribeCrosshairMove((p) => {
      if (!p || p.time == null || !p.point || p.point.x < 0 || p.point.y < 0) { tip.style.display = "none"; return; }
      const rows = items.filter((it) => !it.hidden || !it.hidden()).map((it) => {
        const v = it.get(p.time);
        return v == null ? "" : `<div><i style="background:${it.color}"></i><em>${esc(it.f(v))}</em>${esc(it.label)}</div>`;
      }).join("");
      if (!rows) { tip.style.display = "none"; return; }
      tip.innerHTML = `<div class="d">${head ? head(p.time) : esc(dateOf(p.time))}</div>${rows}`;
      tip.style.display = "block";
      const lw = el.querySelector(".lw");
      const off = lw ? lw.offsetLeft : 0;
      const sx = c.priceScale("left").width ? c.priceScale("left").width() : 0;
      let x = off + sx + p.point.x + 16;
      if (x + tip.offsetWidth > el.clientWidth - 4) x = off + sx + p.point.x - tip.offsetWidth - 16;
      const y = Math.max(4, Math.min(el.clientHeight - tip.offsetHeight - 4, p.point.y - tip.offsetHeight - 12));
      tip.style.left = Math.max(4, x) + "px";
      tip.style.top = y + "px";
    });
  }
  const dailyGet = (arr) => (t) => { const i = idxOf(t); return i >= 0 && i < N ? arr[i] : null; };

  // Bands behind the (transparent) chart. v: [[i0, i1] ...] in daily index; box: {from, hi, lo, series, color, label}
  function bandLayer(c, el, getV, base, box) {
    const layer = document.createElement("div");
    layer.className = "bands";
    el.insertBefore(layer, el.firstChild);
    let raf = 0;
    const draw = () => {
      cancelAnimationFrame(raf);
      raf = requestAnimationFrame(() => {
        const ts = c.timeScale();
        const leftW = c.priceScale("left").width();
        const plotW = el.clientWidth - leftW - c.priceScale("right").width();
        const half = Math.max(0.5, (ts.options().barSpacing || 6) / 2);
        let html = "";
        for (const [a, b] of getV()) {
          const x1 = ts.logicalToCoordinate(a - base), x2 = ts.logicalToCoordinate(b - base);
          if (x1 == null || x2 == null) continue;
          const l = Math.max(0, x1 - half), r = Math.min(plotW, x2 + half);
          if (r > l) html += `<i style="left:${(leftW + l).toFixed(1)}px;width:${(r - l).toFixed(1)}px;background:${C.band}"></i>`;
        }
        if (box) {
          const x1 = ts.logicalToCoordinate(box.from - base);
          const y1 = box.series.priceToCoordinate(box.hi), y2 = box.series.priceToCoordinate(box.lo);
          if (x1 != null && y1 != null && y2 != null) {
            const l = Math.max(0, x1);
            html += `<i class="box" style="left:${(leftW + l).toFixed(1)}px;width:${Math.max(0, plotW - l).toFixed(1)}px;top:${y1.toFixed(1)}px;height:${Math.max(2, y2 - y1).toFixed(1)}px;background:${box.color}"></i>`;
            if (box.label && l > 160) html += `<b style="right:${(el.clientWidth - leftW - l + 8).toFixed(1)}px;top:${((y1 + y2) / 2).toFixed(1)}px">${esc(box.label)}</b>`;
          }
        }
        layer.innerHTML = html;
      });
    };
    c.timeScale().subscribeVisibleLogicalRangeChange(draw);
    c.timeScale().subscribeSizeChange(draw);
    c.subscribeCrosshairMove(draw);   // catches price-axis autoscale changes after zoom
    draw();
    return draw;
  }

  function syncCharts(a, b, sa, sb) {
    let lock = false;
    const link = (x, y) => x.timeScale().subscribeVisibleLogicalRangeChange((r) => {
      if (lock || !r) return;
      lock = true; y.timeScale().setVisibleLogicalRange(r); lock = false;
    });
    link(a, b); link(b, a);
    const cross = (x, y, sy, getY) => x.subscribeCrosshairMove((p) => {
      if (!p || p.time == null) { y.clearCrosshairPosition(); return; }
      const v = getY(p.time);
      if (v != null) y.setCrosshairPosition(v, p.time, sy);
    });
    return cross;
  }

  // ------------------------------------------------------------------ detail views
  function shell(key, card, extraTop, body) {
    const det = card.detail;
    const stats = det.stats.map((s) => `<div class="stat"><div class="k">${esc(s.k)}</div><div class="v">${esc(s.v)}</div></div>`).join("");
    return `<div class="detail fade">
      <div><button class="back" id="back">← 전체 지표</button></div>
      <div style="display:flex;flex-direction:column;gap:8px">
        <div class="kicker">${esc(det.kicker)} ${extraTop || ""}</div>
        <div class="title-wrap"><h2>${esc(det.title)}</h2>
          <svg viewBox="0 0 300 14" preserveAspectRatio="none" aria-hidden="true"><path class="draw" d="M2 8 C 60 4, 120 11, 180 6 S 270 5, 298 9" fill="none" stroke="#F2D98A" stroke-width="2.4" stroke-linecap="round" vector-effect="non-scaling-stroke"/></svg>
        </div>
      </div>
      <div class="stats">${stats}</div>
      ${body}
      <div class="notes">
        <div class="memo">${esc(det.memo)}</div>
        <div class="note"><div>${esc(det.note)}</div><div class="src">${esc(det.src)}</div></div>
      </div>
      ${det.method ? `<div class="panel method"><h3>계산 방법</h3><ol>${det.method.map((m) => `<li>${esc(m)}</li>`).join("")}</ol></div>` : ""}
    </div>`;
  }

  const LEG = {
    band: (t) => `<span><i style="background:${C.band};border:1px solid ${C.green}"></i>${esc(t)}</span>`,
    brown: (t) => `<span><i style="background:${C.brown};border:1px solid ${C.orange}"></i>${esc(t)}</span>`,
    line: (c, t) => `<span><i class="sw-line" style="border-color:${c}"></i>${esc(t)}</span>`,
    dash: (c, t) => `<span><i class="sw-dash" style="border-color:${c}"></i>${esc(t)}</span>`,
    dot: (c, t) => `<span><i class="sw-dot" style="background:${c}"></i>${esc(t)}</span>`,
  };
  const panel = (title, legend, charts) => `<div class="panel"><div class="panel-h"><b>${esc(title)}</b><span class="legend">${legend}</span></div>${charts}</div>`;

  function viewMvrv() {
    const d = D.daily;
    app.innerHTML = shell("mvrv", D.mvrv, staleBadge("coinmetrics"),
      panel("비트코인 가격 (로그)", LEG.band("조건 충족 구간 (MVRV 1 미만)"), `<div class="chart" id="c1"></div>`
        + `<div class="panel-h" style="margin-top:6px"><b>아래 차트 · MVRV</b><span>1 미만이면 평균 보유자가 손실 중 (역사적 바닥권)</span></div><div class="chart short" id="c2"></div>`));
    const el1 = document.getElementById("c1"), el2 = document.getElementById("c2");
    // the first months (MVRV above 100, price near $0.05) would flatten both axes: start like the realized chart
    const s0 = Math.max(0, d.real.findIndex((v) => v != null && v >= 0.05));
    const c1 = mkChart(el1, { rightPriceScale: { mode: LW.PriceScaleMode.Logarithmic } });
    const c2 = mkChart(el2);
    const p = addLine(c1, sdata(d.price, s0, N - 1), { color: C.blue, lineWidth: 2 });
    const m = addLine(c2, sdata(d.mvrv, s0, N - 1), { color: C.orange, lineWidth: 1.5,
      priceFormat: { type: "custom", minMove: 0.001, formatter: (v) => v.toFixed(2) } });
    m.createPriceLine({ price: 1, color: "#BDBDBD", lineStyle: LW.LineStyle.Dashed, lineWidth: 1, axisLabelVisible: true, title: "조건 1.0" });
    const zones = runsOf(d.mvrv, (v) => v < 1, s0, N - 1);
    bandLayer(c1, el1, () => zones, s0);
    bandLayer(c2, el2, () => zones, s0);
    const items = [
      { label: "비트코인 가격", color: C.blue, get: dailyGet(d.price), f: usd },
      { label: "MVRV", color: C.orange, get: dailyGet(d.mvrv), f: (v) => v.toFixed(3) },
    ];
    const head = (t) => { const v = dailyGet(d.mvrv)(t); return esc(dateOf(t)) + (v != null && v < 1 ? ' · <span class="met">조건 충족</span>' : ""); };
    tooltip(c1, el1, items, head);
    tooltip(c2, el2, items, head);
    const cross = syncCharts(c1, c2);
    cross(c1, c2, m, dailyGet(d.mvrv));
    cross(c2, c1, p, dailyGet(d.price));
    c1.timeScale().fitContent();
  }

  function viewReal() {
    const d = D.daily, r = D.realized;
    app.innerHTML = shell("real", r, staleBadge("coinmetrics") + ' <span class="stale" style="color:#CFCFCF;border-color:#3A3A3A">추정 저점은 자체 계산</span>',
      panel("비트코인 가격 · 실현 가격 (로그)", LEG.line(C.blue, "가격") + LEG.dash(C.white, "실현 가격") + LEG.dot(C.green, "하락장 바닥 (실현가 대비 배수)"),
        `<div class="chart" id="c1"></div>`)
      + panel("확대 · 2024년부터", LEG.brown(`추정 저점 구간 (실현가 × ${r.floor.k[0].toFixed(2)}~${r.floor.k[2].toFixed(2)}, 자체 계산)`),
        `<div class="chart" id="c2"></div>`));
    const el1 = document.getElementById("c1"), el2 = document.getElementById("c2");
    const items = [
      { label: "비트코인 가격", color: C.blue, get: dailyGet(d.price), f: usd },
      { label: "실현 가격", color: C.white, get: dailyGet(d.real), f: usd },
      { label: "가격 ÷ 실현가", color: C.orange, get: (t) => { const i = idxOf(t); return d.price[i] && d.real[i] ? d.price[i] / d.real[i] : null; }, f: (v) => v.toFixed(2) + "×" },
    ];
    // full history
    // the first weeks' realized price is near 0 and would stretch the log axis: start where it passes $0.05
    const s0 = Math.max(0, d.real.findIndex((v) => v != null && v >= 0.05));
    const c1 = mkChart(el1, { rightPriceScale: { mode: LW.PriceScaleMode.Logarithmic } });
    addLine(c1, sdata(d.real, s0, N - 1), { color: C.white, lineWidth: 1.5, lineStyle: LW.LineStyle.Dashed });
    const p1 = addLine(c1, sdata(d.price, s0, N - 1), { color: C.blue, lineWidth: 2 });
    p1.setMarkers(r.bottoms.map((b) => ({ time: toTime(b.date), position: "belowBar", color: C.green, shape: "circle", text: b.multiple.toFixed(2) + "×" })));
    tooltip(c1, el1, items);
    c1.timeScale().fitContent();
    // since 2024 with the estimated floor
    const i0 = Math.max(0, idxOf(toTime("2024-01-01")));
    const c2 = mkChart(el2, { rightPriceScale: { mode: LW.PriceScaleMode.Logarithmic }, handleScale: { axisPressedMouseMove: { time: true, price: false } } });
    const r2 = addLine(c2, sdata(d.real, i0, N - 1), { color: C.white, lineWidth: 1.5, lineStyle: LW.LineStyle.Dashed });
    const p2 = addLine(c2, sdata(d.price, i0, N - 1), { color: C.blue, lineWidth: 2,
      autoscaleInfoProvider: (orig) => { const o = orig(); if (o) o.priceRange.minValue = Math.min(o.priceRange.minValue, r.floor.lo * 0.95); return o; } });
    p2.setMarkers([{ time: timeOf(N - 1), position: "inBar", color: C.orange, shape: "circle", size: 1 }]);
    void r2;
    const from = Math.max(i0, N - 1 - Math.round((N - 1 - i0) * 0.15));
    bandLayer(c2, el2, () => [], i0, { from, hi: r.floor.hi, lo: r.floor.lo, series: p2, color: C.brown, label: "추정 저점 " + usd(r.floor.mid) });
    tooltip(c2, el2, items.concat([{ label: "추정 저점 가운데", color: C.brown, get: (t) => idxOf(t) >= from ? r.floor.mid : null, f: usd }]));
    c2.timeScale().fitContent();
  }

  function viewRisk() {
    const d = D.daily, k = D.risk;
    const i0 = d.risk.findIndex((v) => v != null);
    app.innerHTML = shell("risk", k, staleBadge("coinmetrics"),
      panel("비트코인 가격 (로그)", LEG.line(C.orange, "온체인 리스크 지수 (자체, 오른쪽 축)") + LEG.band("조건 충족 (10 미만)"), `<div class="chart" id="c1"></div>`));
    const el = document.getElementById("c1");
    const c = mkChart(el, { leftPriceScale: { visible: true, mode: LW.PriceScaleMode.Logarithmic }, rightPriceScale: { visible: true } });
    const rk = addLine(c, sdata(d.risk, i0, N - 1), { color: C.orange, lineWidth: 1, priceScaleId: "right",
      priceFormat: { type: "custom", minMove: 0.1, formatter: (v) => v.toFixed(0) },
      autoscaleInfoProvider: () => ({ priceRange: { minValue: 0, maxValue: 100 } }) });
    rk.createPriceLine({ price: 10, color: "#BDBDBD", lineStyle: LW.LineStyle.Dashed, lineWidth: 1, axisLabelVisible: true, title: "" });
    addLine(c, sdata(d.price, i0, N - 1), { color: C.blue, lineWidth: 2, priceScaleId: "left" });
    const zones = runsOf(d.risk, (v) => v < 10, i0, N - 1);
    bandLayer(c, el, () => zones, i0);
    tooltip(c, el, [
      { label: "비트코인 가격", color: C.blue, get: dailyGet(d.price), f: usd },
      { label: "리스크 지수", color: C.orange, get: dailyGet(d.risk), f: (v) => v.toFixed(1) },
    ], (t) => { const v = dailyGet(d.risk)(t); return esc(dateOf(t)) + (v != null && v < 10 ? ' · <span class="met">조건 충족</span>' : ""); });
    c.timeScale().fitContent();
  }

  function viewHolders() {
    const d = D.daily, hd = D.holders;
    const { i0, lth, sth } = holderSeries();
    const start = D.daily.holders[0][0];
    app.innerHTML = shell("holders", hd, staleBadge("holders") + ' <span class="stale" style="color:#CFCFCF;border-color:#3A3A3A">약 1주 지연</span>',
      panel(`가격 · 보유자 평단 (로그, ${Number(start.slice(0, 4))}년 ${Number(start.slice(5, 7))}월부터)`,
        LEG.line(C.blue, "가격") + LEG.line(C.orange, "단기 보유자") + LEG.dash(C.white, "장기 보유자"), `<div class="chart" id="c1"></div>`));
    const el = document.getElementById("c1");
    const c = mkChart(el, { rightPriceScale: { mode: LW.PriceScaleMode.Logarithmic } });
    addLine(c, sdata(sth, i0, N - 1), { color: C.orange, lineWidth: 1.5 });
    addLine(c, sdata(lth, i0, N - 1), { color: C.white, lineWidth: 1.5, lineStyle: LW.LineStyle.Dashed });
    addLine(c, sdata(d.price, i0, N - 1), { color: C.blue, lineWidth: 2 });
    tooltip(c, el, [
      { label: "비트코인 가격", color: C.blue, get: dailyGet(d.price), f: usd },
      { label: "단기 보유자 평단", color: C.orange, get: dailyGet(sth), f: usd },
      { label: "장기 보유자 평단", color: C.white, get: dailyGet(lth), f: usd },
    ]);
    c.timeScale().fitContent();
  }

  const ROI_BASE = 3650 * DAY;   // x axis = days after the reference day (offset keeps times positive)
  function viewRoi() {
    const r = D.roi;
    if (!roiState.key) roiState.key = r.default;
    if (!r.detail) { app.innerHTML = errorHtml(); return; }
    app.innerHTML = shell("roi", r, staleBadge("coinmetrics"),
      `<div class="panel"><div class="chips" id="keys"></div><div class="chips" id="lines"></div><div class="chart" id="c1"></div></div>`);
    drawRoi();
  }
  function drawRoi() {
    const r = D.roi, A = r.anchors[roiState.key];
    const lines = A.lines;
    lines.forEach((l) => { const id = roiState.key + l.t; if (!(id in roiState.off)) roiState.off[id] = !!l.off; });
    const isOff = (l) => roiState.off[roiState.key + l.t];
    document.getElementById("keys").innerHTML = `<span>기준점</span>` + Object.entries(r.anchors).map(([k, a]) =>
      `<button class="chip${k === roiState.key ? " on" : ""}" data-k="${k}" aria-pressed="${k === roiState.key}">${esc(a.label)}</button>`).join("");
    document.getElementById("lines").innerHTML = `<span>겹쳐 볼 선</span>` + lines.map((l, i) =>
      `<button class="chip${isOff(l) ? " off" : ""}" data-i="${i}" aria-pressed="${!isOff(l)}" style="color:${l.c};border-color:${l.c}">${esc(l.t)} · ${esc(l.end)}</button>`).join("");
    document.querySelectorAll("#keys .chip").forEach((b) => b.addEventListener("click", () => { roiState.key = b.dataset.k; drawRoi(); }));
    document.querySelectorAll("#lines .chip").forEach((b) => b.addEventListener("click", () => {
      const l = lines[+b.dataset.i]; roiState.off[roiState.key + l.t] = !isOff(l); drawRoi();
    }));
    const el = document.getElementById("c1");
    charts.forEach(dropChart);
    charts = [];
    el.innerHTML = "";
    const dayOf = (t) => Math.round((t - ROI_BASE) / DAY);
    const c = mkChart(el, {
      rightPriceScale: { mode: LW.PriceScaleMode.Logarithmic },
      timeScale: { tickMarkFormatter: (t) => dayOf(t) + "일", rightOffset: 4 },
      localization: { timeFormatter: (t) => dayOf(t) + "일" },
    });
    const fmt = { type: "custom", minMove: 0.0001, formatter: (v) => pctR(v) };
    const shown = lines.filter((l) => !isOff(l));
    const ser = shown.map((l) => [l, addLine(c, l.values.map((v, i) => ({ time: ROI_BASE + i * DAY, value: v })),
      { color: l.c, lineWidth: +l.w, priceFormat: fmt })]);
    if (ser.length) ser[0][1].createPriceLine({ price: 1, color: "#555", lineWidth: 1, lineStyle: LW.LineStyle.Solid, axisLabelVisible: false, title: "" });
    tooltip(c, el, shown.map((l) => ({ label: l.t, color: l.c, get: (t) => l.values[dayOf(t)] ?? null, f: pctR })),
      (t) => `기준일 뒤 ${dayOf(t)}일`);
    if (!shown.length) el.insertAdjacentHTML("beforeend", `<p class="tip" style="display:block;left:12px;top:12px">켜진 선이 없어요. 위 칩을 눌러 보세요.</p>`);
    c.timeScale().fitContent();
  }

  function viewRates() {
    const r = D.rates;
    if (!r) { app.innerHTML = errorHtml(); return; }
    app.innerHTML = shell("rates", r, ratesStale(),
      panel("정책금리 (2010년부터)", LEG.line(C.blue, "미국 상단") + LEG.dash(C.blue, "미국 하단") + LEG.line(C.orange, "일본") + LEG.dash(C.white, "한국"),
        `<div class="chart" id="c1"></div>`));
    const el = document.getElementById("c1");
    const c = mkChart(el);
    const fmt = { type: "custom", minMove: 0.001, formatter: (v) => v.toFixed(2) + "%" };
    const data = {};
    const us = r.countries.US;
    data.US_L = us.steps_lo ? rateDaily(us, "2010-01-01", "steps_lo") : null;
    for (const [k, cc] of Object.entries(r.countries)) {
      data[k] = rateDaily(cc, "2010-01-01");
      addLine(c, data[k], { color: RATE_COLOR[k], lineWidth: k === "US" ? 2 : 1.5, lineType: LW.LineType.WithSteps,
        lineStyle: k === "KR" ? LW.LineStyle.Dashed : LW.LineStyle.Solid, priceFormat: fmt });
    }
    if (data.US_L) addLine(c, data.US_L, { color: C.blue, lineWidth: 1, lineType: LW.LineType.WithSteps, lineStyle: LW.LineStyle.Dashed, priceFormat: fmt });
    const getter = (k) => { if (!data[k]) return () => null; const m = new Map(data[k].map((p) => [p.time, p.value])); return (t) => m.get(t) ?? null; };
    const gU = getter("US"), gL = getter("US_L");
    const usText = (t) => { const hi = gU(t), lo = gL(t); return hi == null ? null : lo != null && Math.abs(hi - lo) > 1e-9 ? `${lo.toFixed(2)}~${hi.toFixed(2)}%` : hi.toFixed(2) + "%"; };
    tooltip(c, el, Object.entries(r.countries).map(([k, cc]) => k === "US"
      ? { label: "미국", color: RATE_COLOR.US, get: usText, f: (v) => v }
      : { label: cc.name, color: RATE_COLOR[k], get: getter(k), f: (v) => v.toFixed(2) + "%" }),
      (t) => { const u = gU(t), jp = getter("JP")(t); return esc(dateOf(t)) + (u != null && jp != null ? ` · 미국 상단-일본 ${(u - jp).toFixed(2)}%p` : ""); });
    fitPad(c, data.US.length, el);
  }

  const VIEWS = { mvrv: viewMvrv, real: viewReal, risk: viewRisk, holders: viewHolders, roi: viewRoi, rates: viewRates };

  function detailSkeleton() {
    app.innerHTML = failed ? errorHtml() : `<div class="detail" aria-busy="true">
      <div class="sk" style="width:120px;height:38px"></div><div class="sk" style="width:40%;height:32px"></div>
      <div class="stats"><div class="sk" style="height:80px"></div><div class="sk" style="height:80px"></div><div class="sk" style="height:80px"></div></div>
      <div class="sk" style="height:380px"></div><div class="sk" style="height:140px"></div></div>`;
  }

  // ------------------------------------------------------------------ routing
  function currentView() {
    const m = /^#\/(\w+)/.exec(location.hash);
    return m && VIEWS[m[1]] ? m[1] : "home";
  }
  function render() {
    charts.forEach(dropChart);
    charts = [];
    const v = currentView();
    if (v === "home") {
      renderHome();
      document.title = "비트코인 지표 보드 · MA Desk";
      return;
    }
    if (!D) { detailSkeleton(); return; }
    try { VIEWS[v](); } catch (e) { console.error(e); failed = e.message; app.innerHTML = errorHtml(); return; }
    const t = app.querySelector("h2");
    document.title = (t ? t.textContent + " · " : "") + "MA Desk";
    const back = document.getElementById("back");
    if (back) back.addEventListener("click", () => {
      if (cameFromHome && history.length > 1) history.back();
      else location.hash = "#/";
    });
  }
  window.addEventListener("hashchange", () => {
    if (/^#[A-Za-z]+$/.test(location.hash)) { location.replace("desk.html" + location.hash); return; }
    if (currentView() === "home") cameFromHome = false;
    window.scrollTo(0, 0);
    render();
  });

  render();   // skeleton first
  fetch("data/indicators.json", { cache: "no-store" })
    .then((r) => { if (!r.ok) throw new Error("HTTP " + r.status); return r.json(); })
    .then((j) => {
      D = j;
      T0 = toTime(D.daily.start);
      N = D.daily.price.length;
      asofEl.innerHTML = `데이터 ${esc(koDate(D.asof))} 기준<br>온체인은 하루 1번, 매시간 확인`;
      render();
    })
    .catch((e) => { failed = e.message; asofEl.textContent = ""; render(); });
  if (REDUCED) document.documentElement.classList.add("reduced");
})();
