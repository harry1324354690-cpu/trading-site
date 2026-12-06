/* MA Desk page. Reads data/summary.json and data/<SYMBOL>.json written by engine/build.py.
   All numbers come from the rule engine; this file only lays them out. */
(function () {
  "use strict";

  const TF_KO = { "1h": "1시간봉", "4h": "4시간봉", "1d": "일봉", "1w": "주봉" };
  const STATE_KO = { UP_CONF: "상승 확정", UP_TRY: "상승 시도", SIDE: "횡보", DOWN_TRY: "하락 시도", DOWN_CONF: "하락 확정" };
  const STATE_COLOR = { UP_CONF: "#1f9d55", UP_TRY: "#a8e0bd", SIDE: "#d9d9de", DOWN_TRY: "#f4b8b3", DOWN_CONF: "#e0453a" };
  const MAS = [7, 21, 60, 120, 224, 365];
  // 7 light sky blue, 21 light green, then heavier and darker towards black
  const MA_COLOR = { 7: "#7cc8f0", 21: "#86d29a", 60: "#6b7280", 120: "#4b5563", 224: "#2b3036", 365: "#0d0d0d" };
  const MA_WIDTH = { 7: 1.5, 21: 1.5, 60: 1.5, 120: 1.75, 224: 2, 365: 2.25 };
  const GRADE_CLASS = { "유력": "g1", "충분": "g2", "적절": "g3" };
  const KST = 9 * 3600;

  let summary = null;
  let charts = [];
  let bandLevel = "유력";   // which divergence grades are shaded on the chart
  let repaint = null;
  let planChart = null;
  const STRUCT_BARS = 720;
  let current = null;      // data of the symbol on screen
  let planMode = null;     // "buy" | "sell" for the plan chart
  const PLAN_BARS = 180;   // first view of the plan chart; older closes appear when zooming out
  const MAIN_BARS = 300;   // first view of the main chart
  let ltCharts = [];
  let ltRange = "holders";
  const LT_COLOR = { lth: "#1e3a8a", sth: "#c2410c", accum: "#15803d" };
  const HL = { sup: "rgba(170, 240, 90, 0.38)", res: "rgba(255, 140, 200, 0.32)" }; // highlighter tints

  // ---------- helpers ----------
  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  function fmt(v) {
    if (v === null || v === undefined || Number.isNaN(v)) return "-";
    const a = Math.abs(v);
    const d = a >= 1000 ? 2 : a >= 10 ? 3 : 4;
    return v.toLocaleString("en-US", { maximumFractionDigits: d });
  }
  function kst(iso, withYear) {
    const d = new Date(new Date(iso).getTime() + KST * 1000);
    const p = (n) => String(n).padStart(2, "0");
    const md = `${p(d.getUTCMonth() + 1)}/${p(d.getUTCDate())} ${p(d.getUTCHours())}:${p(d.getUTCMinutes())}`;
    return withYear ? `${d.getUTCFullYear()}/${md}` : md;
  }
  const gradePill = (g) => (g ? `<span class="grade ${GRADE_CLASS[g]}">${esc(g)}</span>` : "");
  const statePill = (l) => `<span class="pill s-${l}">${STATE_KO[l]}</span>`;
  const signed = (n) => (n > 0 ? `+${n}` : `${n}`);

  async function getJSON(path) {
    const r = await fetch(path, { cache: "no-store" });
    if (!r.ok) throw new Error(`${path}: HTTP ${r.status}`);
    return r.json();
  }

  // ---------- tabs ----------
  function renderTabs(current) {
    document.getElementById("tabs").innerHTML = summary.symbols
      .map((s) => `<a class="tab" href="#${s.symbol}" ${s.symbol === current ? 'aria-current="page"' : ""}>
          <span class="dot" style="background:${STATE_COLOR[s.label_4h]}" title="4시간봉 ${esc(s.label_ko_4h)}"></span>${esc(s.name)}</a>`)
      .join("");
  }

  // ---------- page ----------
  function render(d) {
    planMode = d.zones.buy ? "buy" : d.zones.sell ? "sell" : null;
    const H = d.headlines;
    const t4 = d.timeframes["4h"];
    const app = document.getElementById("app");
    app.innerHTML = `
      ${hero(d, H)}
      ${section(1, "판단 근거 1 · 이평선 배열과 다이버전스", H.phase, phaseBody(d) + divBody(d), false)}
      ${section(2, "판단 근거 2 · 횡보·상승·하락 추세", H.structure, structBody(d), true)}
      ${d.trend ? section(3, "총정리 · 익절 기준", { title: d.trend.title, detail: d.trend.detail }, trendBody(d), false) : ""}
      ${section(4, "시간대 비교 (이평 배열)", H.compare, compareBody(d), true)}
      ${section(5, "다음 방향", H.direction, directionBody(d), false)}
      ${section(6, "살 곳", H.where, whereBody(d), true)}
      ${section(7, "손절", H.stop, stopBody(d), false, true)}
      ${H.longterm && d.longterm ? section(8, "장기 관점 · 비트코인만", H.longterm, longtermBody(d), true) : ""}
      <section class="section alt" id="ai"><div class="wrap"></div></section>
      <section class="section easy"><div class="wrap">${easyBody()}</div></section>
      <section class="section alt"><div class="wrap rules">${rulesBody()}</div></section>`;
    tintWords(app);
    drawChart(d);
    drawStructChart(d);
    drawPlanChart(d);
    drawLongterm(d);
    renderFooter(d);
    document.title = `${d.name} ${STATE_KO[t4.label]} · MA Desk`;
  }

  function hero(d, H) {
    const badges = [];
    if (d.sample) badges.push(`<span class="badge alert">샘플 데이터 — 실제 가격 아님</span>`);
    if (d.stale) badges.push(`<span class="badge warn">일부 데이터가 갱신되지 않음 (직전 데이터 사용)</span>`);
    if (d.timeframes["4h"].setup) badges.push(`<span class="badge star">★ 선호 셋업 진행 중</span>`);
    (d.div_active || []).forEach((v) => badges.push(`<span class="badge ${v.type === "bull" ? "up" : "down"}">${TF_KO[v.tf]} ${v.type === "bull" ? "상승" : "하락"} 다이버전스 진행 중 (${v.age}/${v.max_age}봉)</span>`));
    const near = d.proximity.filter((p) => p.near);
    near.forEach((p) => badges.push(`<span class="badge">${TF_KO[p.tf]} ${p.ma}선 근접 (${signed(p.dist_pct)}%)</span>`));
    return `
      <section class="hero wrap">
        <p class="eyebrow">${esc(d.name)}</p>
        <p class="price num">${fmt(d.price)}</p>
        <p class="price-meta">${kst(d.price_time)} KST 마감 1시간봉 종가 · ${esc(d.sources["1h"]?.source || d.sources["4h"].source)}</p>
        ${badges.length ? `<div class="badges">${badges.join("")}</div>` : ""}
        <div class="tf-tiles">${["1h", "4h", "1d", "1w"].map((tf) => {
          const t = d.timeframes[tf];
          if (!t) return "";
          const s = t.struct;
          const kind = s.state > 0 ? "up" : s.state < 0 ? "down" : "side";
          return `<a class="tf-tile ${kind}" href="#s2" data-jump="s2"><span class="tf-k">${TF_KO[tf]}</span>
            <span class="tf-v">${esc(s.name)}</span>
            <span class="tf-s">${s.bars}봉째${s.strength ? " · " + s.strength : ""}</span><span class="tf-s">이평 ${STATE_KO[t.label]}</span></a>`;
        }).join("")}</div>
        <ol class="glance">
          ${[["이평 배열", H.phase, 1], ["추세 구간", H.structure, 2], ["총정리", d.trend, 3], ["시간대 비교", H.compare, 4], ["다음 방향", H.direction, 5], ["살 곳", H.where, 6], ["손절", H.stop, 7], ["장기 관점", H.longterm, 8]].filter(([, h]) => h)
            .map(([k, h, n]) => `<li><a href="#s${n}" data-jump="s${n}"><span class="glance-k">${k}</span>
              <span class="glance-v">${h.grade ? gradePill(h.grade) : ""}${esc(h.title)}</span></a></li>`).join("")}
        </ol>
      </section>`;
  }

  function section(n, name, h, body, alt, bigStop) {
    const title = bigStop ? `<p class="stop-big">${esc(h.title)}</p>` : `<h2>${h.grade ? gradePill(h.grade) : ""}${esc(h.title)}</h2>`;
    return `
      <section class="section ${alt ? "alt" : ""}" id="s${n}">
        <div class="wrap">
          <p class="step">${String(n).padStart(2, "0")} · ${name}</p>
          ${title}
          <p class="lead">${esc(h.detail)}</p>
          ${body}
        </div>
      </section>`;
  }

  // ---------- 1. phase ----------
  function phaseBody(d) {
    const legend = MAS.map((n) => `<span><i style="background:${MA_COLOR[n]}"></i>${n}선</span>`).join("");
    return `
      <div class="card chart-card">
        <div class="legend">${legend}
          <span><i class="box" style="background:rgba(52,199,89,.18)"></i>상승 다이버전스</span>
          <span><i class="box" style="background:rgba(255,59,48,.16)"></i>하락 다이버전스</span>
        </div>
        <div class="band-ctl" role="group" aria-label="다이버전스 표시 등급">
          <span class="small">다이버전스 표시</span>
          ${["유력", "유력·충분", "전체"].map((k) => `<button type="button" data-band="${k}" aria-pressed="${k === bandLevel}">${k === "유력" ? "유력만" : k}</button>`).join("")}
        </div>
        <div id="chart"></div>
        <div class="rsi-label"><span>RSI 14</span><span class="small">${summary.div.bear_min} 위 과매수 · ${summary.div.bull_max} 아래 과매도 · 선으로 이은 두 점이 다이버전스</span></div>
        <div id="rsichart"></div>
      </div>
      <p class="small" style="margin-top:10px">4시간봉 최근 ${MAIN_BARS}봉(축소하면 ${d.chart4h.bars.length}봉까지), 시각은 한국 시간. 다이버전스는 두 고·저점 사이를 연하게 칠하고, 가격과 RSI에서 그 두 점을 선으로 이었습니다.
        상승 다이버전스: 가격 저점은 낮아졌는데 RSI 저점은 높아짐. 하락 다이버전스: 가격 고점은 높아졌는데 RSI 고점은 낮아짐.</p>`;
  }

  const baseChartOptions = (LW, extra) => Object.assign({
    autoSize: true,
    localization: { priceFormatter: (v) => fmt(v), locale: "ko-KR" },
    layout: { background: { color: "transparent" }, textColor: "#86868b", fontSize: 11, fontFamily: getComputedStyle(document.documentElement).fontFamily },
    grid: { vertLines: { visible: false }, horzLines: { color: "rgba(0,0,0,0.05)" } },
    rightPriceScale: { borderVisible: false, minimumWidth: 72 },
    timeScale: { borderVisible: false, timeVisible: true, secondsVisible: false },
    crosshair: { mode: LW.CrosshairMode.Normal },
    handleScroll: { vertTouchDrag: false },
  }, extra || {});

  // 상승 / 하락 / 횡보 words in plain text get a light highlighter so the leaning side shows at a glance
  const TINT_RE = /(상승|하락)(?: 추세| 확정| 시도| 다이버전스| 근거| 유력| 충분| 쪽| 흐름)?|정배열|역배열|횡보/g;
  const TINT_SKIP = ".rules,.easy,.step,h3.sub,tr.th,.row-sub,.plan h3,.lt-help,.chart-card,script,style,svg,button,canvas,.up-txt,.down-txt,.pill,.badge,.grade,.dstat,.tf-tile,.legend,.tabs,.w-up,.w-down,.w-side,[id$=chart],.tv-lightweight-charts,nav";
  function tintWords(root) {
    if (!root) return;
    const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT, {
      acceptNode: (n) => (!/[상하횡정역]/.test(n.nodeValue) || n.parentElement.closest(TINT_SKIP) ? NodeFilter.FILTER_REJECT : NodeFilter.FILTER_ACCEPT),
    });
    const nodes = [];
    while (walker.nextNode()) nodes.push(walker.currentNode);
    nodes.forEach((n) => {
      const t = n.nodeValue;
      TINT_RE.lastIndex = 0;
      if (!TINT_RE.test(t)) return;
      TINT_RE.lastIndex = 0;
      const frag = document.createDocumentFragment();
      let last = 0, m;
      while ((m = TINT_RE.exec(t))) {
        if (m.index > last) frag.appendChild(document.createTextNode(t.slice(last, m.index)));
        const w = m[0];
        const span = document.createElement("span");
        span.className = /상승|정배열/.test(w) ? "w-up" : /하락|역배열/.test(w) ? "w-down" : "w-side";
        span.textContent = w;
        frag.appendChild(span);
        last = m.index + w.length;
      }
      if (last < t.length) frag.appendChild(document.createTextNode(t.slice(last)));
      n.parentNode.replaceChild(frag, n);
    });
  }

  // every chart keeps empty space on the right (RIGHT_PAD of the visible width) so the last bar and
  // the price labels are not squeezed against the axis
  const RIGHT_PAD = 0.12;
  function viewLast(c, len, bars) {
    const n = Math.min(len, bars);
    c.timeScale().setVisibleLogicalRange({ from: len - n, to: len - 1 + n * RIGHT_PAD / (1 - RIGHT_PAD) });
  }

  // light vertical bands drawn over a chart (pointer-events off), positioned by bar index
  function bandLayer(c, el) {
    const layer = document.createElement("div");
    layer.className = "bands";
    el.appendChild(layer);
    return (bands) => {
      const ts = c.timeScale();
      const half = (ts.options().barSpacing || 6) / 2;
      const plotW = el.clientWidth - c.priceScale("right").width();
      layer.innerHTML = bands.map((x) => {
        const x1 = ts.logicalToCoordinate(x.a), x2 = ts.logicalToCoordinate(x.b);
        if (x1 === null || x2 === null) return "";
        const l = Math.max(0, x1 - half), r = Math.min(plotW, x2 + half);
        return r > l ? `<i style="left:${l}px;width:${r - l}px;background:${x.color}"></i>` : "";
      }).join("");
    };
  }

  function drawChart(d) {
    charts.forEach((c) => c.remove());
    charts = [];
    const el = document.getElementById("chart");
    const rel = document.getElementById("rsichart");
    if (!el || !window.LightweightCharts) return;
    const LW = window.LightweightCharts;
    const precision = d.price >= 1000 ? 2 : 3;
    const bars = d.chart4h.bars;
    const t = (b) => b.t + KST; // chart library shows UTC; shift to show KST
    const index = new Map(bars.map((b, i) => [b.t, i]));

    const main = LW.createChart(el, baseChartOptions(LW, { timeScale: { visible: false } }));
    const rsiC = LW.createChart(rel, baseChartOptions(LW, {
      localization: { priceFormatter: (v) => v.toFixed(0), locale: "ko-KR" },
      grid: { vertLines: { visible: false }, horzLines: { visible: false } },
      rightPriceScale: { borderVisible: false, minimumWidth: 72, scaleMargins: { top: 0.06, bottom: 0.06 } },
    }));
    rsiC.applyOptions({ layout: { attributionLogo: false } }); // attribution stays on the main chart
    charts.push(main, rsiC);

    const candles = main.addCandlestickSeries({
      upColor: "#1f9d55", downColor: "#e0453a", borderVisible: false,
      wickUpColor: "#1f9d55", wickDownColor: "#e0453a",
      priceFormat: { type: "price", precision, minMove: 1 / 10 ** precision },
    });
    candles.setData(bars.map((b) => ({ time: t(b), open: b.o, high: b.h, low: b.l, close: b.c })));
    MAS.forEach((n) => {
      const pts = bars.filter((b) => b[`ma${n}`] !== null).map((b) => ({ time: t(b), value: b[`ma${n}`] }));
      if (!pts.length) return;
      main.addLineSeries({ color: MA_COLOR[n], lineWidth: MA_WIDTH[n], priceLineVisible: false, lastValueVisible: false, crosshairMarkerVisible: false }).setData(pts);
    });
    // trend setup: past entries as arrows (green = profit, red = loss), live levels as lines
    const tr = d.trend;
    if (tr) {
      const first = bars[0].t;
      const marks = (tr.trades || []).filter((x) => Date.parse(x.time) / 1000 >= first).map((x) => ({
        time: Date.parse(x.time) / 1000 + KST,
        position: x.dir === 1 ? "belowBar" : "aboveBar",
        shape: x.dir === 1 ? "arrowUp" : "arrowDown",
        color: x.r > 0 ? "#1f9d55" : "#e0453a",
        text: `${x.r > 0 ? "+" : ""}${x.r.toFixed(1)}R`,
      }));
      const lv = tr.levels || {};
      if (lv.entry !== undefined && tr.stage === "open") {
        candles.createPriceLine({ price: lv.entry, color: "#3a3a3c", lineWidth: 1, lineStyle: 0, title: "진입" });
        candles.createPriceLine({ price: lv.stop, color: "#e0453a", lineWidth: 1, lineStyle: 2, title: "손절" });
        candles.createPriceLine({ price: lv.target, color: "#1f9d55", lineWidth: 2, lineStyle: 0, title: "익절 " + lv.target_names });
      } else if (lv.range_hi !== undefined && tr.stage === "sideways") {
        candles.createPriceLine({ price: lv.range_hi, color: "#7a5c00", lineWidth: 1, lineStyle: 2, title: "횡보 상단" });
        candles.createPriceLine({ price: lv.range_lo, color: "#7a5c00", lineWidth: 1, lineStyle: 2, title: "횡보 하단" });
      }
      marks.sort((a, z) => a.time - z.time);
      candles.setMarkers(marks);
    }

    // RSI pane: fixed 0..100 with 30 / 50 / 70 guides
    const rsiData = bars.filter((x) => x.rsi !== null).map((x) => ({ time: t(x), value: x.rsi }));
    const rsiS = rsiC.addLineSeries({
      color: "#3a3a3c", lineWidth: 1.5, priceLineVisible: false, lastValueVisible: true,
      autoscaleInfoProvider: () => ({ priceRange: { minValue: 0, maxValue: 100 } }),
    });
    rsiS.setData(rsiData);
    [[summary.div.bear_min, "과매수"], [summary.div.bull_max, "과매도"]].forEach(([v, title]) =>
      rsiS.createPriceLine({ price: v, color: "rgba(0,0,0,0.28)", lineWidth: 1, lineStyle: 2, axisLabelVisible: false, title }));
    rsiS.createPriceLine({ price: 50, color: "rgba(0,0,0,0.08)", lineWidth: 1, lineStyle: 0, axisLabelVisible: false });

    // keep both panes on the same bars
    let syncing = false;
    const link = (from, to) => from.timeScale().subscribeVisibleLogicalRangeChange((r) => {
      if (!r || syncing) return;
      syncing = true; to.timeScale().setVisibleLogicalRange(r); syncing = false;
    });
    link(main, rsiC); link(rsiC, main);
    const rsiAt = new Map(rsiData.map((p) => [p.time, p.value]));
    main.subscribeCrosshairMove((p) => {
      if (p.time && rsiAt.has(p.time)) rsiC.setCrosshairPosition(rsiAt.get(p.time), p.time, rsiS); else rsiC.clearCrosshairPosition();
    });

    // divergences: bands + connector lines on price and RSI, filtered by the grade buttons
    const COLOR = { bull: "rgba(52,199,89,0.10)", bear: "rgba(255,59,48,0.09)" };
    const LINE = { bull: "#1f9d55", bear: "#e0453a" };
    const allowed = { "유력": ["유력"], "유력·충분": ["유력", "충분"], "전체": ["유력", "충분", "적절"] };
    const chosen = () => d.chart4h.divergences.filter((dv) => allowed[bandLevel].includes(dv.grade)
      && index.has(Date.parse(dv.start) / 1000) && index.has(Date.parse(dv.end) / 1000));
    const makeBands = () => ["bull", "bear"].flatMap((type) => {
      const iv = chosen().filter((dv) => dv.type === type)
        .map((dv) => [index.get(Date.parse(dv.start) / 1000), index.get(Date.parse(dv.end) / 1000)])
        .sort((x, y) => x[0] - y[0]);
      const merged = []; // overlapping divergences merge so the tint never gets darker
      iv.forEach(([a, z]) => {
        const last = merged[merged.length - 1];
        if (last && a <= last[1] + 1) last[1] = Math.max(last[1], z); else merged.push([a, z]);
      });
      return merged.map(([a, z]) => ({ a, b: z, color: COLOR[type] }));
    });
    let connectors = [];
    const drawConnectors = () => {
      connectors.forEach(([c, s]) => c.removeSeries(s));
      connectors = [];
      chosen().forEach((dv) => {
        const s = Date.parse(dv.start) / 1000 + KST, e = Date.parse(dv.end) / 1000 + KST;
        const opt = { color: LINE[dv.type], lineWidth: 2, priceLineVisible: false, lastValueVisible: false, crosshairMarkerVisible: false, pointMarkersVisible: true };
        const ps = main.addLineSeries(opt); ps.setData([{ time: s, value: dv.price1 }, { time: e, value: dv.price2 }]);
        const rs = rsiC.addLineSeries(opt); rs.setData([{ time: s, value: dv.rsi1 }, { time: e, value: dv.rsi2 }]);
        connectors.push([main, ps], [rsiC, rs]);
      });
    };
    const paintMain = bandLayer(main, el), paintRsi = bandLayer(rsiC, rel);
    let bands = makeBands();
    const paint = () => { if (charts.length) { paintMain(bands); paintRsi(bands); } };
    viewLast(main, bars.length, MAIN_BARS);
    main.timeScale().subscribeVisibleLogicalRangeChange(paint);
    new ResizeObserver(() => requestAnimationFrame(paint)).observe(el);
    drawConnectors();
    requestAnimationFrame(paint);
    repaint = () => { bands = makeBands(); drawConnectors(); paint(); };
  }

  // ---------- 2. market structure: sideways / up / down boxes ----------
  let structChart = null;
  // fill per bar: [weakening (7–60 gap narrowing), strengthening (gap widening)]
  const BOX = {
    0: { fill: ["rgba(0,0,0,0.07)", "rgba(0,0,0,0.07)"], bd: "rgba(0,0,0,0.28)", name: "횡보" },
    1: { fill: ["rgba(52,199,89,0.10)", "rgba(52,199,89,0.32)"], bd: "rgba(31,157,85,0.75)", name: "상승 추세" },
    "-1": { fill: ["rgba(255,59,48,0.08)", "rgba(255,59,48,0.28)"], bd: "rgba(224,69,58,0.75)", name: "하락 추세" },
  };
  function structBody(d) {
    const s = d.struct4h;
    const byl = d.trend ? d.trend.sideways.by_length : null;
    const bl = (rows_) => rows_.filter((r) => r.n).map((r) => `<tr><td>${r.range[0]}${r.range[1] ? "~" + (r.range[1] - 1) : "+"}봉</td><td>${r.n}</td><td class="up-txt">${r.up}</td><td class="down-txt">${r.down}</td></tr>`).join("");
    return `
      <div class="card chart-card white">
        <div class="legend">
          <span><i style="background:#111"></i>4시간봉 종가</span>
          <span><i class="box" style="background:${BOX[0].fill[0]};border:1px solid ${BOX[0].bd}"></i>횡보</span>
          <span><i class="box" style="background:${BOX[1].fill[1]};border:1px solid ${BOX[1].bd}"></i><i class="box" style="background:${BOX[1].fill[0]};border:1px solid ${BOX[1].bd}"></i>상승 추세 (진함 = 벌어지는 중 · 연함 = 좁아지는 중)</span>
          <span><i class="box" style="background:${BOX[-1].fill[1]};border:1px solid ${BOX[-1].bd}"></i><i class="box" style="background:${BOX[-1].fill[0]};border:1px solid ${BOX[-1].bd}"></i>하락 추세</span>
        </div>
        <div id="structchart"></div>
      </div>
      ${sidewaysCard(d.trend && d.trend.sideways) ? `<div class="grid2 plans" style="margin-top:16px">${sidewaysCard(d.trend.sideways)}<div class="card"><div class="ev-title">구분 방법</div>${structHow(s)}</div></div>` : ""}
      ${byl ? `<h3 class="sub">횡보가 끝난 뒤 어느 쪽 추세가 나왔나 <span class="note">횡보 길이별 · 갱신할 때마다 다시 셈</span></h3>
      <div class="grid2 plans">
        <div class="card"><div class="ev-title">6종목 전체</div><table class="prox"><tr class="th"><td>횡보 길이</td><td>횟수</td><td>상승</td><td>하락</td></tr>${bl(byl.all)}</table></div>
        <div class="card"><div class="ev-title">${esc(d.name)}</div><table class="prox"><tr class="th"><td>횡보 길이</td><td>횟수</td><td>상승</td><td>하락</td></tr>${bl(byl.symbol)}</table></div>
      </div>` : ""}
      ${sidewaysCard(d.trend && d.trend.sideways) ? "" : `<div class="card" style="margin-top:16px"><div class="ev-title">구분 방법</div>${structHow(s)}</div>`}`;
  }
  function structHow(s) {
    const P = s.params;
    const sg = (x) => (x > 0 ? "+" : "") + x;
    return `<p class="small" style="margin-top:8px"><b>횡보</b> — 최근 ${P.window}봉 동안 이평 7·21·60이 모두 <b>${s.squeeze_pct}%</b> 폭 안에 머묾 · 지금 ${s.band_pct}%<br>
      <b>상승·하락 추세</b> — 횡보가 아니면 <b>슈퍼트렌드(${P.st_len}, ${P.st_mult}배)</b> 방향. 종가가 슈퍼트렌드 선 위면 상승, 아래면 하락 · 지금 7–60 간격 ${sg(s.gap_pct)}%<br>
      <b>색 진하기</b> — 추세 구간에서 7–60 간격이 6봉 전보다 넓고 7선이 추세 방향으로 움직이면 진하게(강해짐). 간격이 좁아지거나 7선이 반대로 꺾이면(최근 3봉) 연하게(약해짐). 2봉 이어져야 바뀜.<br>
      횡보 폭은 종목마다 평소 움직임 크기(ATR)에 맞춰 정합니다(ATR의 ${P.squeeze}배). 슈퍼트렌드는 가격이 평소 변동폭의 ${P.st_mult}배 넘게 반대로 가면 방향이 바뀌어서, 이평만 쓸 때보다 "내리는데 상승 추세" 같은 늦은 표시가 훨씬 적습니다.
      조건이 ${P.hold}봉 연속이어야 구간이 바뀌고, 마감된 봉만 쓰므로 그려진 구간은 바뀌지 않습니다.</p>`;
  }
  function drawStructChart(d) {
    if (structChart) { structChart.remove(); structChart = null; }
    const el = document.getElementById("structchart");
    if (!el || !window.LightweightCharts || !d.struct4h) return;
    const LW = window.LightweightCharts;
    const pts = (d.line4h || []).map(([t, c]) => ({ time: t + KST, value: c }));
    structChart = LW.createChart(el, baseChartOptions(LW, {
      layout: { background: { color: "transparent" }, textColor: "#86868b", fontSize: 11, fontFamily: getComputedStyle(document.documentElement).fontFamily },
      grid: { vertLines: { visible: false }, horzLines: { color: "rgba(0,0,0,0.04)" } },
    }));
    structChart.applyOptions({ layout: { attributionLogo: false } });
    const line = structChart.addLineSeries({ color: "#111111", lineWidth: 2, priceLineVisible: false, lastValueVisible: true });
    line.setData(pts);
    const index = new Map(pts.map((p, i) => [p.time, i]));
    const first = pts.length ? pts[0].time : 0;
    // each box in bar indices, with runs of equal strength inside it
    const boxes = d.struct4h.boxes.map((b) => {
      const i0 = index.get(Math.max(Date.parse(b.start) / 1000 + KST, first)), i1 = index.get(Date.parse(b.end) / 1000 + KST);
      if (i0 === undefined || i1 === undefined) return null;
      const runs = [];
      for (let j = 0; j < (b.lv || "").length; j++) {
        const v = b.lv[j] === "2" ? 1 : 0;
        if (runs.length && runs[runs.length - 1][2] === v) runs[runs.length - 1][1] = i0 + j;
        else runs.push([i0 + j, i0 + j, v]);
      }
      return { ...b, i0, i1, runs };
    }).filter(Boolean);
    const layer = document.createElement("div");
    layer.className = "box-layer";
    el.appendChild(layer);
    const ts = structChart.timeScale();
    const paint = () => {
      if (!structChart) return;
      const plotW = el.clientWidth - structChart.priceScale("right").width();
      const half = (ts.options().barSpacing || 6) / 2;
      const X = (i) => ts.logicalToCoordinate(i);
      layer.innerHTML = boxes.map((b) => {
        const l = Math.max(0, X(b.i0) - half), r = Math.min(plotW, X(b.i1) + half);
        if (r - l < 1) return "";
        const y1 = line.priceToCoordinate(b.hi), y2 = line.priceToCoordinate(b.lo);
        if (y1 === null || y2 === null) return "";
        const c = BOX[b.type];
        const h = Math.max(4, y2 - y1);
        const fills = b.runs.map(([a, z, v]) => {
          const fl = Math.max(l, X(a) - half), fr = Math.min(r, X(z) + half);
          return fr > fl ? `<u style="left:${fl - l}px;width:${fr - fl}px;background:${c.fill[v]}"></u>` : "";
        }).join("");
        const label = r - l > 54 ? `<b>${c.name} ${b.bars}봉</b>` : "";
        return `<i style="left:${l}px;width:${r - l}px;top:${y1}px;height:${h}px;border-color:${c.bd}">${fills}${label}</i>`;
      }).join("");
    };
    viewLast(structChart, pts.length, STRUCT_BARS);
    ts.subscribeVisibleLogicalRangeChange(() => requestAnimationFrame(paint));
    new ResizeObserver(() => requestAnimationFrame(paint)).observe(el);
    requestAnimationFrame(paint);
  }

  // ---------- 3. summary + take-profit (trend setup chosen by backtest) ----------
  function summaryRows(d) {
    const t4 = d.timeframes["4h"], tr = d.trend;
    const ma = `${STATE_KO[t4.label]} (7·21·60)`;
    const div = (d.div_active || []).length ? d.div_active.map((v) => `${TF_KO[v.tf]} ${v.type === "bull" ? "상승" : "하락"} 다이버전스 진행 중`).join(" · ") : "진행 중인 다이버전스 없음";
    return `
      <div class="card"><dl class="kv sumrows">
        <dt>판단 근거 1 · 4시간봉 이평 배열</dt><dd>${esc(ma)}</dd>
        <dt>　참고 · 다이버전스</dt><dd class="small">${esc(div)}</dd>
        <dt>판단 근거 2 · 추세 구간</dt><dd>${esc(d.struct4h.text)}</dd>
        <dt>두 근거</dt><dd><b>${esc(tr.agree)}</b></dd>
        <dt>진입 기준</dt><dd class="small">이평 배열 ${tr.params.min_sideways}봉 이상 횡보 뒤 확정 + 추세 구간이 반대 방향 아님 → 확정 봉 종가에 진입</dd>
      </dl></div>`;
  }

  // ---------- take-profit pieces ----------
  const ARROW = { 1: '<span class="up-txt">▲ 상승</span>', "-1": '<span class="down-txt">▼ 하락</span>', 0: '<span class="note">–</span>' };
  const RES_KO = { win: "익절", loss: "손절", timeout: "기간만료", scratch: "본전" };
  const sgn = (x) => (x > 0 ? "+" : "") + x;
  function statLine(x) {
    return x && x.n ? `${x.n}회 · 승률 <b>${x.win_rate}%</b> · 평균 ${x.avg_r > 0 ? "+" : ""}${x.avg_r.toFixed(2)}R · 누적 ${sgn(x.total_r)}R` : "거래 없음";
  }
  function sidewaysCard(sw) {
    if (!sw || !sw.active || !sw.base) return "";
    const a = sw.base.all, s = sw.base.symbol;
    const days = (b) => (b === null || b === undefined ? "-" : `${b}봉(약 ${Math.max(1, Math.round(b / 6))}일)`);
    const rows = sw.signals.map((g) => `
      <tr class="${g.votes ? "" : "dim"}"><td>${esc(g.name)}</td><td>${ARROW[g.now]}</td>
      <td>${g.acc === null ? "-" : g.acc + "%"}</td><td class="note">${g.n}</td></tr>`).join("");
    return `
      <div class="card">
        <div class="ev-title">지금 횡보 ${sw.bars}봉째 · 과거에는 어느 쪽으로 끝났나</div>
        <p class="big-odds"><span class="up-txt">상승 ${a.up_pct ?? "-"}%</span> · <span class="down-txt">하락 ${a.up_pct === null ? "-" : (100 - a.up_pct).toFixed(1)}%</span></p>
        <p class="small">6종목 4시간봉에서 ${sw.bars}봉 이상 이어진 횡보 ${a.n}번 기준. 이 종목만: 상승 ${s.up} · 하락 ${s.down} (${s.n}번)${s.n < 10 ? " — 표본 적음" : ""}.<br>
        확정까지 남은 기간: 중간값 ${days(a.left_med)}, 절반은 ${days(a.left_p25)} ~ ${days(a.left_p75)} 사이.</p>
        <table class="prox sig"><tr class="th"><td>신호 (${sw.checkpoint}봉째 기준 적중률)</td><td>지금</td><td>적중률</td><td>횟수</td></tr>${rows}</table>
        <p class="small">적중률 ${sw.min_acc}% 이상·30번 이상인 신호만 셉니다(흐린 줄은 제외): <b>상승 ${sw.vote.up} 대 하락 ${sw.vote.down}</b>. 적중률은 과거 횡보가 ${sw.checkpoint}봉째일 때 그 신호가 가리킨 쪽으로 확정된 비율입니다.</p>
      </div>`;
  }
  function ladderCard(tr) {
    const tgt = tr.levels && tr.levels.target_names;
    const onlySwing = (g) => g.cols.every((c) => c === "swing");
    const row = (g) => `<tr class="${tgt && g.names.join(" · ") === tgt ? "hit" : ""} ${onlySwing(g) ? "sw" : ""}"><td>${esc(g.names.join(" · "))}</td>
      <td class="num">${fmt(g.value)}</td><td class="${g.pct > 0 ? "up-txt" : "down-txt"}">${g.pct > 0 ? "+" : ""}${g.pct.toFixed(1)}%</td></tr>`;
    const L = tr.ladder;
    return `
      <div class="card">
        <div class="ev-title">익절 후보 — 이평선 저항·지지 <span class="note">${tr.params.cluster_pct}% 안에 겹치면 한 줄</span></div>
        <p class="row-sub" style="margin-top:10px">위쪽 (상승 때 익절 후보)</p>
        <table class="prox ladder">${L.above.length ? L.above.slice(0, 5).reverse().map(row).join("") : `<tr><td class="note">위쪽에 이평선 없음</td></tr>`}</table>
        <p class="ladder-now">현재가 ${fmt(current.price)}</p>
        <p class="row-sub">아래쪽 (하락 때 익절 후보)</p>
        <table class="prox ladder">${L.below.length ? L.below.slice(0, 5).map(row).join("") : `<tr><td class="note">아래쪽에 이평선 없음</td></tr>`}</table>
        <p class="small">${tr.params.level_text || "4시간봉 120·224·365선, 일봉·주봉 21·60·120·224·365선"}. 진입가에서 ATR ${tr.params.min_dist_atr}개 안의 이평선은 건너뛰고 그다음 선이 익절가(봉마다 그 선을 따라감). 너머에 선이 없으면 3R. 흐린 줄은 일봉 이전 고점·저점(참고만).</p>
      </div>`;
  }
  function positionCard(tr) {
    const lv = tr.levels || {};
    const side = tr.dir === 1 ? "매수" : "매도";
    if (lv.entry !== undefined) return `
      <div class="card plan">
        <h3>${side} 진행 중</h3>
        <dl class="kv">
          <dt>진입</dt><dd>${fmt(lv.entry)}</dd>
          <dt>익절 (${esc(lv.target_names)}, 봉마다 갱신)</dt><dd class="up-txt">${fmt(lv.target)}</dd>
          <dt>손절</dt><dd class="down-txt">${fmt(lv.stop)}</dd>
          ${lv.range_hi ? `<dt>직전 횡보 구간</dt><dd>${fmt(lv.range_lo)} ~ ${fmt(lv.range_hi)}</dd>` : ""}
        </dl></div>`;
    if (lv.range_hi !== undefined) return `
      <div class="card plan">
        <h3>${tr.stage === "sideways" ? "지금 횡보 구간" : "직전 횡보 구간"}</h3>
        <p class="range num">${fmt(lv.range_lo)} ~ ${fmt(lv.range_hi)}</p>
        <p class="row-sub">이평 배열 확정 전 마지막 횡보의 위·아래 끝입니다.</p>
        ${lv.target !== undefined ? `<p class="row-sub">익절 후보: ${esc(lv.target_names)} ${fmt(lv.target)}</p>` : ""}
      </div>`;
    return "";
  }
  function trendBody(d) {
    const tr = d.trend;
    if (!tr) return `<p class="note">데이터 부족</p>`;
    const bt = tr.backtest;
    const years = Object.entries(bt.by_year || {}).map(([y, s]) => `<tr><td>${y}</td><td>${s.n}</td><td><b>${s.win_rate ?? "-"}%</b></td><td>${s.avg_r === null ? "-" : (s.avg_r > 0 ? "+" : "") + s.avg_r.toFixed(2) + "R"}</td></tr>`).join("");
    const rows = (tr.trades || []).slice().reverse().slice(0, 8).map((t) => `
      <tr><td>${kst(t.time, true).slice(2)}</td><td>${t.dir === 1 ? '<span class="up-txt">매수</span>' : '<span class="down-txt">매도</span>'}</td>
      <td class="small">${esc(t.target_names)}</td><td>${RES_KO[t.result]}</td><td class="${t.r > 0 ? "up-txt" : "down-txt"}">${t.r > 0 ? "+" : ""}${t.r.toFixed(2)}R</td></tr>`).join("");
    return `
      <div class="grid2 plans">
        <div class="stack">${summaryRows(d)}${positionCard(tr)}
        <div class="card">
          <div class="ev-title">이 기준의 지난 백테스트 <span class="note">${bt.years}년</span></div>
          <p class="row-main" style="margin:10px 0 2px">6종목: ${statLine(bt.all)}</p>
          <p class="row-main" style="margin:0 0 10px">${esc(d.name)}: ${statLine(bt.symbol)}${bt.symbol.n && bt.symbol.n < 15 ? ' <span class="note">(표본 적음)</span>' : ""}</p>
          <table class="prox"><tr class="th"><td>연도 (6종목)</td><td>횟수</td><td>승률</td><td>평균</td></tr>${years}</table>
          <p class="small">R = 손절 폭 1개만큼의 손익. 수수료 포함, 한 봉에서 손절·익절이 함께 닿으면 손절로 셈. 갱신할 때마다 다시 계산.</p>
        </div></div>
        ${ladderCard(tr)}
      </div>
      <div class="card" style="margin-top:16px">
        <div class="ev-title">${esc(d.name)} 최근 거래 <span class="note">차트의 ▲▼ 표시</span></div>
        ${rows ? `<table class="prox trades"><tr class="th"><td>진입</td><td>방향</td><td>익절 기준</td><td>결과</td><td>R</td></tr>${rows}</table>` : `<p class="note">거래 없음</p>`}
      </div>`;
  }

  // ---------- 2. timeframe comparison ----------
  function strip(hist) {
    const n = hist.length;
    const rects = hist.map((h, i) =>
      `<rect x="${i}" y="0" width="1.02" height="1" fill="${STATE_COLOR[h.label]}"><title>${kst(h.t)} ${STATE_KO[h.label]} (${signed(h.score)})</title></rect>`).join("");
    return `<svg class="strip" viewBox="0 0 ${n} 1" preserveAspectRatio="none" role="img" aria-label="최근 ${n}봉 상태">${rects}</svg>`;
  }

  function compareBody(d) {
    const cards = ["1h", "4h", "1d", "1w"].map((tf) => {
      const t = d.timeframes[tf];
      if (!t) return `<div class="card"><div class="tf-name">${TF_KO[tf]}</div><p class="note">데이터 없음</p></div>`;
      const c = t.conditions;
      const age = t.state ? `확정 ${t.conf_age}봉째` : `미확정 ${t.sideways_len}봉째`;
      const longTxt = t.long_align === 1 ? " · 6개 이평 정배열" : t.long_align === -1 ? " · 6개 이평 역배열" : "";
      return `
        <div class="card">
          <div class="tf-head">
            <span class="tf-name">${TF_KO[tf]}</span>
            <span>${statePill(t.label)} <span class="tf-score num">점수 ${signed(t.score)}</span></span>
          </div>
          ${strip(t.history)}
          <div class="strip-axis"><span>${kst(t.history[0].t)}</span><span>최근 ${t.history.length}봉</span><span>${kst(t.history[t.history.length - 1].t)}</span></div>
          <p class="small">${age} · 배열 유지 ${c.run_len}봉 · 7–60 간격 ${c.gap_atr ?? "-"} ATR · 60선 기울기 ${c.slope_atr ?? "-"} · 30봉 안 전환 ${c.flips}회${longTxt}${t.setup ? " · ★ 선호 셋업" : ""}</p>
        </div>`;
    }).join("");
    const key = Object.keys(STATE_KO).map((k) => `<span style="--c:${STATE_COLOR[k]}">${STATE_KO[k]}</span>`).join("");
    return `<div class="grid2">${cards}</div><div class="state-key">${key}</div>
      <p class="small" style="margin-top:8px">점수는 −100(강한 하락)~+100(강한 상승). 띠의 칸 하나가 봉 하나이며, 칸에 손을 대면 시각과 점수가 보입니다.</p>`;
  }

  // ---------- 3. direction ----------
  function graded(items, rowFn, emptyText) {
    if (!items.length) return `<p class="note">${esc(emptyText)}</p>`;
    const main = items.filter((x) => x.grade !== "적절");
    const rest = items.filter((x) => x.grade === "적절");
    let html = main.length ? `<ul class="list-rows">${main.map(rowFn).join("")}</ul>` : `<p class="note">유력·충분 등급 없음</p>`;
    if (rest.length) {
      html += `<details class="more"><summary>적절 ${rest.length}개 더 보기</summary><ul class="list-rows">${rest.map(rowFn).join("")}</ul></details>`;
    }
    return html;
  }
  const gradeOrder = (g) => ({ "유력": 0, "충분": 1, "적절": 2 }[g] ?? 3);

  function directionBody(d) {
    const dr = d.direction;
    const li = (arr) => arr.map((x) => `<li>${esc(x)}</li>`).join("") || `<li class="note">없음</li>`;
    const st = d.stats, fw = st.forward;
    return `
      <div class="grid2 evidence">
        <div class="card">
          <div class="ev-title"><span class="count up-txt">${dr.up.length}</span> 상승 근거</div>
          <ul class="ev-list">${li(dr.up)}</ul>
        </div>
        <div class="card">
          <div class="ev-title"><span class="count down-txt">${dr.down.length}</span> 하락 근거</div>
          <ul class="ev-list">${li(dr.down)}</ul>
        </div>
      </div>
      ${dr.na.length ? `<p class="small" style="margin-top:8px">${dr.na.map(esc).join(" · ")}</p>` : ""}
      <div class="card" style="margin-top:16px">
          <p class="note" style="margin:0">지금과 같은 '${STATE_KO[fw.label]}' 상태에서 ${fw.forward_bars ?? 24}봉(4일) 뒤</p>
          ${fw.up_ratio === null ? `<p class="note">표본 없음</p>` : `
          <p class="stat-big num">오른 비율 ${fw.up_ratio}% <span class="note">중간값 ${fw.median_pct > 0 ? "+" : ""}${fw.median_pct}%</span></p>
          <p class="small">구간 ${fw.episodes}개 · ${fw.bars}봉${fw.few ? " · <b>표본 적음</b>" : ""}. 이웃한 봉은 겹치므로 구간 수가 실제 표본 크기에 가깝습니다.</p>`}
        </div>`;
  }

  function divBody(d) {
    const live = (v) => (v.status === "active" ? 0 : 1);
    const divs = ["1h", "4h", "1d", "1w"].flatMap((tf) => (d.timeframes[tf]?.divergences || []))
      .sort((a, b) => live(a) - live(b) || gradeOrder(a.grade) - gradeOrder(b.grade) || Date.parse(b.confirmed) - Date.parse(a.confirmed));
    const divRow = (v) => `
      <li class="${v.status === "active" ? "" : "ended"}">
        <div class="row-main">${divStatus(v)}${gradePill(v.grade)}${TF_KO[v.tf]} ${v.type === "bull" ? '<span class="up-txt">상승</span>' : '<span class="down-txt">하락</span>'} 다이버전스
          <span class="note num">${kst(v.start)} → ${kst(v.end)} · 가격 ${fmt(v.price1)} → ${fmt(v.price2)} · RSI ${v.rsi1} → ${v.rsi2}</span></div>
        <div class="row-sub">${esc(v.grade_reason)} · 확정 ${kst(v.confirmed)}</div>
      </li>`;
    return `
      <h3 class="sub">다이버전스 <span class="note">참고용</span></h3>
      <p class="small" style="margin:0 0 10px">RSI ${summary.div.bull_max} 이하·${summary.div.bear_min} 이상에서 생긴 것만 셉니다. RSI가 ${summary.div.done_rsi}에 닿거나(역할 끝) 정한 기간이 지나면(기간 만료) 근거에서 빠집니다.</p>
      <div class="card">${(() => {
        const on = divs.filter((v) => v.status === "active"), off = divs.filter((v) => v.status !== "active");
        let h = on.length ? `<ul class="list-rows">${on.map(divRow).join("")}</ul>` : `<p class="note">진행 중인 다이버전스 없음</p>`;
        if (off.length) h += `<details class="more"><summary>끝난 다이버전스 ${off.length}개 보기</summary><ul class="list-rows">${off.map(divRow).join("")}</ul></details>`;
        return h;
      })()}</div>
      ${divRecord(d)}`;
  }

  function divStatus(v) {
    if (v.status === "active") return `<span class="dstat on">진행 중 ${v.age}/${v.max_age}봉</span>`;
    return `<span class="dstat">${v.status === "done" ? "역할 끝" : "기간 만료"}</span>`;
  }
  function divRecord(d) {
    const R = d.div_record;
    if (!R) return "";
    const pct = (x) => (x === null || x === undefined ? "-" : x + "%");
    const ret = (x) => (x === null || x === undefined ? "-" : `<span class="${x > 0 ? "up-txt" : x < 0 ? "down-txt" : ""}">${x > 0 ? "+" : ""}${x.toFixed(2)}%</span>`);
    const row = (tf, k) => {
      const x = R[tf][k];
      if (!x.n) return `<tr><td>${TF_KO[tf]}</td><td colspan="5" class="note">기록 없음</td></tr>`;
      return `<tr><td>${TF_KO[tf].replace("시간봉", "H")}</td><td>${x.n}</td><td><b>${pct(x.done_pct)}</b></td><td>${pct(x.opp_pct)}</td>
        <td>${ret(x.ret_avg)}</td><td>${pct(x.win_pct)}</td></tr>`;
    };
    const D = summary.div;
    const head = `<tr class="th"><td></td><td>횟수</td><td>RSI ${D.done_rsi} 도달</td><td>RSI ${D.bear_min}·${D.bull_max} 도달</td><td>평균 수익률</td><td>수익 비율</td></tr>`;
    const tfs = ["1h", "4h", "1d", "1w"];
    return `
      <h3 class="sub">다이버전스 과거 기록 <span class="note">갱신할 때마다 다시 계산</span></h3>
      <p class="small" style="margin:0 0 10px">
        <b>RSI ${D.done_rsi} 도달</b> = 다이버전스가 제 역할을 한 비율(정한 기간 안: 1H ${D.max_age["1h"]} · 4H ${D.max_age["4h"]} · 일봉 ${D.max_age["1d"]} · 주봉 ${D.max_age["1w"]}봉).
        <b>RSI ${D.bear_min}·${D.bull_max} 도달</b> = 반대편 끝까지 간 비율(상승 다이버전스는 ${D.bear_min}, 하락은 ${D.bull_max} · 그 기간의 2배 안).<br>
        <b>평균 수익률</b> = 확정 봉 종가에 상승 다이버전스는 롱, 하락 다이버전스는 숏으로 들어가 RSI ${D.done_rsi} 도달(못 가면 기간 만료) 때 종가로 나왔을 때 한 번 평균(수수료 제외). <b>수익 비율</b> = 그중 수익으로 끝난 비율.</p>
      <div class="grid2 plans">
        <div class="card"><div class="ev-title">6종목 전체</div><table class="prox rec">${head}${tfs.map((tf) => row(tf, "all")).join("")}</table></div>
        <div class="card"><div class="ev-title">${esc(d.name)}</div><table class="prox rec">${head}${tfs.map((tf) => row(tf, "symbol")).join("")}</table></div>
      </div>`;
  }

  // ---------- 4. where ----------
  function planCard(p, side, note) {
    const name = side === "buy" ? "매수 검토" : "매도 검토";
    if (!p) return `<div class="card plan"><h3>${name}</h3><p class="note">${esc(note)}</p></div>`;
    const z = p.zone;
    return `
      <div class="card plan">
        <h3>${gradePill(z.grade)}${name} 구간</h3>
        <p class="range num">${fmt(z.lo)} ~ ${fmt(z.hi)}</p>
        <dl class="kv">
          <dt>진입 (구간 가운데)</dt><dd>${fmt(p.entry)}</dd>
          <dt>손절</dt><dd>${fmt(p.stop)}</dd>
          <dt>1차 목표</dt><dd>${p.target === null ? "없음" : fmt(p.target)}</dd>
          <dt>손익비</dt><dd class="rr-${p.rr_label}">${p.rr === null ? "계산 불가" : `${p.rr} · ${p.rr_label}`}</dd>
        </dl>
        <p class="row-sub" style="margin-top:12px">${esc(z.grade_reason)}${p.note ? ` · ${esc(p.note)}` : ""}</p>
        <p class="row-sub">근거: ${z.items.map((i) => `${esc(i.label)} ${fmt(i.price)}`).join(" · ")}</p>
      </div>`;
  }

  function whereBody(d) {
    const z = d.zones;
    const zoneRow = (s) => `
      <li>
        <div class="row-main">${gradePill(s.grade)}<span class="num">${fmt(s.lo)} ~ ${fmt(s.hi)}</span>
          <span class="note num">· 점수 ${s.score} · 현재가 대비 ${s.dist_pct > 0 ? "+" : ""}${s.dist_pct}%</span></div>
        <div class="row-sub">${s.items.map((i) => `${esc(i.label)} ${fmt(i.price)} (+${i.points})`).join(" · ")}</div>
      </li>`;
    const prox = d.proximity.map((p) => `
      <tr><td>${TF_KO[p.tf]} ${p.ma}선</td><td>${fmt(p.value)}</td>
      <td class="${p.near ? "near" : ""}">${p.dist_pct === null ? "데이터 부족" : `${p.dist_pct > 0 ? "+" : ""}${p.dist_pct}%`}${p.near ? ` · 근접(±${p.band_pct}%)` : ""}</td></tr>`).join("");
    return `
      <div class="grid2 plans">
        ${planCard(z.buy, "buy", z.notes.buy)}
        ${planCard(z.sell, "sell", z.notes.sell)}
      </div>
      ${planChartBox(d)}
      <div class="grid2 plans" style="margin-top:16px">
        <div class="card"><div class="ev-title">지지 구간 <span class="note">현재가 아래 20% 안, 가까운 순</span></div>
          ${graded(z.supports, zoneRow, z.notes.buy || "없음")}</div>
        <div class="card"><div class="ev-title">저항 구간 <span class="note">현재가 위 20% 안, 가까운 순</span></div>
          ${graded(z.resistances, zoneRow, z.notes.sell || "없음")}</div>
      </div>
      <div class="card" style="margin-top:16px">
        <div class="ev-title">일봉·주봉 이평 근처 (지지·저항 참고)</div>
        <table class="prox">${prox}</table>
      </div>`;
  }

  // ---------- 4b. plan chart: plain price line + entry / stop / target + highlighted zones ----------
  function planChartBox(d) {
    const z = d.zones;
    if (!z.buy && !z.sell) return "";
    const btn = (m, label) => z[m] ? `<button type="button" data-plan="${m}" aria-pressed="${planMode === m}">${label}</button>` : "";
    return `
      <div class="card plan-chart" style="margin-top:16px">
        <div class="plan-top">
          <div class="ev-title">검토 구간을 차트로 보기</div>
          <div class="band-ctl" role="group" aria-label="매수·매도 선택">${btn("buy", "매수 검토")}${btn("sell", "매도 검토")}</div>
        </div>
        <div id="planchart"></div>
        <div class="legend plan-legend">
          <span><i style="background:#1f9d55"></i>진입 (구간 가운데)</span>
          <span><i style="background:#e0453a"></i>손절</span>
          <span><i style="background:#0a64d6"></i>1차 목표</span>
          <span><i class="box" style="background:${HL.sup}"></i>지지 구간</span>
          <span><i class="box" style="background:${HL.res}"></i>저항 구간</span>
        </div>
        <p class="small" style="margin:2px 12px 4px">검은 선은 4시간봉 종가(처음엔 최근 ${PLAN_BARS}봉, 축소하면 약 ${Math.round((d.line4h || []).length * 4 / 24)}일 전까지). 형광펜은 지금 검토 중인 구간, 목표로 쓴 구간, 유력 등급 구간만 칠했습니다. 구간은 근거가 몰린 가격대라 한 줄이 아니라 폭이 있습니다.</p>
      </div>`;
  }

  function drawPlanChart(d) {
    if (planChart) { planChart.remove(); planChart = null; }
    const el = document.getElementById("planchart");
    const plan = planMode && d.zones[planMode];
    if (!el || !plan || !window.LightweightCharts) return;
    const LW = window.LightweightCharts;
    const bars = (d.line4h || []).map(([t, c]) => ({ t, c }));
    planChart = LW.createChart(el, baseChartOptions(LW, {
      // transparent canvas over a white card, so the highlighter layer can sit *behind* the price line
      layout: { background: { color: "transparent" }, textColor: "#86868b", fontSize: 11, fontFamily: getComputedStyle(document.documentElement).fontFamily },
      grid: { vertLines: { visible: false }, horzLines: { color: "rgba(0,0,0,0.04)" } },
    }));
    planChart.applyOptions({ layout: { attributionLogo: false } }); // attribution stays on the main chart
    const zone = plan.zone;
    const levels = [zone.lo, zone.hi, plan.entry, plan.stop, plan.target].filter((v) => v !== null && v !== undefined);
    const line = planChart.addLineSeries({
      color: "#111111", lineWidth: 2, priceLineVisible: false, lastValueVisible: true, crosshairMarkerVisible: true,
      autoscaleInfoProvider: (orig) => {
        const r = orig();
        if (!r) return r;
        const pad = (Math.max(...levels, r.priceRange.maxValue) - Math.min(...levels, r.priceRange.minValue)) * 0.04;
        r.priceRange.minValue = Math.min(r.priceRange.minValue, ...levels) - pad;
        r.priceRange.maxValue = Math.max(r.priceRange.maxValue, ...levels) + pad;
        return r;
      },
    });
    line.setData(bars.map((b) => ({ time: b.t + KST, value: b.c })));
    const side = planMode === "buy" ? "매수" : "매도";
    line.createPriceLine({ price: plan.entry, color: "#1f9d55", lineWidth: 2, lineStyle: 0, title: `${side} 진입` });
    line.createPriceLine({ price: plan.stop, color: "#e0453a", lineWidth: 2, lineStyle: 2, title: "손절" });
    if (plan.target !== null) line.createPriceLine({ price: plan.target, color: "#0a64d6", lineWidth: 2, lineStyle: 0, title: "1차 목표" });

    // highlighter zones: 유력·충분 supports/resistances + the zone under review
    // keep it simple: the zone under review, the zone used as target, and 유력 zones only
    const isMine = (x) => x.lo === zone.lo && x.hi === zone.hi;
    const isTarget = (x, kind) => plan.target !== null && (planMode === "buy" ? kind === "res" && x.lo === plan.target : kind === "sup" && x.hi === plan.target);
    const pick = (arr, kind) => arr.filter((x) => isMine(x) || isTarget(x, kind) || x.grade === "유력")
      .map((x) => ({ ...x, kind, role: isMine(x) ? "검토 구간" : isTarget(x, kind) ? "목표 구간" : "" }));
    const zs = [...pick(d.zones.supports, "sup"), ...pick(d.zones.resistances, "res")];
    const layer = document.createElement("div");
    layer.className = "hl-layer";
    el.appendChild(layer);
    const paint = () => {
      if (!planChart) return;
      const plotW = el.clientWidth - planChart.priceScale("right").width();
      const H = el.clientHeight - 26;
      layer.innerHTML = zs.map((x) => {
        let y1 = line.priceToCoordinate(x.hi), y2 = line.priceToCoordinate(x.lo);
        if (y1 === null || y2 === null) return "";
        if (y2 - y1 < 8) { const m = (y1 + y2) / 2; y1 = m - 4; y2 = m + 4; } // single-price zone: still visible
        if (y2 < 0 || y1 > H) return "";
        const top = Math.max(0, y1), h = Math.min(H, y2) - top;
        const mine = x.role === "검토 구간";
        const label = `${x.kind === "sup" ? "지지" : "저항"} 구간 · ${x.grade}${x.role ? ` · ${x.role}` : ""}`;
        return `<i class="${mine ? "mine" : ""}" style="top:${top}px;height:${h}px;width:${plotW}px;background:${HL[x.kind]}"><b>${esc(label)}</b></i>`;
      }).join("");
    };
    viewLast(planChart, bars.length, PLAN_BARS);
    planChart.timeScale().subscribeVisibleLogicalRangeChange(() => requestAnimationFrame(paint));
    new ResizeObserver(() => requestAnimationFrame(paint)).observe(el);
    requestAnimationFrame(paint);
  }

  // ---------- 6. long-term view (BTC only) ----------
  function longtermBody(d) {
    const oc = d.onchain || {};
    const tile = (label, v, date, note) => `
      <div class="card lt-tile"><p class="note" style="margin:0">${label}</p>
        <p class="stat-big num">${v}</p><p class="small">${note} · ${esc(date || "-")} 기준</p></div>`;
    const pct = (ref) => (ref ? `${(((d.price - ref) / ref) * 100).toFixed(1)}%` : "");
    const lth = oc.lth_realized_price?.value, sth = oc.sth_realized_price?.value, z = oc.mvrv_z?.value;
    const [ZT, ZB] = summary.lt_zone || [5, 20];
    const away = (x) => `${((x / d.price - 1) * 100).toFixed(1)}%`;
    return `
      <div class="lt-tiles four">
        ${(() => {
          if (!lth) return tile("모아가기 구간", "-", null, "");
          const top = lth * (1 - ZT / 100), bot = lth * (1 - ZB / 100);
          const where = d.price > top ? `시작선까지 ${away(top)} 남음` : d.price >= bot ? `<b>지금 구간 안</b> · 바닥까지 ${away(bot)}` : "지금 구간 아래";
          return `<div class="card lt-tile"><p class="note" style="margin:0">모아가기 시작선 −${ZT}% ~ 바닥 −${ZB}%</p>
            <p class="stat-big num zone">${fmt(top)}<br>~ ${fmt(bot)}</p><p class="small">${where} · ${esc(oc.lth_realized_price?.date || "-")} 기준</p></div>`;
        })()}
        ${tile("장기보유자 평단", fmt(lth), oc.lth_realized_price?.date, lth ? (d.price >= lth ? `현재가가 ${pct(lth)} 위` : `현재가가 ${pct(lth).replace("-", "")} 아래`) : "-")}
        ${tile("단기보유자 평단", fmt(sth), oc.sth_realized_price?.date, sth ? (d.price >= sth ? `현재가가 ${pct(sth)} 위` : `현재가가 ${pct(sth).replace("-", "")} 아래`) : "-")}
        ${tile("MVRV Z-score (참고)", z === undefined || z === null ? "-" : (z > 0 ? "+" : "") + z.toFixed(2), oc.mvrv_z?.date, "0 미만 저평가 · 3 초과 과열")}
      </div>
      <div class="card chart-card" style="margin-top:16px">
        <div class="plan-top">
          <div class="legend" style="padding:0">
            <span><i style="background:#111"></i>BTC 가격 (일봉, 로그)</span>
            <span><i style="background:${LT_COLOR.lth}"></i>장기보유자 평단</span>
            <span><i style="background:${LT_COLOR.sth}"></i>단기보유자 평단</span>
            <span><i style="background:${LT_COLOR.accum}"></i>모아가기 시작선(장기 평단 −${(summary.lt_zone || [5, 20])[0]}%) · 구간 바닥(−${(summary.lt_zone || [5, 20])[1]}%)</span>
          </div>
          <div class="band-ctl" style="padding:0" role="group" aria-label="기간">
            ${[["holders", "평단 데이터 기간"], ["all", "전체 (2010~)"]].map(([k, l]) => `<button type="button" data-lt="${k}" aria-pressed="${ltRange === k}">${l}</button>`).join("")}
          </div>
        </div>
        <div id="ltchart"></div>
        <div class="rsi-label"><span>MVRV Z-score</span><span class="small">연두 = 0 아래(저평가) · 분홍 = 3 위(과열)</span></div>
        <div id="ltzchart"></div>
      </div>
      <div class="lt-help">
        <p class="small"><b>모아가기 시작선</b>: 장기보유자 평단보다 ${ZT}% 낮은 가격. 여기서부터 ${ZB}% 낮은 곳(구간 바닥)까지가 모아가기 좋은 구간입니다(온체인 분석에서 많이 보는 범위). 이 안에서는 장기 관점에서 조금씩 모아가기 좋은 구간으로 봅니다. "−10% 남음"은 지금 가격에서 그만큼 더 내려가야 닿는다는 뜻입니다. 단기 매매 판단(위 섹션들)과는 따로 보는 기준입니다.</p>
        <p class="small"><b>장기보유자 평단(Long-Term Holder Realized Price)</b>: 오래(보통 155일 이상) 들고 있는 사람들이 산 평균 가격. 가격이 이 선 아래면 장기보유자도 평균적으로 손실이라, 과거에는 큰 하락장의 바닥권에서 자주 나타났습니다.</p>
        <p class="small"><b>단기보유자 평단</b>: 최근(155일 미만)에 산 사람들의 평균 가격. 상승장에서는 지지, 하락장에서는 저항처럼 움직이는 경우가 많습니다.</p>
        <p class="small"><b>MVRV Z-score (참고용, 단기 방향 근거에는 넣지 않음)</b>: 시가총액이 '모두가 산 가격의 합(실현 시가총액)'보다 얼마나 위·아래에 있는지를 표준편차로 나눈 값. 0 아래는 평균 매입가보다 싸게 거래되는 상태입니다.</p>
        <p class="small">출처: MVRV Z는 Coin Metrics 무료 데이터(시가총액·MVRV, 2010년~)로 계산합니다. BGeometrics가 발표한 값과 비교해 확인했습니다(11/28 기준 0.206 대 0.207). 장기·단기보유자 평단은 BGeometrics 무료 데이터로, 2022년 12월부터 있고 약 1주 늦습니다. lookintobitcoin은 데이터 출처를 공개하지 않고 API는 유료(Pro 플랜)라 쓰지 않았습니다. 보유 기간 기준 등 계산 방식이 조금씩 달라, 사이트마다 값이 약간 다를 수 있습니다.</p>
      </div>`;
  }

  function drawLongterm(d) {
    ltCharts.forEach((c) => c.remove());
    ltCharts = [];
    const el = document.getElementById("ltchart"), zel = document.getElementById("ltzchart");
    const lt = d.longterm;
    if (!el || !zel || !lt || !lt.mvrv.length || !window.LightweightCharts) return;
    const LW = window.LightweightCharts;
    const pc = LW.createChart(el, baseChartOptions(LW, {
      rightPriceScale: { borderVisible: false, minimumWidth: 72, mode: LW.PriceScaleMode.Logarithmic },
      timeScale: { visible: false },
    }));
    const zc = LW.createChart(zel, baseChartOptions(LW, {
      localization: { priceFormatter: (v) => v.toFixed(1), locale: "ko-KR" },
      grid: { vertLines: { visible: false }, horzLines: { visible: false } },
      timeScale: { borderVisible: false, timeVisible: false },
    }));
    zc.applyOptions({ layout: { attributionLogo: false } });
    ltCharts.push(pc, zc);

    pc.addLineSeries({ color: "#111111", lineWidth: 1.5, priceLineVisible: false, lastValueVisible: true })
      .setData(lt.mvrv.map(([t, p]) => ({ time: t, value: p })));
    const hold = (i) => lt.holders.filter((r) => r[i] !== null).map((r) => ({ time: r[0], value: r[i] }));
    pc.addLineSeries({ color: LT_COLOR.lth, lineWidth: 2.25, priceLineVisible: false, lastValueVisible: true, title: "장기 평단" }).setData(hold(1));
    pc.addLineSeries({ color: LT_COLOR.sth, lineWidth: 2, priceLineVisible: false, lastValueVisible: true, title: "단기 평단" }).setData(hold(2));
    const [ZT, ZB] = summary.lt_zone || [5, 20];
    [[ZT, "모아가기 시작선"], [ZB, "구간 바닥"]].forEach(([pct, name]) => pc.addLineSeries({ color: LT_COLOR.accum, lineWidth: 2, lineStyle: 2, priceLineVisible: false, lastValueVisible: true, title: name })
      .setData(lt.holders.filter((r) => r[1] !== null).map((r) => ({ time: r[0], value: r[1] * (1 - pct / 100) }))));

    // MVRV Z keeps one point per day (blank where not yet computable) so both panes share bar indices
    const zs = zc.addLineSeries({ color: "#2b3036", lineWidth: 1.5, priceLineVisible: false, lastValueVisible: true });
    zs.setData(lt.mvrv.map(([t, , z]) => (z === null ? { time: t } : { time: t, value: z })));
    zs.createPriceLine({ price: 0, color: "rgba(0,0,0,0.35)", lineWidth: 1, lineStyle: 2, axisLabelVisible: true, title: "저평가 기준" });
    zs.createPriceLine({ price: 3, color: "rgba(0,0,0,0.35)", lineWidth: 1, lineStyle: 2, axisLabelVisible: true, title: "과열 기준" });

    // highlighter bands on the Z pane: below 0 and above 3
    const layer = document.createElement("div");
    layer.className = "hl-layer";
    zel.appendChild(layer);
    const paintZ = () => {
      if (!ltCharts.length) return;
      const w = zel.clientWidth - zc.priceScale("right").width(), H = zel.clientHeight - 26;
      const y0 = zs.priceToCoordinate(0), y3 = zs.priceToCoordinate(3);
      if (y0 === null || y3 === null) return;
      const band = (top, bottom, color) => {
        const a = Math.max(0, top), b = Math.min(H, bottom);
        return b > a ? `<i style="top:${a}px;height:${b - a}px;width:${w}px;background:${color}"></i>` : "";
      };
      layer.innerHTML = band(y0, H, HL.sup) + band(0, y3, HL.res);
    };

    let syncing = false;
    const link = (a, b) => a.timeScale().subscribeVisibleLogicalRangeChange((r) => {
      if (!r || syncing) return;
      syncing = true; b.timeScale().setVisibleLogicalRange(r); syncing = false;
      requestAnimationFrame(paintZ);
    });
    link(pc, zc); link(zc, pc);
    new ResizeObserver(() => requestAnimationFrame(paintZ)).observe(zel);
    applyLtRange(d);
    requestAnimationFrame(paintZ);
  }

  function applyLtRange(d) {
    const pc = ltCharts[0];
    if (!pc) return;
    const lt = d.longterm;
    const len = lt.mvrv.length;
    const i0 = ltRange === "holders" && lt.holders.length ? Math.max(0, lt.mvrv.findIndex((r) => r[0] >= lt.holders[0][0])) : 0;
    viewLast(pc, len, len - i0);
  }

  // ---------- easy guide with worked examples (illustrative numbers, not market data) ----------
  function easyBody() {
    return `
      <p class="step">기준 쉽게 보기</p>
      <h2>이 화면은 이렇게 판단합니다</h2>
      <div class="easy-grid">
        <div class="card"><h3>근거 1 · 이평 배열</h3><p>이평선 7·21·60이 <b>7이 맨 위, 60이 맨 아래</b>로 쌓이면 상승 쪽, 반대면 하락 쪽입니다. 이 모양이 <b>6봉 넘게 유지</b>되고, 7과 60 사이가 충분히 벌어지고, 60선도 같은 쪽으로 기울면 <b>확정</b>. 모양만 맞으면 <b>시도</b>(아직 휩쏘 가능), 모양이 없으면 <b>횡보</b>입니다.</p></div>
        <div class="card"><h3>근거 2 · 추세 구간</h3><p>이평 7·21·60이 <b>바짝 붙어 있으면 횡보</b>(추세 없음), 아니면 <b>슈퍼트렌드</b>가 가리키는 쪽이 상승·하락 추세입니다. 슈퍼트렌드는 가격 아래(위)를 따라오는 선으로, 종가가 그 선을 반대로 뚫으면 방향이 바뀝니다. 3봉 이어져야 구간이 바뀝니다.</p></div>
        <div class="card"><h3>다이버전스</h3><p>가격은 더 내려갔는데 RSI는 덜 내려갔다면, 파는 힘이 약해졌다는 뜻입니다(<b>상승 다이버전스</b>). 반대는 <b>하락 다이버전스</b>. RSI가 <b>25 아래(과매도)·75 위(과매수)</b>에서 생긴 것만 셉니다. 그 뒤 RSI가 <b>50으로 돌아오면 역할을 다 한 것</b>으로 보고, 50에 못 가고 일정 기간이 지나도 끝난 것으로 봅니다. RSI 차이가 크거나 일봉 이상이면 더 믿을 만합니다.</p></div>
        <div class="card"><h3>총정리·익절</h3><p>이평이 <b>30봉 이상 횡보한 뒤 확정</b>되고 추세 구간이 반대 방향만 아니면 진입 후보입니다. 익절은 <b>위(아래) 첫 이평선 저항(지지)</b>, 손절은 변동폭 2개.</p></div>
        <div class="card"><h3>시간대 비교</h3><p>1시간·4시간·일봉·주봉의 이평 배열을 함께 봅니다. <b>4시간봉과 일봉이 같은 방향으로 확정</b>이면 유력, 한쪽만 확정이고 다른 쪽이 같은 방향 시도면 충분, 4시간봉만 확정이면 적절입니다.</p></div>
        <div class="card"><h3>살 곳·손절</h3><p>현재가 아래에서 이평선·이전 고저점·다이버전스 저점처럼 <b>근거가 여러 개 겹친 곳</b>일수록 점수가 높고, 가장 높은 곳이 매수 검토 구간입니다. 그 구간 바로 아래(변동폭 1개만큼)가 깨지면 <b>판단이 틀린 것</b>으로 봅니다.</p></div>
      </div>
      <p class="small" style="margin:18px 0 10px">아래 예시는 이해를 돕기 위한 <b>설명용 가상 숫자</b>입니다(실제 시세 아님).</p>
      <div class="easy-grid two">
        <div class="card example"><span class="ex-n">예시 1 · 이평 배열</span>
          <p>7선 105 &gt; 21선 103 &gt; 60선 100 · 이 순서가 <b>8봉째</b> · 7–60 간격 5 = 변동폭(ATR) 2의 <b>2.5배</b> · 60선이 5봉 전 99 → 지금 100으로 <b>상승</b> · 최근 30봉 안 배열 전환 <b>1회</b></p>
          <p class="ex-r">→ 네 조건 모두 충족: <b>상승 확정</b><br><span class="small">같은 모양이 4봉째였다면 → 상승 시도</span></p></div>
        <div class="card example"><span class="ex-n">예시 2 · 추세 구간</span>
          <p>변동폭(ATR) 2. 7선 104 · 21선 102 · 60선 100 → 정배열, 7–60 간격 4 = <b>ATR 2배</b>(기준 1.25배 이상)가 <b>3봉째</b></p>
          <p class="ex-r">→ <b>상승 추세</b> 시작<br><span class="small">세 선이 101 · 100.5 · 100처럼 폭 1(ATR 0.5배)로 붙으면 → 횡보</span></p></div>
        <div class="card example"><span class="ex-n">예시 3 · 다이버전스</span>
          <p>일봉 가격 저점 100 → <b>95</b>(더 낮음), 같은 두 저점의 RSI 22 → <b>30</b>(더 높음). 확정 뒤 5봉째 RSI 41</p>
          <p class="ex-r">→ 과매도(22) 출발이라 셈 · RSI 차이 8p O · 일봉 O → <span class="grade g1">유력</span> · <b>진행 중</b><br><span class="small">RSI가 50에 닿으면 역할 끝, 21봉 안에 못 닿으면 기간 만료 → 둘 다 근거에서 빠짐</span></p></div>
        <div class="card example"><span class="ex-n">예시 4 · 살 곳·손절·손익비</span>
          <p>현재가 100. 아래 96~97에 일봉 60선(2점) · 4H 이전 저점(1.5점) · 4H 60선(1점)이 겹침 = <b>4.5점</b>. 4H 변동폭(ATR) 1.5. 위쪽 첫 저항 구간이 106부터</p>
          <p class="ex-r">→ <span class="grade g2">충분</span> 구간 · 진입 96.5 · 손절 96 − 1.5 = <b>94.5</b> · 목표 <b>106</b><br>손익비 (106 − 96.5) ÷ (96.5 − 94.5) = <b>4.75 → 좋음</b></p></div>
      </div>`;
  }

  // ---------- 5. stop ----------
  function stopBody(d) {
    return `<p class="small">손절은 "이 가격이 깨지면 판단이 틀렸다"는 기준입니다. 매수·매도 지시가 아니며, 진입 여부는 직접 판단합니다.</p>`;
  }

  // ---------- rules box ----------
  function rulesBody() {
    return `<p class="step">기준과 규칙</p>` + (summary.rules || [])
      .map((g) => `<h3>${esc(g.h)}</h3><ul>${g.items.map((i) => `<li>${esc(i)}</li>`).join("")}</ul>`).join("");
  }

  function renderFooter(d) {
    const rows = ["1h", "4h", "1d", "1w"].map((tf) => {
      const s = d.sources[tf] || {};
      return `<p>${TF_KO[tf]}: ${esc(s.source || "-")} · 마지막 마감 ${s.last_close_time ? kst(s.last_close_time) : "-"}${s.stale ? " · <b>갱신 실패, 직전 데이터</b>" : ""}</p>`;
    }).join("");
    const oc = d.onchain ? `<p>온체인: ${esc(d.onchain.source)} · ${esc(d.onchain.mvrv_z?.date)} 기준</p>` : "";
    document.getElementById("footer").innerHTML = `
      <p><b>${d.sample ? "샘플 데이터입니다." : "실제 시장 데이터입니다."}</b> 판정 생성 ${kst(d.generated_at, true)} KST</p>${rows}${oc}
      <p>판정은 정해진 규칙과 숫자로만 만들어지며 투자 권유가 아닙니다.</p>`;
  }

  // ---------- routing ----------
  async function show() {
    const sym = (location.hash.slice(1) || summary.symbols[0].symbol).toUpperCase();
    const known = summary.symbols.find((s) => s.symbol === sym) ? sym : summary.symbols[0].symbol;
    renderTabs(known);
    try {
      current = await getJSON(`data/${known}.json`);
      render(current);
    } catch (e) {
      document.getElementById("app").innerHTML = `<section class="hero wrap"><p class="error">${esc(known)} 데이터를 불러오지 못했습니다: ${esc(e.message)}</p></section>`;
    }
    window.scrollTo({ top: 0 });
  }

  async function init() {
    try {
      summary = await getJSON("data/summary.json");
    } catch (e) {
      document.getElementById("app").innerHTML = `<section class="hero wrap"><p class="error">데이터를 불러오지 못했습니다 (${esc(e.message)}).<br>로컬에서는 <code>python -m http.server -d site 8000</code> 으로 열어 주세요.</p></section>`;
      return;
    }
    window.addEventListener("hashchange", show);
    document.addEventListener("click", (e) => {
      const btn = e.target.closest("[data-band]");
      if (btn) {
        bandLevel = btn.dataset.band;
        document.querySelectorAll("[data-band]").forEach((b) => b.setAttribute("aria-pressed", String(b === btn)));
        if (repaint) repaint();
        return;
      }
      const lb = e.target.closest("[data-lt]");
      if (lb) {
        ltRange = lb.dataset.lt;
        document.querySelectorAll("[data-lt]").forEach((b) => b.setAttribute("aria-pressed", String(b === lb)));
        if (current) applyLtRange(current);
        return;
      }
      const pb = e.target.closest("[data-plan]");
      if (pb) {
        planMode = pb.dataset.plan;
        document.querySelectorAll("[data-plan]").forEach((b) => b.setAttribute("aria-pressed", String(b === pb)));
        if (current) drawPlanChart(current);
        return;
      }
      const a = e.target.closest("[data-jump]");
      if (!a) return;
      e.preventDefault();
      document.getElementById(a.dataset.jump)?.scrollIntoView({ behavior: "smooth" });
    });
    show();
  }

  init();
})();
