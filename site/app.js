/* MA Desk page. Reads data/summary.json and data/<SYMBOL>.json written by engine/build.py.
   All numbers come from the rule engine; this file only lays them out. */
(function () {
  "use strict";

  const TF_KO = { "1h": "1시간봉", "4h": "4시간봉", "1d": "일봉", "1w": "주봉" };
  const STATE_KO = { UP_CONF: "상승 확정", UP_TRY: "상승 시도", SIDE: "횡보", DOWN_TRY: "하락 시도", DOWN_CONF: "하락 확정" };
  const STATE_COLOR = { UP_CONF: "#1f9d55", UP_TRY: "#a8e0bd", SIDE: "#d9d9de", DOWN_TRY: "#f4b8b3", DOWN_CONF: "#e0453a" };
  const MAS = [7, 21, 60, 120, 224, 365];
  // dark theme: 7 light sky blue, 21 light green, then heavier and brighter towards white
  const MA_COLOR = { 7: "#7cc8f0", 21: "#86d29a", 60: "#6B7385", 120: "#959CAA", 224: "#C2C7D0", 365: "#F2F2F2" };
  const MA_WIDTH = { 7: 1.5, 21: 1.5, 60: 1.5, 120: 1.75, 224: 2, 365: 2.25 };
  const GRADE_CLASS = { "유력": "g1", "충분": "g2", "적절": "g3" };
  const KST = 9 * 3600;

  let summary = null;
  let charts = [];
  let bandLevel = "유력";   // which divergence grades are shaded on the chart
  let repaint = null;
  const STRUCT_BARS = 720;
  let current = null;      // data of the symbol on screen
  const PLAN_BARS = 180;   // first view of the plan chart; older closes appear when zooming out
  const MAIN_BARS = 300;   // first view of the main chart
  let ltCharts = [];
  let ltRange = "holders";
  const LT_COLOR = { lth: "#6F8FE0", sth: "#E8743B", accum: "#2BB673" };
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
  const signed = (n) => (n > 0 ? `+${n}` : `${n}`);

  // reference material (history tables, method notes) stays one click away instead of in the reading path
  const fold = (label, body) => (body ? `<details class="fold"><summary>${label}</summary><div class="fold-body">${body}</div></details>` : "");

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
    const H = d.headlines;
    const t4 = d.timeframes["4h"];
    const app = document.getElementById("app");
    app.innerHTML = `
      ${hero(d, H)}
      ${sec1(d)}
      ${sec2(d)}
      ${d.trend ? sec3(d) : ""}
      ${sec4(d)}
      ${sec5(d)}
      ${sec6(d)}
      ${sec7(d)}
      ${H.longterm && d.longterm ? sec8(d) : ""}
      <section class="section ref"><div class="wrap">
        ${fold("이 화면은 이렇게 판단합니다 · 쉬운 설명과 예시", easyBody())}
        ${fold("기준과 규칙 전체", `<div class="rules">${rulesBody()}</div>`)}
      </div></section>`;
    app.querySelectorAll(".postit").forEach(cleanNoteGlyphs);
    drawChart(d);
    drawStructChart(d);
    drawPosChart(d);
    drawLongterm(d);
    renderFooter(d);
    setupMarks(app);
    document.title = `${d.name} ${STATE_KO[t4.label]} · MA Desk`;
  }

  function hero(d, H) {
    const badges = [];
    if (d.sample) badges.push(`<span class="badge alert">샘플 데이터 — 실제 가격 아님</span>`);
    if (d.stale) badges.push(`<span class="badge warn">일부 데이터가 갱신되지 않음 (직전 데이터 사용)</span>`);
    if (d.timeframes["4h"].setup) badges.push(`<span class="badge star">★ 선호 셋업 진행 중</span>`);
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

  // ---------- sections: 3~4 short lines, hand-drawn marks, details on a sticky note (DESIGN.md) ----------
  // Every number below is read from the engine's data as-is; this code only words and lays it out.
  const UL = (s) => `<span data-mark="underline">${s}</span>`;   // the conclusion sentence
  const CI = (s) => `<span data-mark="circle">${s}</span>`;      // the one key number
  const noParen = (s) => String(s ?? "").replace(/\s*\([^)]*\)/g, "").trim();
  const unParen = (s, sep) => String(s ?? "").replace(/\s*\(([^)]*)\)/g, `${sep}$1`).trim();  // keep the words, drop the brackets
  const dashParts = (s) => String(s ?? "").split(" — ").map((x) => x.trim()).filter(Boolean);
  const dot = (s) => (/[.!?]$/.test(s) ? s : s + ".");
  const pctTxt = (x) => (x === null || x === undefined ? "-" : `${x}%`);
  const rTxt = (x) => (x === null || x === undefined ? "-" : `${x > 0 ? "+" : ""}${x.toFixed(2)}R`);
  const dirKo = (n) => (n > 0 ? "상승" : n < 0 ? "하락" : "횡보");
  const TF_SHORT = { "1h": "1시간", "4h": "4시간", "1d": "일봉", "1w": "주봉" };
  const TILT = [-1.5, -1, -2, -1.2, -1.8, -0.8, -1.4, -1.1];
  const RES_KO = { win: "익절", loss: "손절", timeout: "기간만료", scratch: "본전" };
  const gradeOrder = (g) => ({ "유력": 0, "충분": 1, "적절": 2 }[g] ?? 3);

  // a small table for the sticky note: rows of cells, first row is the header
  const ntable = (rows) => `<table class="ntable">${rows.map((r, i) => `<tr${i ? "" : ' class="nth"'}>${r.map((c) => `<td>${c}</td>`).join("")}</tr>`).join("")}</table>`;
  const np = (s) => `<p>${s}</p>`;
  const nh = (s) => `<p class="nhead">${s}</p>`;

  function section(n, name, o) {
    const title = o.big ? `<p class="stop-big">${o.title}</p>` : `<h2>${o.grade ? gradePill(o.grade) : ""}${o.title}</h2>`;
    const lines = o.lines.filter(Boolean).map((l) => `<p class="line">${l}</p>`).join("");
    return `
      <section class="section" id="s${n}">
        <div class="wrap">
          <div class="sec-head">
            <div class="sec-title"><p class="step">${name}</p>${title}</div>
            ${o.note ? `<button type="button" class="note-btn" data-note="n${n}" aria-expanded="false" aria-controls="n${n}">상세 설명 보기</button>` : ""}
          </div>
          <div class="sec-body">
            <div class="lines">${lines}</div>
            ${o.note ? `<aside class="postit" id="n${n}" hidden style="--tilt:${TILT[(n - 1) % TILT.length]}deg" aria-label="${esc(name)} 상세 설명">${o.note}</aside>` : ""}
          </div>
          ${o.charts || ""}
        </div>
      </section>`;
  }

  // ---------- 1. MA arrangement + divergence ----------
  function sec1(d) {
    const H = d.headlines.phase, t = d.timeframes["4h"], c = t.conditions;
    const [head, ...rest] = dashParts(H.title);
    const align = t.align > 0 ? "정배열" : t.align < 0 ? "역배열" : "배열 없음";
    const l2 = t.state
      ? `7, 21, 60선 ${align} ${c.run_len}봉째, 확정 ${CI(`${t.conf_age}봉째`)}.`
      : `아직 확정이 아닙니다. 미확정 ${CI(`${t.sideways_len}봉째`)}, ${align} ${c.run_len}봉째.`;
    const l3 = t.long_align === 1 ? "6개 이평이 모두 정배열이라 장기 상승장입니다."
      : t.long_align === -1 ? "6개 이평이 모두 역배열이라 장기 하락장입니다." : "6개 이평은 한 방향으로 줄 서 있지 않습니다.";
    const act = d.div_active || [];
    const groups = {};
    act.forEach((v) => { const k = `${TF_KO[v.tf]} ${v.type === "bull" ? "상승" : "하락"}`; groups[k] = (groups[k] || 0) + 1; });
    const l4 = act.length ? `진행 중인 다이버전스: ${Object.entries(groups).map(([k, n]) => `${k} ${n}개`).join(", ")}.` : "진행 중인 다이버전스는 없습니다.";

    // note
    const D = summary.div;
    const divs = ["1h", "4h", "1d", "1w"].flatMap((tf) => d.timeframes[tf]?.divergences || [])
      .sort((a, b) => (a.status === "active" ? 0 : 1) - (b.status === "active" ? 0 : 1) || gradeOrder(a.grade) - gradeOrder(b.grade) || Date.parse(b.confirmed) - Date.parse(a.confirmed));
    const live = divs.filter((v) => v.status === "active"), ended = divs.filter((v) => v.status !== "active").slice(0, 4);
    const divRow = (v) => [`${TF_SHORT[v.tf]} ${v.type === "bull" ? "상승" : "하락"}`, v.status === "active" ? `진행 ${v.age}/${v.max_age}봉` : v.status === "done" ? "역할 끝" : "기간 만료", v.grade];
    const R = d.div_record;
    const rec = R ? ntable([["시간대", "횟수", "50 도달", "평균"], ...["1h", "4h", "1d", "1w"].map((tf) => {
      const x = R[tf].all;
      return x.n ? [TF_SHORT[tf], x.n, pctTxt(x.done_pct), x.ret_avg === null ? "-" : `${x.ret_avg > 0 ? "+" : ""}${x.ret_avg.toFixed(2)}%`] : [TF_SHORT[tf], "0", "-", "-"];
    })]) : "";
    const mine = R && R["4h"].symbol;
    const note = [
      nh("확정은 네 가지가 다 맞을 때예요"),
      ntable([["조건", "지금"],
        ["배열이 6봉 넘게 유지", `${c.run_len}봉`],
        ["7과 60 간격 0.6 ATR 넘게", `${c.gap_atr ?? "-"} ATR`],
        ["60선이 같은 쪽으로 기울기", `${c.slope_atr ?? "-"}`],
        ["30봉 안 전환 3번 이하", `${c.flips}번`]]),
      np("하나라도 빠지면 시도, 배열이 없으면 횡보예요."),
      nh("다이버전스"),
      np(`RSI ${D.bull_max} 아래나 ${D.bear_min} 위에서 생긴 것만 세요. RSI가 ${D.done_rsi}에 닿거나 기간이 지나면 끝이에요.`),
      divs.length ? ntable([["시간대", "상태", "등급"], ...live.map(divRow), ...ended.map(divRow)]) : np("최근 다이버전스가 없어요."),
      rec ? nh("다이버전스 과거 기록, 6종목") + rec : "",
      mine && mine.n ? np(`${esc(d.name)} 4시간봉만 보면 ${mine.n}번 중 ${pctTxt(mine.done_pct)}가 RSI ${D.done_rsi}까지 갔어요.`) : "",
      np("차트의 연한 칠은 다이버전스 구간이고, 두 점을 이은 선이 가격과 RSI가 엇갈린 자리예요."),
    ].join("");

    const legend = MAS.map((n) => `<span><i style="background:${MA_COLOR[n]}"></i>${n}선</span>`).join("");
    const charts = `
      <div class="chart-card">
        <div class="legend">${legend}
          <span><i class="box" style="background:rgba(52,199,89,.18)"></i>상승 다이버전스</span>
          <span><i class="box" style="background:rgba(255,59,48,.16)"></i>하락 다이버전스</span>
        </div>
        <div class="band-ctl" role="group" aria-label="다이버전스 표시 등급">
          <span class="small">다이버전스 표시</span>
          ${["유력", "유력·충분", "전체"].map((k) => `<button type="button" data-band="${k}" aria-pressed="${k === bandLevel}">${k === "유력" ? "유력만" : k}</button>`).join("")}
        </div>
        <div id="chart"></div>
        <div class="rsi-label"><span>RSI 14</span><span class="small">${D.bear_min} 위 과매수, ${D.bull_max} 아래 과매도</span></div>
        <div id="rsichart"></div>
      </div>`;
    return section(1, "판단 근거 1 · 이평선 배열과 다이버전스", {
      title: esc(noParen(head)),
      lines: [rest.length ? UL(esc(dot(noParen(rest.join(", "))))) : UL(esc(`${STATE_KO[t.label]} 상태입니다.`)), l2, esc(l3), esc(l4)],
      note, charts,
    });
  }

  // ---------- 2. trend stretches ----------
  function sec2(d) {
    const s = d.timeframes["4h"].struct, P = d.struct4h.params, S = d.struct4h;
    const prev = String(s.text || "").includes(" → ") ? s.text.split(" → ")[0] : "";
    const l1 = prev ? `${prev}가 끝나고 ${s.name}로 바뀌었습니다.` : `${s.name}가 이어지고 있습니다.`;
    const l2 = s.state ? `지금 ${CI(`${s.bars}봉째`)}, 추세가 ${esc(s.strength || "이어지는 중")}입니다.` : `지금 ${CI(`${s.bars}봉째`)}, 이평 7, 21, 60이 좁게 붙어 있습니다.`;
    const sw = d.trend && d.trend.sideways;
    const swOn = sw && sw.active && sw.base;
    const l3 = swOn && sw.base.all.up_pct !== null
      ? `과거 같은 길이의 횡보는 상승 ${sw.base.all.up_pct}%, 하락 ${(100 - sw.base.all.up_pct).toFixed(1)}%로 끝났습니다.` : "";

    const sg = (x) => (x > 0 ? "+" : "") + x;
    const byl = sw ? sw.by_length : null;
    const days = (b) => (b === null || b === undefined ? "-" : `${b}봉, 약 ${Math.max(1, Math.round(b / 6))}일`);
    const note = [
      nh("이렇게 나눠요"),
      np(`최근 ${P.window}봉 동안 이평 7, 21, 60이 ${S.squeeze_pct}% 폭 안에 모여 있으면 횡보예요. 지금 폭은 ${S.band_pct}%예요.`),
      np(`횡보가 아니면 슈퍼트렌드 ${P.st_len}, ${P.st_mult}배를 봐요. 종가가 선 위면 상승, 아래면 하락 추세예요.`),
      np(`${P.hold}봉 이어져야 구간이 바뀌고, 지금 7과 60 간격은 ${sg(S.gap_pct)}%예요.`),
      np("색이 진하면 간격이 벌어지는 중, 연하면 좁아지는 중이에요."),
      swOn ? nh(`지금 횡보 ${sw.bars}봉째, 신호 적중률`) + ntable([["신호", "지금", "적중률"], ...sw.signals.map((g) => [esc(g.name), g.now > 0 ? "상승" : g.now < 0 ? "하락" : "없음", g.acc === null ? "-" : `${g.acc}%`])])
        + np(`적중률 ${sw.min_acc}% 넘는 신호만 세면 상승 ${sw.vote.up}, 하락 ${sw.vote.down}이에요. 확정까지 보통 ${days(sw.base.all.left_med)} 걸렸어요.`) : "",
      byl ? nh("횡보가 끝난 뒤 나온 추세, 6종목") + ntable([["횡보 길이", "횟수", "상승", "하락"], ...byl.all.filter((r) => r.n).map((r) => [`${r.range[0]}${r.range[1] ? "~" + (r.range[1] - 1) : "+"}봉`, r.n, r.up, r.down])]) : "",
    ].join("");

    const charts = `
      <div class="chart-card">
        <div class="legend">
          <span><i style="background:#F2F2F2"></i>4시간봉 종가</span>
          <span><i class="box" style="background:${BOX[0].fill[0]};border:1px solid ${BOX[0].bd}"></i>횡보</span>
          <span><i class="box" style="background:${BOX[1].fill[1]};border:1px solid ${BOX[1].bd}"></i><i class="box" style="background:${BOX[1].fill[0]};border:1px solid ${BOX[1].bd}"></i>상승 추세, 진하면 강해지는 중</span>
          <span><i class="box" style="background:${BOX[-1].fill[1]};border:1px solid ${BOX[-1].bd}"></i><i class="box" style="background:${BOX[-1].fill[0]};border:1px solid ${BOX[-1].bd}"></i>하락 추세</span>
        </div>
        <div id="structchart"></div>
      </div>`;
    return section(2, "판단 근거 2 · 횡보·상승·하락 추세", {
      title: esc(`4시간봉 ${s.bars}봉째 ${s.name}`),
      lines: [UL(esc(l1)), l2, esc(l3)], note, charts,
    });
  }

  // ---------- 3. summary + take-profit ----------
  function sec3(d) {
    const tr = d.trend;
    const parts = dashParts(tr.title);
    const head = noParen(parts[0]).replace(/·/g, ", ");
    const l1 = parts.length > 1 ? dot(unParen(parts.slice(1).join(", "), ", ")) : "";
    const first = String(tr.detail || "").split(". ")[0];
    const l2txt = dot(first.replace(/기준\((\d+)봉 이상\)/, "$1봉 기준").replace(/\s*\([^)]*\)/g, ""));
    const l2 = esc(l2txt).replace(/\d+봉/, (m) => CI(m));
    const lv = tr.levels || {};
    const l3 = lv.entry !== undefined ? `진입 ${fmt(lv.entry)}, 익절 ${fmt(lv.target)}, 손절 ${fmt(lv.stop)}.`
      : lv.range_hi !== undefined ? `${tr.stage === "sideways" ? "지금" : "직전"} 횡보 구간 ${fmt(lv.range_lo)} ~ ${fmt(lv.range_hi)}.` : "";
    const L = tr.ladder;
    const side = tr.dir === -1 ? L.below : L.above;
    const t0 = side && side[0];
    const l4 = t0 ? `${tr.dir === -1 ? "아래쪽" : "위쪽"} 첫 익절 후보는 ${unParen(t0.names.join(", "), " ")} ${fmt(t0.value)}, ${t0.pct > 0 ? "+" : ""}${t0.pct.toFixed(1)}%.` : "";

    const bt = tr.backtest;
    const statTxt = (x) => (x && x.n ? `${x.n}번, 승률 ${x.win_rate}%, 평균 ${rTxt(x.avg_r)}` : "거래 없음");
    const lrow = (g) => [esc(g.names.join(", ")), fmt(g.value), `${g.pct > 0 ? "+" : ""}${g.pct.toFixed(1)}%`];
    const trades = (tr.trades || []).slice().reverse().slice(0, 6);
    const note = [
      nh("진입은 이럴 때만 해요"),
      np(`이평 배열이 ${tr.params.min_sideways}봉 넘게 횡보한 뒤 확정되고, 추세 구간이 반대 방향이 아니면 확정 봉 종가에 들어가요.`),
      np(`손절은 진입가에서 4시간봉 ATR ${tr.params.stop_atr}개, 익절은 진입가 너머 첫 이평선이에요.`),
      tr.detail && tr.detail.includes(". ") ? np(esc(tr.detail.split(". ").slice(1).join(". "))) : "",
      nh("익절 후보 이평선"),
      ntable([["이평선", "가격", "거리"], ...L.above.slice(0, 4).reverse().map(lrow), [`현재가`, fmt(current.price), ""], ...L.below.slice(0, 4).map(lrow)]),
      nh(`이 기준의 백테스트, ${bt.years}년`),
      np(`6종목은 ${statTxt(bt.all)}. ${esc(d.name)}은 ${statTxt(bt.symbol)}.`),
      ntable([["연도", "횟수", "승률", "평균"], ...Object.entries(bt.by_year || {}).map(([y, s]) => [y, s.n, pctTxt(s.win_rate), rTxt(s.avg_r)])]),
      np("R은 손절 폭 1개만큼의 손익이에요. 수수료 포함이에요."),
      trades.length ? nh("최근 거래") + ntable([["진입", "방향", "결과", "R"], ...trades.map((x) => [kst(x.time, true).slice(2, 10), x.dir === 1 ? "매수" : "매도", RES_KO[x.result], rTxt(x.r)])]) : "",
    ].join("");
    return section(3, "총정리 · 익절 기준", {
      title: esc(head), lines: [l1 ? UL(esc(l1)) : "", l2, esc(l3), esc(l4)], note,
    });
  }

  // ---------- 4. timeframes compared ----------
  // greyscale strip: up states above the midline, down states below, darker = confirmed
  function greyStrip(hist) {
    const n = hist.length;
    const Y = { UP_CONF: [0, 0.5, 1], UP_TRY: [0, 0.5, 0.4], DOWN_TRY: [0.5, 0.5, 0.4], DOWN_CONF: [0.5, 0.5, 1] };
    const rects = hist.map((h, i) => {
      const y = Y[h.label];
      return y ? `<rect x="${i}" y="${y[0]}" width="1.02" height="${y[1]}" fill="#1F2A48" fill-opacity="${y[2]}"></rect>` : "";
    }).join("");
    return `<svg class="gstrip" viewBox="0 0 ${n} 1" preserveAspectRatio="none" role="img" aria-label="최근 ${n}봉 상태, 위는 상승, 아래는 하락">${rects}<rect x="0" y="0.49" width="${n}" height="0.02" fill="#1F2A48" fill-opacity="0.35"></rect></svg>`;
  }
  function sec4(d) {
    const H = d.headlines.compare;
    const tparts = dashParts(H.title);
    const dparts = dashParts(H.detail);
    const reason = dparts.length > 1 ? dparts.slice(0, -1).join(", ") : "";
    const tfs = ["1h", "4h", "1d", "1w"].filter((tf) => d.timeframes[tf]);
    const l1 = tparts.length > 1 ? dot(tparts.slice(1).join(", ")) : reason ? dot(reason) : "";
    const l2 = tparts.length > 1 && reason ? dot(reason) : "";
    const l3 = dot(tfs.map((tf) => `${TF_SHORT[tf]} ${STATE_KO[d.timeframes[tf].label]}`).join(", "));
    const l4 = "점수: " + tfs.map((tf) => `${TF_SHORT[tf]} ${tf === "4h" ? CI(signed(d.timeframes[tf].score)) : signed(d.timeframes[tf].score)}`).join(", ") + ".";
    const note = [
      nh("등급은 이렇게 매겨요"),
      np("4시간봉과 일봉이 같은 쪽으로 확정이면 유력이에요."),
      np("한쪽만 확정이고 다른 쪽이 같은 쪽 시도면 충분, 4시간봉만 확정이면 적절이에요."),
      np("점수는 마이너스 100이 가장 강한 하락, 플러스 100이 가장 강한 상승이에요."),
      ntable([["시간대", "유지", "간격", "전환"], ...tfs.map((tf) => { const c = d.timeframes[tf].conditions; return [TF_SHORT[tf], `${c.run_len}봉`, `${c.gap_atr ?? "-"}`, `${c.flips}번`]; })]),
      nh("최근 상태 띠"),
      tfs.map((tf) => `<div class="nstrip"><span>${TF_SHORT[tf]}</span>${greyStrip(d.timeframes[tf].history)}</div>`).join(""),
      np("가운데 선 위는 상승, 아래는 하락이에요. 진하면 확정, 연하면 시도, 빈 곳은 횡보예요."),
    ].join("");
    return section(4, "시간대 비교 · 이평 배열", {
      title: esc(noParen(tparts[0] || H.title)), grade: H.grade,
      lines: [l1 ? UL(esc(l1)) : "", esc(l2), esc(l3), l4], note,
    });
  }

  // ---------- 5. next direction ----------
  function sec5(d) {
    const H = d.headlines.direction, dr = d.direction, fw = d.stats.forward;
    const nu = dr.up.length, nd = dr.down.length;
    const big = nd >= nu ? ["하락", nd, "상승", nu] : ["상승", nu, "하락", nd];
    const l1 = `${big[0]} 근거 ${CI(`${big[1]}개`)}, ${big[2]} 근거 ${big[3]}개입니다.`;
    // the same reason can appear twice (two live divergences); say it once with a count
    const some = (arr) => {
      if (!arr.length) return "없음";
      const seen = new Map();
      arr.map(noParen).forEach((x) => seen.set(x, (seen.get(x) || 0) + 1));
      const shown = [...seen.entries()].slice(0, 2);
      const used = shown.reduce((a, [, n]) => a + n, 0);
      return shown.map(([x, n]) => (n > 1 ? `${x} ${n}개` : x)).join(", ") + (arr.length > used ? ` 외 ${arr.length - used}개` : "");
    };
    const bars = fw.forward_bars ?? 24;
    const l4 = fw.up_ratio === null ? "같은 상태의 과거 표본이 없습니다."
      : `같은 상태에서 ${Math.round(bars / 6)}일 뒤 오른 비율 ${fw.up_ratio}%, 중간값 ${fw.median_pct > 0 ? "+" : ""}${fw.median_pct}%.`;
    const li = (arr) => (arr.length ? `<ul class="nlist">${arr.map((x) => `<li>${esc(x)}</li>`).join("")}</ul>` : np("없어요."));
    const note = [
      nh(`상승 근거 ${nu}개`), li(dr.up),
      nh(`하락 근거 ${nd}개`), li(dr.down),
      dr.na.length ? np(`해당 없음: ${esc(dr.na.join(", "))}`) : "",
      fw.up_ratio === null ? "" : np(`과거 비율은 구간 ${fw.episodes}개, ${fw.bars}봉으로 셌어요.${fw.few ? " 표본이 적어요." : ""} 이웃한 봉은 겹치니까 구간 수가 실제 표본에 가까워요.`),
    ].join("");
    return section(5, "다음 방향", {
      title: esc(noParen(H.title)),
      lines: [UL(l1), esc(`상승 쪽: ${some(dr.up)}.`), esc(`하락 쪽: ${some(dr.down)}.`), esc(l4)], note,
    });
  }

  // ---------- 6. where to buy / sell ----------
  function sec6(d) {
    const H = d.headlines.where, z = d.zones;
    const plan = (p, side) => `${side} 진입 ${fmt(p.entry)}, 손절 ${fmt(p.stop)}, ${p.target === null ? "목표 없음" : `1차 목표 ${fmt(p.target)}`}.`;
    const rr = (p, side, mark) => {
      const v = p.rr === null ? "계산 불가" : String(p.rr);
      return `${side} 손익비 ${mark && p.rr !== null ? CI(esc(v)) : esc(v)}${p.rr === null ? "" : `, ${esc(p.rr_label)}`}`;
    };
    const lines = [];
    lines.push(UL(esc(z.buy ? plan(z.buy, "매수") : dot(noParen(z.notes.buy || "매수 검토 구간이 없습니다")))));
    lines.push(esc(z.sell ? `매도 검토 구간 ${fmt(z.sell.zone.lo)} ~ ${fmt(z.sell.zone.hi)}.` : dot(noParen(z.notes.sell || "매도 검토 구간이 없습니다"))));
    if (z.sell) lines.push(esc(plan(z.sell, "매도")));
    const rrs = [z.buy && rr(z.buy, "매수", true), z.sell && rr(z.sell, "매도", !z.buy)].filter(Boolean);
    if (rrs.length) lines.push(rrs.join(", ") + ".");

    const zoneNote = (p, side) => (p ? nh(`${side} 검토 구간 ${fmt(p.zone.lo)} ~ ${fmt(p.zone.hi)}, ${p.zone.grade}`)
      + np(`점수 ${p.zone.score}. 근거는 ${p.zone.items.map((i) => `${esc(i.label)} ${fmt(i.price)}`).join(", ")}.`) : "");
    const zrow = (s) => [`${fmt(s.lo)} ~ ${fmt(s.hi)}`, s.score, `${s.dist_pct > 0 ? "+" : ""}${s.dist_pct}%`];
    const top = (arr) => arr.slice().sort((a, b) => Math.abs(a.dist_pct) - Math.abs(b.dist_pct)).slice(0, 5);
    const note = [
      zoneNote(z.buy, "매수"), zoneNote(z.sell, "매도"),
      nh("점수는 이렇게 매겨요"),
      np("일봉, 주봉 이평 2점. 상승 다이버전스 저점 2점. 4시간봉 고점, 저점 1.5점. 보유자 평단 1.5점. 4시간봉 이평 1점."),
      np("6점 넘으면 유력, 3.5점 넘으면 충분이에요. 진입은 구간 가운데, 손절은 구간 끝에서 4시간봉 ATR 1개 바깥이에요."),
      np("손익비가 2 넘으면 좋음, 1에서 2는 보통, 1 아래면 불리예요."),
      z.supports.length ? nh("지지 구간, 가까운 순") + ntable([["구간", "점수", "거리"], ...top(z.supports).map(zrow)]) : "",
      z.resistances.length ? nh("저항 구간, 가까운 순") + ntable([["구간", "점수", "거리"], ...top(z.resistances).map(zrow)]) : "",
      nh("일봉, 주봉 이평 근처"),
      ntable([["이평", "가격", "거리"], ...d.proximity.map((p) => [`${TF_SHORT[p.tf]} ${p.ma}선`, fmt(p.value), p.dist_pct === null ? "-" : `${p.dist_pct > 0 ? "+" : ""}${p.dist_pct}%${p.near ? ", 근접" : ""}`])]),
    ].join("");

    const pos = posLevels(d);
    const near = (arr, word) => (arr.length ? `${word}: ${arr[0].name} ${fmt(arr[0].value)}, ${arr[0].pct > 0 ? "+" : ""}${arr[0].pct.toFixed(1)}%` : `${word}: 이평선 없음`);
    const charts = `
      <div class="chart-card pos-chart">
        <div class="plan-top"><div class="ev-title">지금 가격과 가까운 이평선</div></div>
        <p class="plan-basis">${esc(near(pos.above, "바로 위 저항"))} / ${esc(near(pos.below, "바로 아래 지지"))}</p>
        <div id="poschart"></div>
        <div class="legend plan-legend">
          <span><i style="background:#F2F2F2"></i>4시간봉 종가</span>
          ${Object.entries(TF_LINE).map(([tf, c]) => `<span><i style="background:${c.color};height:${c.width + 1}px"></i>${TF_KO[tf]} 이평</span>`).join("")}
          <span class="small">위는 저항, 아래는 지지. 이평선은 지금 값</span>
        </div>
      </div>`;
    return section(6, "살 곳", { title: esc(noParen(H.title)), lines, note, charts });
  }

  // ---------- 7. stop ----------
  function sec7(d) {
    const H = d.headlines.stop, z = d.zones, t4 = d.timeframes["4h"];
    const title = esc(H.title).replace(/[\d][\d,]*(?:\.\d+)?/, (m) => CI(m));
    const sents = String(H.detail || "").replace(/\.$/, "").split(". ");
    const how = (sents[0] || "").replace(/\s*\+\s*4H ATR 1개$/, "에 4시간봉 ATR 1개를 더한 자리입니다.").replace(/\s*−\s*4H ATR 1개$/, "에서 4시간봉 ATR 1개를 뺀 자리입니다.");
    const other = sents.find((x) => x.startsWith("매도 쪽:") || x.startsWith("매수 쪽:"));
    const l2 = other ? dot(other.replace(/^(매[도수] 쪽):\s*/, "$1은 ")) : "";
    const p = z.buy || z.sell;
    const fits = p && t4.atr && Math.abs((z.buy ? p.zone.lo - t4.atr : p.zone.hi + t4.atr) - p.stop) <= Math.abs(p.stop) * 0.002;
    const note = [
      nh("손절은 이렇게 정해요"),
      p ? np(`4시간봉 ATR은 ${fmt(t4.atr)}이에요.`) : "",
      fits ? np(z.buy ? `매수 구간 아래 끝 ${fmt(p.zone.lo)}에서 ATR을 빼면 ${fmt(p.stop)}이에요.` : `매도 구간 위 끝 ${fmt(p.zone.hi)}에 ATR을 더하면 ${fmt(p.stop)}이에요.`) : "",
      np("ATR은 봉 하나가 평소 움직이는 폭이에요. 그만큼 더 밀리면 판단이 틀린 걸로 봐요."),
      np("진입하고 나서 손절가가 바뀌지는 않아요. 들어갈지는 직접 정해요."),
    ].join("");
    return section(7, "손절", {
      big: true, title,
      lines: [how ? esc(dot(how)) : "", esc(l2), "판단이 틀렸다는 기준일 뿐, 매수나 매도 지시가 아닙니다."], note,
    });
  }

  // ---------- 8. long-term (BTC only) ----------
  function sec8(d) {
    const H = d.headlines.longterm, oc = d.onchain || {};
    const [head, ...rest] = dashParts(H.title);
    const lth = oc.lth_realized_price?.value, sth = oc.sth_realized_price?.value, zv = oc.mvrv_z?.value;
    const [ZT, ZB] = summary.lt_zone || [5, 20];
    const lines = [rest.length ? UL(esc(dot(rest.join(", ")))) : ""];
    if (lth) {
      const top = lth * (1 - ZT / 100), bot = lth * (1 - ZB / 100);
      const away = (x) => `${Math.abs((x / d.price - 1) * 100).toFixed(1)}%`;
      lines.push(esc(`모아가기 구간 ${fmt(top)} ~ ${fmt(bot)}.`));
      lines.push(d.price > top ? `시작선까지 ${CI(away(top))} 더 내려가야 닿습니다.`
        : d.price >= bot ? `구간 바닥까지 ${CI(away(bot))} 남았습니다.` : "구간 바닥보다 아래에 있습니다.");
    }
    if (zv !== undefined && zv !== null) lines.push(esc(`MVRV Z는 ${zv.toFixed(2)}, ${zv < 0 ? "저평가 영역입니다." : zv > 3 ? "과열 영역입니다." : "보통 영역입니다."}`));
    const rel = (ref) => (ref ? `현재가가 ${Math.abs(((d.price - ref) / ref) * 100).toFixed(1)}% ${d.price >= ref ? "위" : "아래"}` : "-");
    const note = [
      ntable([["지표", "값", "현재가는"],
        ["장기보유자 평단", fmt(lth), rel(lth).replace("현재가가 ", "")],
        ["단기보유자 평단", fmt(sth), rel(sth).replace("현재가가 ", "")],
        ["MVRV Z", zv === undefined || zv === null ? "-" : zv.toFixed(2), "0 아래 저평가, 3 위 과열"]]),
      np(`${esc(oc.lth_realized_price?.date || "-")} 기준이에요. 평단 데이터는 약 1주 늦어요.`),
      nh("용어"),
      np(`모아가기 시작선은 장기보유자 평단보다 ${ZT}% 낮은 가격이에요. 거기서 ${ZB}% 아래까지를 모아가기 좋은 구간으로 봐요.`),
      np("장기보유자 평단은 155일 넘게 들고 있는 사람들의 평균 매입가예요. 단기보유자 평단은 그보다 최근에 산 사람들 거예요."),
      np("MVRV Z는 시가총액이 모두가 산 가격의 합보다 얼마나 위, 아래에 있는지 보는 값이에요. 참고만 하고 방향 근거에는 안 넣어요."),
      np("단기 매매 판단과는 따로 보는 기준이에요."),
      nh("출처"),
      np("MVRV Z는 Coin Metrics 무료 데이터로 계산해요. 평단은 BGeometrics 무료 데이터로, 2022년 12월부터 있어요."),
    ].join("");
    const charts = `
      <div class="chart-card">
        <div class="plan-top">
          <div class="legend" style="padding:0">
            <span><i style="background:#F2F2F2"></i>BTC 가격, 일봉 로그</span>
            <span><i style="background:${LT_COLOR.lth}"></i>장기보유자 평단</span>
            <span><i style="background:${LT_COLOR.sth}"></i>단기보유자 평단</span>
            <span><i style="background:${LT_COLOR.accum}"></i>모아가기 시작선, 구간 바닥</span>
          </div>
          <div class="band-ctl" style="padding:0" role="group" aria-label="기간">
            ${[["holders", "평단 데이터 기간"], ["all", "전체 2010~"]].map(([k, l]) => `<button type="button" data-lt="${k}" aria-pressed="${ltRange === k}">${l}</button>`).join("")}
          </div>
        </div>
        <div id="ltchart"></div>
        <div class="rsi-label"><span>MVRV Z-score</span><span class="small">연두는 0 아래 저평가, 분홍은 3 위 과열</span></div>
        <div id="ltzchart"></div>
      </div>`;
    return section(8, "장기 관점 · 비트코인만", { title: esc(noParen(head)), lines, note, charts });
  }

  // ---------- sticky-note glyphs: the handwriting subset has no · — – ↑ ↓ … × ± ≥ ≤ ° ₩ ----------
  const GLYPH = [
    [/≥\s*([\d.,]+)/g, "$1 이상"], [/≤\s*([\d.,]+)/g, "$1 이하"], [/±\s*([\d.,]+)/g, "위아래 $1"],
    [/\s*·\s*/g, ", "], [/\s*[—–]\s*/g, ", "], [/…/g, "..."], [/↑/g, "상승"], [/↓/g, "하락"],
    [/×/g, "배"], [/°/g, ""], [/₩/g, "원"],
  ];
  function cleanNoteGlyphs(root) {
    const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
    const nodes = [];
    while (walker.nextNode()) nodes.push(walker.currentNode);
    nodes.forEach((n) => { let t = n.nodeValue; GLYPH.forEach(([re, to]) => { t = t.replace(re, to); }); if (t !== n.nodeValue) n.nodeValue = t; });
  }

  // ---------- hand-drawn marks (Rough Notation) ----------
  const REDUCED = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  const kstDay = () => new Date(Date.now() + KST * 1000).toISOString().slice(0, 10);
  const FIRST_TODAY = (() => {
    try {
      const first = localStorage.getItem("md-drawn-day") !== kstDay();
      localStorage.setItem("md-drawn-day", kstDay());
      return first;
    } catch (e) { return false; }
  })();
  let marks = [];
  let markIO = null;
  function setupMarks(root) {
    marks.forEach((a) => a.remove());
    marks = [];
    if (markIO) markIO.disconnect();
    const RN = window.RoughNotation;
    if (!RN) return;
    const animate = FIRST_TODAY && !REDUCED;
    markIO = animate && "IntersectionObserver" in window ? new IntersectionObserver((entries) => entries.forEach((e) => {
      if (!e.isIntersecting) return;
      markIO.unobserve(e.target);
      (e.target._anns || []).forEach((a) => a.show());
    }), { threshold: 1, rootMargin: "0px 0px -12% 0px" }) : null;
    root.querySelectorAll(".section[id^=s]").forEach((sec) => {
      const els = [...sec.querySelectorAll("[data-mark]")];
      if (!els.length) return;
      const anns = els.map((el) => RN.annotate(el, {
        type: el.dataset.mark, color: "#F2D98A", strokeWidth: 2, animationDuration: 700,
        animate: !!markIO, padding: el.dataset.mark === "circle" ? [2, 6] : 1, iterations: 1,
      }));
      sec._anns = anns;
      marks.push(...anns);
      const anchor = els[0];
      anchor._anns = anns;
      if (markIO) markIO.observe(anchor); else anns.forEach((a) => a.show());
    });
  }
  // after a layout change, put the marks back where their words are, without drawing them again
  function settleMarks(sec) {
    (sec._anns || []).forEach((a) => { if (a.isShowing()) { a.hide(); a.animate = false; a.show(); } });
  }
  function toggleNote(btn) {
    const note = document.getElementById(btn.dataset.note);
    if (!note) return;
    const open = note.hidden;
    note.hidden = !open;
    btn.setAttribute("aria-expanded", String(open));
    btn.textContent = open ? "상세 설명 닫기" : "상세 설명 보기";
    const sec = btn.closest(".section");
    sec.classList.toggle("note-open", open);
    requestAnimationFrame(() => settleMarks(sec));
  }



  const baseChartOptions = (LW, extra) => Object.assign({
    autoSize: true,
    localization: { priceFormatter: (v) => fmt(v), locale: "ko-KR" },
    layout: { background: { color: "transparent" }, textColor: "#8A8A8A", fontSize: 11, fontFamily: getComputedStyle(document.documentElement).fontFamily },
    grid: { vertLines: { visible: false }, horzLines: { color: "rgba(255,255,255,0.06)" } },
    rightPriceScale: { borderVisible: false, minimumWidth: 72 },
    timeScale: { borderVisible: false, timeVisible: true, secondsVisible: false },
    crosshair: { mode: LW.CrosshairMode.Normal },
    handleScroll: { vertTouchDrag: false },
  }, extra || {});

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
        candles.createPriceLine({ price: lv.entry, color: "#BDBDBD", lineWidth: 1, lineStyle: 0, title: "진입" });
        candles.createPriceLine({ price: lv.stop, color: "#e0453a", lineWidth: 1, lineStyle: 2, title: "손절" });
        candles.createPriceLine({ price: lv.target, color: "#1f9d55", lineWidth: 2, lineStyle: 0, title: "익절 " + lv.target_names });
      } else if (lv.range_hi !== undefined && tr.stage === "sideways") {
        candles.createPriceLine({ price: lv.range_hi, color: "#D9B44A", lineWidth: 1, lineStyle: 2, title: "횡보 상단" });
        candles.createPriceLine({ price: lv.range_lo, color: "#D9B44A", lineWidth: 1, lineStyle: 2, title: "횡보 하단" });
      }
      marks.sort((a, z) => a.time - z.time);
      candles.setMarkers(marks);
    }

    // RSI pane: fixed 0..100 with 30 / 50 / 70 guides
    const rsiData = bars.filter((x) => x.rsi !== null).map((x) => ({ time: t(x), value: x.rsi }));
    const rsiS = rsiC.addLineSeries({
      color: "#CFCFCF", lineWidth: 1.5, priceLineVisible: false, lastValueVisible: true,
      autoscaleInfoProvider: () => ({ priceRange: { minValue: 0, maxValue: 100 } }),
    });
    rsiS.setData(rsiData);
    [[summary.div.bear_min, "과매수"], [summary.div.bull_max, "과매도"]].forEach(([v, title]) =>
      rsiS.createPriceLine({ price: v, color: "rgba(255,255,255,0.32)", lineWidth: 1, lineStyle: 2, axisLabelVisible: false, title }));
    rsiS.createPriceLine({ price: 50, color: "rgba(255,255,255,0.10)", lineWidth: 1, lineStyle: 0, axisLabelVisible: false });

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
    0: { fill: ["rgba(255,255,255,0.06)", "rgba(255,255,255,0.06)"], bd: "rgba(255,255,255,0.30)", name: "횡보" },
    1: { fill: ["rgba(52,199,89,0.10)", "rgba(52,199,89,0.32)"], bd: "rgba(31,157,85,0.75)", name: "상승 추세" },
    "-1": { fill: ["rgba(255,59,48,0.08)", "rgba(255,59,48,0.28)"], bd: "rgba(224,69,58,0.75)", name: "하락 추세" },
  };
  function drawStructChart(d) {
    if (structChart) { structChart.remove(); structChart = null; }
    const el = document.getElementById("structchart");
    if (!el || !window.LightweightCharts || !d.struct4h) return;
    const LW = window.LightweightCharts;
    const pts = (d.line4h || []).map(([t, c]) => ({ time: t + KST, value: c }));
    structChart = LW.createChart(el, baseChartOptions(LW, {
      layout: { background: { color: "transparent" }, textColor: "#8A8A8A", fontSize: 11, fontFamily: getComputedStyle(document.documentElement).fontFamily },
      grid: { vertLines: { visible: false }, horzLines: { color: "rgba(255,255,255,0.05)" } },
    }));
    structChart.applyOptions({ layout: { attributionLogo: false } });
    const line = structChart.addLineSeries({ color: "#F2F2F2", lineWidth: 2, priceLineVisible: false, lastValueVisible: true });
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


  // ---------- 6b. where the price is now among the 4H / daily / weekly moving averages ----------
  const TF_LINE = { "4h": { color: "#4A90E2", width: 1.5 }, "1d": { color: "#E8743B", width: 2 }, "1w": { color: "#B07CE0", width: 2.5 } };
  const POS_EACH_SIDE = 4;
  let posChart = null;
  // every MA the engine reports (current values), nearest first on each side of the price
  function posLevels(d) {
    const all = [];
    ["4h", "1d", "1w"].forEach((tf) => Object.entries(d.timeframes[tf]?.mas || {}).forEach(([n, v]) => {
      if (v !== null && v !== undefined) all.push({ tf, n: +n, value: v, name: `${TF_KO[tf]} ${n}선`, pct: (v / d.price - 1) * 100 });
    }));
    return {
      above: all.filter((x) => x.value >= d.price).sort((a, b) => a.value - b.value).slice(0, POS_EACH_SIDE),
      below: all.filter((x) => x.value < d.price).sort((a, b) => b.value - a.value).slice(0, POS_EACH_SIDE),
    };
  }
  // spread labels apart so none overlap, keeping each as close to its own line as possible
  function spread(items, h, top, bottom) {
    items.sort((a, b) => a.y - b.y);
    items.forEach((it, k) => { it.ly = Math.max(it.y - h / 2, k ? items[k - 1].ly + h : top); });
    for (let k = items.length - 1; k >= 0; k--) {
      const lim = k === items.length - 1 ? bottom - h : items[k + 1].ly - h;
      if (items[k].ly > lim) items[k].ly = lim;
    }
    items.forEach((it, k) => { if (k && it.ly < items[k - 1].ly + h) it.ly = items[k - 1].ly + h; });
    return items;
  }
  function drawPosChart(d) {
    if (posChart) { posChart.remove(); posChart = null; }
    const el = document.getElementById("poschart");
    if (!el || !window.LightweightCharts) return;
    const LW = window.LightweightCharts;
    const bars = (d.line4h || []).map(([t, c]) => ({ t, c }));
    const narrow = el.clientWidth < 520;            // phone: shorter labels, fewer lines, fewer bars
    const each = narrow ? 3 : POS_EACH_SIDE;
    const { above, below } = posLevels(d);
    const lv = [...above.slice(0, each), ...below.slice(0, each)];
    const LABEL_W = narrow ? 92 : 150, GAP = 26;   // label column + elbow, kept clear of the price line
    const nBars = narrow ? 120 : PLAN_BARS;
    posChart = LW.createChart(el, baseChartOptions(LW, {
      grid: { vertLines: { visible: false }, horzLines: { color: "rgba(255,255,255,0.05)" } },
      rightPriceScale: { borderVisible: false, minimumWidth: 72, scaleMargins: { top: 0.06, bottom: 0.06 } },
    }));
    posChart.applyOptions({ layout: { attributionLogo: false } });
    const values = lv.map((x) => x.value);
    const line = posChart.addLineSeries({
      color: "#F2F2F2", lineWidth: 2, priceLineVisible: false, lastValueVisible: true, crosshairMarkerVisible: true,
      autoscaleInfoProvider: (orig) => {
        const r = orig();
        if (!r || !values.length) return r;
        r.priceRange.minValue = Math.min(r.priceRange.minValue, ...values);
        r.priceRange.maxValue = Math.max(r.priceRange.maxValue, ...values);
        return r;
      },
    });
    line.setData(bars.map((b) => ({ time: b.t + KST, value: b.c })));
    lv.forEach((x) => line.createPriceLine({ price: x.value, color: TF_LINE[x.tf].color, lineWidth: TF_LINE[x.tf].width, lineStyle: 0, axisLabelVisible: false, title: "" }));

    // labels in a column at the right of the plot, joined to their line by a short elbow
    const layer = document.createElement("div");
    layer.className = "pos-layer";
    el.appendChild(layer);
    const LH = 22;
    const paint = () => {
      if (!posChart) return;
      const plotW = el.clientWidth - posChart.priceScale("right").width();
      const H = el.clientHeight - 26;
      const items = [{ now: true, y: line.priceToCoordinate(d.price), text: `지금 ${fmt(d.price)}` },
        ...lv.map((x) => ({ x, y: line.priceToCoordinate(x.value), text: narrow ? x.name.replace("4시간봉", "4시간") : `${x.name} ${fmt(x.value)}` }))]
        .filter((it) => it.y !== null && it.y >= -2 && it.y <= H + 2);
      spread(items, LH, 2, H);
      const colX = plotW - 4, left = colX - LABEL_W;
      const svg = items.map((it) => {
        const c = it.now ? "#F2F2F2" : TF_LINE[it.x.tf].color;
        const cy = it.ly + LH / 2;
        return `<polyline points="${left - GAP},${it.y} ${left - GAP / 2},${it.y} ${left},${cy}" fill="none" stroke="${c}" stroke-width="1.25"/>`;
      }).join("");
      layer.innerHTML = `<svg width="${plotW}" height="${H}">${svg}</svg>` + items.map((it) => {
        const c = it.now ? "#F2F2F2" : TF_LINE[it.x.tf].color;
        return `<b class="${it.now ? "now" : ""}" style="top:${it.ly}px;left:${left}px;width:${LABEL_W}px;color:${c};border-color:${c}">${esc(it.text)}</b>`;
      }).join("");
    };
    // last bar ends where the label column begins
    const setView = () => {
      const plotW = el.clientWidth - posChart.priceScale("right").width();
      const room = Math.max(40, plotW - LABEL_W - GAP - 8);
      const n = Math.min(bars.length, nBars);
      posChart.timeScale().setVisibleLogicalRange({ from: bars.length - n, to: bars.length - 1 + (n * (plotW - room)) / room });
    };
    requestAnimationFrame(setView);
    posChart.timeScale().subscribeVisibleLogicalRangeChange(() => requestAnimationFrame(paint));
    new ResizeObserver(() => requestAnimationFrame(paint)).observe(el);
    requestAnimationFrame(paint);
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

    pc.addLineSeries({ color: "#F2F2F2", lineWidth: 1.5, priceLineVisible: false, lastValueVisible: true })
      .setData(lt.mvrv.map(([t, p]) => ({ time: t, value: p })));
    const hold = (i) => lt.holders.filter((r) => r[i] !== null).map((r) => ({ time: r[0], value: r[i] }));
    pc.addLineSeries({ color: LT_COLOR.lth, lineWidth: 2.25, priceLineVisible: false, lastValueVisible: true, title: "장기 평단" }).setData(hold(1));
    pc.addLineSeries({ color: LT_COLOR.sth, lineWidth: 2, priceLineVisible: false, lastValueVisible: true, title: "단기 평단" }).setData(hold(2));
    const [ZT, ZB] = summary.lt_zone || [5, 20];
    [[ZT, "모아가기 시작선"], [ZB, "구간 바닥"]].forEach(([pct, name]) => pc.addLineSeries({ color: LT_COLOR.accum, lineWidth: 2, lineStyle: 2, priceLineVisible: false, lastValueVisible: true, title: name })
      .setData(lt.holders.filter((r) => r[1] !== null).map((r) => ({ time: r[0], value: r[1] * (1 - pct / 100) }))));

    // MVRV Z keeps one point per day (blank where not yet computable) so both panes share bar indices
    const zs = zc.addLineSeries({ color: "#CFCFCF", lineWidth: 1.5, priceLineVisible: false, lastValueVisible: true });
    zs.setData(lt.mvrv.map(([t, , z]) => (z === null ? { time: t } : { time: t, value: z })));
    zs.createPriceLine({ price: 0, color: "rgba(255,255,255,0.35)", lineWidth: 1, lineStyle: 2, axisLabelVisible: true, title: "저평가 기준" });
    zs.createPriceLine({ price: 3, color: "rgba(255,255,255,0.35)", lineWidth: 1, lineStyle: 2, axisLabelVisible: true, title: "과열 기준" });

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

  // ---------- rules box ----------
  function rulesBody() {
    return (summary.rules || [])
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
      <p>판정은 정해진 규칙과 숫자로만 만들어지며 투자 권유가 아닙니다.</p>
      <p>설명 글꼴: 네이버 클로바 나눔손글씨 미래나무</p>`;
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
      const nb = e.target.closest("[data-note]");
      if (nb) { toggleNote(nb); return; }
      const a = e.target.closest("[data-jump]");
      if (!a) return;
      e.preventDefault();
      document.getElementById(a.dataset.jump)?.scrollIntoView({ behavior: "smooth" });
    });
    show();
  }

  // ---------- long dashes in engine sentences -> commas, on screen only (data unchanged) ----------
  function undash(root) {
    const w = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
    for (let n = w.nextNode(); n; n = w.nextNode()) {
      if (n.nodeValue.includes("—")) n.nodeValue = n.nodeValue.replace(/\s*—\s*/g, ", ");
    }
  }
  new MutationObserver((ms) => ms.forEach((m) => m.addedNodes.forEach((n) => {
    if (n.nodeType === 1) undash(n);
    else if (n.nodeType === 3 && n.nodeValue.includes("—")) n.nodeValue = n.nodeValue.replace(/\s*—\s*/g, ", ");
  }))).observe(document.body, { childList: true, subtree: true });

  init();
})();
