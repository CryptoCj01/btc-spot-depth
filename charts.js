/* BTC 现货挂单分布 · 前端（纯 SVG，无依赖）。数据来自 data/live.json、data/index.json、data/slot/*.json */
(function () {
  'use strict';
  const EX = {
    Binance: { color: '#f0b90b' }, OKX: { color: '#2f7cf6' }, Bybit: { color: '#f68a1e' },
    Upbit: { color: '#1e9e7a' }, Coinbase: { color: '#2b6fe3' }, Kraken: { color: '#8a5cf6' }
  };
  const state = { liveRange: 0.01, slotRange: 0.03, histN: 144, slotEx: null, hidden: new Set() };
  const BID = '#2ecc8f', ASK = '#ff5c6c', REF = '#f5b942', MUTED = '#8a97a5', GRID = '#263039';
  let live = null, index = null, slot = null, lastSlotId = null;

  // ------------------------------------------------------------ utils
  const $ = (id) => document.getElementById(id);
  const fmtW = (usd) => { // 万 / 亿
    if (usd == null) return '—';
    if (Math.abs(usd) >= 1e8) return (usd / 1e8).toFixed(2) + '亿';
    return Math.round(usd / 1e4).toLocaleString() + '万';
  };
  const fmtP = (p) => p == null ? '—' : Number(p).toLocaleString(undefined, { maximumFractionDigits: 0 });
  const fmtD = (d) => d == null ? '—' : (d >= 0 ? '+' : '−') + fmtW(Math.abs(d)).replace('$', '');
  const svgEl = (tag, attrs, parent) => {
    const e = document.createElementNS('http://www.w3.org/2000/svg', tag);
    for (const k in attrs) if (attrs[k] != null) e.setAttribute(k, attrs[k]);
    if (parent) parent.appendChild(e);
    return e;
  };
  const text = (parent, x, y, s, attrs) => { const t = svgEl('text', Object.assign({ x, y, fill: MUTED, 'font-size': 11 }, attrs || {}), parent); t.textContent = s; return t; };
  const bust = () => '?t=' + Date.now();   // GitHub Pages CDN 有缓存，易变文件带时间戳
  async function getJSON(url) { const r = await fetch(url + bust(), { cache: 'no-store' }); if (!r.ok) throw new Error(url + ' ' + r.status); return r.json(); }
  const clear = (el) => { while (el.firstChild) el.removeChild(el.firstChild); };
  const setup = (el) => {
    clear(el);
    const W = el.clientWidth || 900, H = el.clientHeight || 260;
    const svg = svgEl('svg', { viewBox: `0 0 ${W} ${H}`, preserveAspectRatio: 'none' }, el);
    return { svg, W, H };
  };

  // ------------------------------------------------------------ 深度梯（通用）
  // rows: [lo, w, bid, ask]；exRows: {name: rows}（可选，按所堆叠）；deltas: {(lo,w):[db,da]}（可选）
  function depthChart(el, ref, rows, exRows, deltas, range, opts) {
    opts = opts || {};
    const { svg, W, H } = setup(el);
    const pad = { l: 8, r: 56, t: 10, b: 22 };
    const span = range === 'auto' ? null : ref * range;
    let lo, hi;
    if (span) { lo = ref - span; hi = ref + span; } else {
      const vis = rows.filter(r => r[2] || r[3]); lo = Math.min(ref, ...vis.map(r => r[0])); hi = Math.max(ref, ...vis.map(r => r[0] + r[1]));
    }
    const x = (p) => pad.l + (p - lo) / (hi - lo) * (W - pad.l - pad.r);
    const base = opts.delta ? H * 0.62 : H / 2;          // 有增减行时把基线抬高
    const half = opts.delta ? H * 0.34 : H / 2 - pad.t - pad.b / 2;
    const inRange = (r) => r[0] + r[1] > lo && r[0] < hi;
    // 每桶堆叠值（按所），过滤隐藏的所
    const stack = {}; // key -> {bid: [names], ask: [...]}
    const push = (key, side, name, v) => { const s = stack[key] || (stack[key] = { bid: [], ask: [] }); s[side].push([name, v]); };
    if (exRows) {
      for (const name in exRows) { if (state.hidden.has(name)) continue; for (const r of exRows[name]) if (inRange(r) && (r[2] || r[3])) push(r[0] + '_' + r[1], r[2] ? 'bid' : 'ask', name, r[2] || r[3]); }
    } else {
      for (const r of rows) if (inRange(r) && (r[2] || r[3])) push(r[0] + '_' + r[1], r[2] ? 'bid' : 'ask', 'all', r[2] || r[3]);
    }
    let yMax = 0;
    for (const k in stack) for (const side of ['bid', 'ask']) yMax = Math.max(yMax, stack[k][side].reduce((a, b) => a + b[1], 0));
    if (opts.delta) { let dMax = 0; for (const k in deltas) dMax = Math.max(dMax, Math.abs(deltas[k][0] || 0), Math.abs(deltas[k][1] || 0)); yMax = Math.max(yMax, dMax * 1.2); }
    const y = (v) => v / yMax * half;
    // 网格 / 轴
    for (let i = 0; i <= 4; i++) {
      const yy = base - half * i / 2, v = yMax * i / 2;
      svgEl('line', { x1: pad.l, x2: W - pad.r, y1: yy, y2: yy, stroke: GRID, 'stroke-width': 0.6 }, svg);
      text(svg, W - pad.r + 4, yy + 4, '$' + fmtW(v).replace('$', ''));
      if (i > 0) { svgEl('line', { x1: pad.l, x2: W - pad.r, y1: base + half * i / 2, y2: base + half * i / 2, stroke: GRID, 'stroke-width': 0.4, 'stroke-dasharray': '2,4' }, svg); text(svg, W - pad.r + 4, base + half * i / 2 + 4, '$' + fmtW(yMax * i / 2).replace('$', ''), { 'fill': '#5a6673' }); }
    }
    svgEl('line', { x1: pad.l, x2: W - pad.r, y1: base, y2: base, stroke: '#3b4653', 'stroke-width': 1 }, svg);
    // 价格刻度
    const ticks = 8;
    for (let i = 0; i <= ticks; i++) {
      const p = lo + (hi - lo) * i / ticks;
      text(svg, x(p) - (i === ticks ? 44 : 0), H - 6, fmtP(p), { 'text-anchor': i === 0 ? 'start' : i === ticks ? 'end' : 'middle' });
    }
    // 柱：按桶堆叠
    const bw = Math.max(1.5, Math.min(60, (W - pad.l - pad.r) / (hi - lo) * 20 - 1));
    for (const k in stack) {
      const [loS, wS] = k.split('_'); const loP = +loS, wP = +wS;
      const xc = x(loP + wP / 2);
      for (const side of ['bid', 'ask']) {
        const items = stack[k][side]; if (!items.length) continue;
        let acc = 0;
        for (const [name, v] of items) {
          const h = y(v) - acc; if (h <= 0) continue;
          const yy = side === 'ask' ? base - acc - h : base + acc;
          const color = exRows ? EX[name].color : (side === 'ask' ? ASK : BID);
          const r = svgEl('rect', { x: xc - bw / 2, y: yy, width: bw, height: Math.max(0.5, h), fill: color, opacity: exRows ? 0.85 : 0.9 }, svg);
          const t = svgEl('title', {}, r);
          t.textContent = `${fmtP(loP)}–${fmtP(loP + wP)}  ${side === 'ask' ? '卖' : '买'} $${fmtW(v)}${exRows ? ' · ' + name : ''}`;
          acc += y(v);
        }
      }
    }
    // 中线
    svgEl('line', { x1: x(ref), x2: x(ref), y1: pad.t, y2: base + half, stroke: REF, 'stroke-width': 1.2, 'stroke-dasharray': '4,3' }, svg);
    text(svg, x(ref) + 4, pad.t + 10, fmtP(ref), { fill: REF, 'font-weight': 600 });
    // 增减行
    if (opts.delta) {
      const dy = H - pad.b, dh = H * 0.30;
      svgEl('line', { x1: pad.l, x2: W - pad.r, y1: dy - dh / 2, y2: dy - dh / 2, stroke: GRID, 'stroke-width': 0.6 }, svg);
      for (const k in deltas) {
        const [loS, wS] = k.split('_'); const loP = +loS, wP = +wS; if (loP + wP < lo || loP > hi) continue;
        const xc = x(loP + wP / 2);
        const [db, da] = deltas[k];
        const scale = (dh / 2) / (yMax / 1.2);
        if (db) svgEl('rect', { x: xc - bw / 2, y: dy - dh / 2 - Math.max(1, db * scale), width: bw / 2, height: Math.max(1, Math.abs(db) * scale), fill: BID, opacity: 0.8 }, svg);
        if (da) svgEl('rect', { x: xc, y: dy - dh / 2 - Math.max(1, da * scale), width: bw / 2, height: Math.max(1, Math.abs(da) * scale), fill: ASK, opacity: 0.8 }, svg);
      }
      text(svg, pad.l + 2, dy - dh / 2 - 3, 'Δ 相对上一时段', { 'font-size': 10 });
    }
  }

  // ------------------------------------------------------------ 实时
  function renderLive() {
    if (!live) return;
    $('lv-time').textContent = live.time;
    $('lv-ref').textContent = fmtP(live.ref_price);
    $('lv-str').textContent = live.strength == null ? '—' : live.strength.toFixed(1);
    $('lv-str').style.color = live.strength == null ? '' : live.strength >= 50 ? BID : ASK;
    const ok = Object.values(live.exchanges);
    const tb = ok.reduce((a, e) => a + e.bid_n1, 0), ta = ok.reduce((a, e) => a + e.ask_n1, 0);
    $('lv-notional').textContent = `$${fmtW(tb)} / $${fmtW(ta)}`;
    const chips = $('ex-chips'); clear(chips);
    for (const name in EX) {
      const c = document.createElement('span'); c.className = 'chip ' + (live.exchanges[name] ? 'on' : 'off');
      const e = live.exchanges[name];
      c.innerHTML = `<i style="background:${EX[name].color}"></i>${name}`;
      c.title = e ? `${fmtP(e.mid)} · ${e.levels} 档 · ±1% 买 $${fmtW(e.bid_n1)} / 卖 $${fmtW(e.ask_n1)} · 可见 ${(e.mid / e.lo - 1) * 100 - 100 > 0 ? '' : ''}下${((e.mid / e.lo - 1) * 100).toFixed(1)}% 上${((e.hi / e.mid - 1) * 100).toFixed(1)}% · ${e.ms}ms`
                   : ('缺测：' + (live.errors[name] || '无数据'));
      chips.appendChild(c);
    }
    depthChart($('live-chart'), live.ref_price, live.bins, live.ex_bins, null, state.liveRange);
    const lg = $('live-legend'); clear(lg);
    for (const name in EX) {
      if (!live.ex_bins || !live.ex_bins[name]) continue;
      const s = document.createElement('span'); s.className = state.hidden.has(name) ? 'off' : '';
      s.innerHTML = `<i style="background:${EX[name].color}"></i>${name} $${fmtW(live.exchanges[name].bid_n1)} / $${fmtW(live.exchanges[name].ask_n1)}`;
      s.onclick = () => { state.hidden.has(name) ? state.hidden.delete(name) : state.hidden.add(name); renderLive(); };
      lg.appendChild(s);
    }
  }

  // ------------------------------------------------------------ 时间线
  function renderHist() {
    const { svg, W, H } = setup($('hist-chart'));
    const pad = { l: 8, r: 56, t: 10, b: 22 };
    const slots = (index ? index.slots : []).filter(s => s.strength != null).slice(-state.histN);
    if (slots.length < 2) { text(svg, W / 2 - 60, H / 2, '等待时段数据（每 10 分钟一个点）', { fill: MUTED }); return; }
    const x = (i) => pad.l + i / (slots.length - 1) * (W - pad.l - pad.r);
    const yS = (v) => pad.t + (100 - v) / 100 * (H - pad.t - pad.b);
    let pMin = Math.min(...slots.map(s => s.ref)), pMax = Math.max(...slots.map(s => s.ref)); const pd = Math.max(1, (pMax - pMin) * 0.1); pMin -= pd; pMax += pd;
    const yP = (v) => pad.t + (pMax - v) / (pMax - pMin) * (H - pad.t - pad.b);
    for (const v of [0, 25, 50, 75, 100]) { svgEl('line', { x1: pad.l, x2: W - pad.r, y1: yS(v), y2: yS(v), stroke: v === 50 ? '#3b4653' : GRID, 'stroke-width': v === 50 ? 1 : 0.6, 'stroke-dasharray': v === 50 ? '' : '2,4' }, svg); text(svg, pad.l + 2, yS(v) - 2, String(v), { fill: v === 50 ? MUTED : '#5a6673' }); }
    text(svg, W - pad.r + 4, pad.t + 8, fmtP(pMax), { fill: REF }); text(svg, W - pad.r + 4, H - pad.b, fmtP(pMin), { fill: REF });
    // 强弱指数
    svgEl('polyline', { points: slots.map((s, i) => x(i) + ',' + yS(s.strength)).join(' '), fill: 'none', stroke: BID, 'stroke-width': 1.6 }, svg);
    // 参考价
    svgEl('polyline', { points: slots.map((s, i) => x(i) + ',' + yP(s.ref)).join(' '), fill: 'none', stroke: REF, 'stroke-width': 1.2, 'stroke-dasharray': '3,3' }, svg);
    // 时间刻度
    const step = Math.max(1, Math.floor(slots.length / 6));
    for (let i = 0; i < slots.length; i += step) text(svg, x(i), H - 6, slots[i].start.slice(5), { 'text-anchor': 'middle' });
    text(svg, W - pad.r - 10, pad.t + 8, '强弱指数', { fill: BID, 'text-anchor': 'end' });
  }

  // ------------------------------------------------------------ 最新时段
  function renderSlotControls() {
    const c = $('slot-ex'); clear(c);
    const mk = (label, key) => { const b = document.createElement('button'); b.textContent = label; b.className = state.slotEx === key ? 'on' : ''; b.onclick = () => { state.slotEx = key; renderSlot(); renderSlotControls(); }; c.appendChild(b); };
    mk('六所合并', null);
    if (slot) for (const name in slot.exchanges) if (!slot.exchanges[name].missing) mk(name, name);
  }
  function renderSlot() {
    const el = $('slot-chart');
    if (!slot) { const { svg, W, H } = setup(el); text(svg, W / 2 - 80, H / 2, '等待第一个 10 分钟均值（启动后下一个整 10 分钟）', { fill: MUTED }); return; }
    $('slot-title').firstChild.textContent = `最新时段 ${slot.start.slice(5)} – ${slot.end.slice(11)} `;
    if (state.slotEx) {
      const e = slot.exchanges[state.slotEx];
      depthChart(el, e.mid_mean, e.bins, null, null, state.slotRange);
    } else {
      const deltas = {}; for (const b of slot.bins) if (b.length > 6 && b[6] != null && b[7] != null) deltas[b[0] + '_' + b[1]] = [b[6], b[7]];
      depthChart(el, slot.ref_price, slot.bins, null, deltas, state.slotRange, { delta: true });
    }
    // 墙：完整桶优先，再按金额；只看 ±3% 内
    const fill = (tb, side) => {
      const idx = side === 'bid' ? 2 : 3, didx = side === 'bid' ? 6 : 7;
      const span = slot.ref_price * 0.03;
      const rows = slot.bins.filter(b => b[idx] > 0 && Math.abs(b[0] - slot.ref_price) <= span).sort((a, b) => (a[5] - b[5]) || (b[idx] - a[idx])).slice(0, 6);
      const body = tb.querySelector('tbody'); clear(body);
      for (const r of rows) {
        const tr = document.createElement('tr');
        tr.innerHTML = `<td>${fmtP(r[0])}${r[5] ? '<span class="partial">＊</span>' : ''}</td><td>$${fmtW(r[idx])}</td><td class="${r[didx] >= 0 ? 'pos' : 'neg'}">${r[didx] == null ? '—' : (r[didx] >= 0 ? '+' : '−') + fmtW(Math.abs(r[didx]))}</td><td>${r[4]}</td>`;
        body.appendChild(tr);
      }
    };
    fill($('walls-bid'), 'bid'); fill($('walls-ask'), 'ask');
  }

  // ------------------------------------------------------------ 调度
  async function loadLive() { try { live = await getJSON('data/live.json'); renderLive(); } catch (e) { $('lv-time').textContent = '读取失败：' + e.message; } }
  async function loadSlots() {
    try { index = await getJSON('data/index.json'); } catch (e) { return; }
    renderHist();
    const last = index.slots[index.slots.length - 1];
    if (last && last.slot !== lastSlotId) { lastSlotId = last.slot; slot = await getJSON('data/slot/' + last.slot + '.json'); renderSlot(); renderSlotControls(); }
  }
  function bindControls() {
    $('live-range').querySelectorAll('button').forEach(b => b.onclick = () => { $('live-range').querySelectorAll('button').forEach(x => x.classList.remove('on')); b.classList.add('on'); state.liveRange = b.dataset.r === 'auto' ? 'auto' : +b.dataset.r; renderLive(); });
    $('hist-range').querySelectorAll('button').forEach(b => b.onclick = () => { $('hist-range').querySelectorAll('button').forEach(x => x.classList.remove('on')); b.classList.add('on'); state.histN = +b.dataset.n; renderHist(); });
    $('slot-range').querySelectorAll('button').forEach(b => b.onclick = () => { $('slot-range').querySelectorAll('button').forEach(x => x.classList.remove('on')); b.classList.add('on'); state.slotRange = b.dataset.r === 'auto' ? 'auto' : +b.dataset.r; renderSlot(); });
  }
  bindControls();
  loadLive(); loadSlots();
  setInterval(loadLive, 15000); setInterval(loadSlots, 60000);
  window.addEventListener('resize', () => { renderLive(); renderHist(); renderSlot(); });
})();
