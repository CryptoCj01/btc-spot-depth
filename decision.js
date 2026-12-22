/* BTC 决策面板前端：读取 data/decision.json；计算器与 calc.py 同公式（逆势合约） */
(function () {
  'use strict';
  const $ = (id) => document.getElementById(id);
  const BID = '#2ecc8f', ASK = '#ff5c6c', REF = '#f5b942', MUTED = '#8a97a5';
  const fmt = (v, d) => v == null ? '—' : Number(v).toLocaleString(undefined, { maximumFractionDigits: d == null ? 0 : d });
  const pct = (v, d) => v == null ? '—' : (v >= 0 ? '+' : '−') + Math.abs(v).toFixed(d == null ? 1 : d) + '%';
  const bust = () => '?t=' + Date.now();
  let D = null;

  // ------------------------------------------------------------ 渲染
  function chip(label, value, cls, note) {
    return `<div class="chip2 ${cls || ''}"><div class="l">${label}</div><div class="v">${value}${note ? `<span class="n">${note}</span>` : ''}</div></div>`;
  }
  function renderHeader() {
    $('d-time').textContent = D.time; $('d-px').textContent = fmt(D.price); $('d-okx').textContent = fmt(D.okx_swap);
    $('d-conflict').textContent = D.conflict ? '是（混乱态）' : '否'; $('d-conflict').style.color = D.conflict ? ASK : BID;
    $('verdict').textContent = '结论：' + D.verdict;
    const ev = $('events'); ev.innerHTML = D.events && D.events.length ? '⚠️ 自 ' + (D.prev_time || '上次') + ' 翻转：' + D.events.map(e => `<span>${e}</span>`).join('') : '';
  }
  function renderWyckoff() {
    const w = D.wyckoff; if (!w || !w.phase) return;
    const col = w.phase.includes("弹簧") || w.phase.includes("D") ? BID : w.phase.includes("破位") || w.phase.includes("无效") ? ASK : REF;
    $('wyckoff').innerHTML = `Wyckoff 背景（日线收盘判定）：<b style="color:${col}">${w.phase}</b> · 箱体 ${fmt(w.support)} – ${fmt(w.resistance)}（SC ${w.sc_date} ${fmt(w.sc_price)} → AR ${w.ar_date} ${fmt(w.ar_price)} → ST ${w.st_date} ${fmt(w.st_price)}）→ 4H 许可：<b style="color:${col}">${w.license}</b>${w.note ? `<span class="muted"> · ${w.note}</span>` : ''}`;
  }

  function renderChips() {
    const d = D.daily, f = D.funding, E = D.edges;
    const al = E.alignment[d.alignment] || {}, mc = E.macd[d.macd] || {};
    const cls = (v) => v >= 50 ? 'good' : 'bad';
    $('chips').innerHTML = [
      chip('均线排列（已收）', d.alignment, d.alignment === '多头排列' ? 'good' : d.alignment === '空头排列' ? 'bad' : '', `20日 ${pct(al.ret20)} / 涨${al.p_up}%（3y ${pct(al.ret20_3y)}）`),
      chip('均线排列（预收）', d.alignment_provisional, d.alignment_provisional === '多头排列' ? 'good' : d.alignment_provisional === '空头排列' ? 'bad' : '', '含今价'),
      chip('MACD', d.macd, d.macd === 'DIF>DEA' ? 'good' : 'bad', `20日 ${pct(mc.ret20)} / 涨${mc.p_up}%（3y ${pct(mc.ret20_3y)}）`),
      chip('RSI14', fmt(d.rsi, 1), d.oversold_active ? 'warn' : '', d.oversold_active ? `超卖下穿后 10 日内：见低点 ${E.rsi_oversold.hit10}% vs 基线 ${E.rsi_oversold.base10}%` : '10 日内无超卖下穿'),
      chip('费率 7 日均值', f.mean7_pct.toFixed(3) + '%/8h', f.le0 ? 'good' : '', `${f.pct}% 分位${f.le0 ? ' · ≤0：7日 ' + pct(E.funding_le0.ret7) + ' vs 基线 ' + pct(E.funding_le0.base7) : ''}`)
    ].join('');
    const rows = [['MA5', d.ma5], ['MA10', d.ma10], ['MA20', d.ma20], ['MA60', d.ma60], ['MA83', d.ma83]];
    $('ma-table').querySelector('tbody').innerHTML = rows.map(([k, v]) => `<tr><td>${k}</td><td>${fmt(v)}</td><td>${fmt(d.ma_provisional[k.toLowerCase()])}</td><td class="${D.price >= v ? 'pos' : 'neg'}">${pct((D.price / v - 1) * 100)}</td></tr>`).join('');
    $('fund-table').innerHTML = `<tr><th>最近日收</th><td>${fmt(d.close_last)}（${d.date_last}）</td></tr><tr><th>20 日高 / 低</th><td>${fmt(d.high20)} / ${fmt(d.low20)}</td></tr><tr><th>DIF / DEA</th><td>${fmt(d.dif)} / ${fmt(d.dea)}</td></tr><tr><th>费率最新</th><td>${f.last_pct}%</td></tr>`;
  }
  function renderLevels() {
    const s = D.structure, r = D.rules, px = D.price, d = D.daily;
    const L = [];
    const add = (p, label, cls) => { if (p && !L.some(x => Math.abs(x.p - p) < 0.5)) L.push({ p, label, cls }); };
    add(r.A.entry && r.A.status === '已触发' ? r.A.confirm_level : s.lower_high, '最近确认的 4H 摆动高点（规则 A 触发线）', 'pivot');
    (r.A.resist_above || []).forEach(p => add(p, '上方摆动高点 / 下跌段起点', 'res'));
    add(r.C.zoneE_hi, 'E 区上沿（空单止损基准）', 'res'); add(r.C.zoneE_lo, 'E 区下沿（空单区间）', 'res');
    add(d.ma20, '日线 MA20', 'res'); add(d.ma83, '日线 MA83', 'res');
    add(s.ema50_4h, '4H EMA50（规则 A 失效线）', 'pivot');
    add(r.A.entry, '规则 A 入场（回踩）', 'sup'); add(r.A.stop, '规则 A 止损', 'stop'); add(s.ema20_4h, '4H EMA20', 'sup');
    add(s.last_low && s.last_low[2], '最近 4H 摆动低点', 'sup'); add(r.C.target, '下跌段低点（空单目标）', 'sup');
    if (s.big_leg) add(s.big_leg.lo, '大段低点 ' + s.big_leg.lo_date.slice(0, 5), 'sup');
    L.sort((a, b) => b.p - a.p);
    $('levels').querySelector('tbody').innerHTML = L.map(x => `<tr><td class="${x.cls}">${x.label}</td><td>${fmt(x.p)}</td><td class="${px >= x.p ? 'pos' : 'neg'}">${pct((px / x.p - 1) * 100)}</td><td class="muted">${x.cls === 'res' ? '阻力' : x.cls === 'sup' ? '支撑' : x.cls === 'stop' ? '止损' : '枢轴'}</td></tr>`).join('');
  }
  function ruleCard(R, body) {
    const st = R.status || ''; const cls = st.startsWith('已触发') || st.startsWith('在 E') ? 'on' : st.startsWith('失效') ? 'off' : '';
    return `<div class="rule ${cls}"><div class="rh"><span class="rn">${R.name}</span><span class="rs">${st}</span></div>${body}</div>`;
  }
  function renderRules() {
    const r = D.rules;
    $('rules').innerHTML = [
      ruleCard(r.A, `<div class="rb">触发线 ${fmt(r.A.confirm_level)}（${r.A.confirm_date || ''}）· 最后已收 4H 收 ${fmt(r.A.closed4h_close)} · 4H EMA20/50 ${fmt(r.A.ema20_4h)} / ${fmt(r.A.ema50_4h)}<br>` +
        (r.A.entry ? `入场 <b>${fmt(r.A.entry)}</b> · 止损 <b>${fmt(r.A.stop)}</b>（${pct((r.A.stop / r.A.entry - 1) * 100, 2)}）→ T1 <b>${fmt(r.A.t1)}</b>（R:R ${r.A.rr_t1}）· T2 <b>${fmt(r.A.t2)}</b>（R:R ${r.A.rr_t2}）<br><span class="muted">持仓：保护位跟 4H EMA20 只上移；4H 收盘 &lt; EMA50 全出；到 T1 看反应，4H 顶背离减半。下一观察点：下一根 4H 收盘。</span>` : `<span class="muted">${r.A.status}。下一观察点：下一根 4H 收盘。</span>`)),
      ruleCard(r.B, `<div class="rb">MA5 ${fmt(r.B.ma5)} vs MA10 ${fmt(r.B.ma10)} · DIF ${fmt(r.B.dif)}<br>明日日线收盘 <b>&gt; ${fmt(r.B.cross_price)}</b> 才金叉；还需 DIF &gt; 0。历史：多头排列 20 日涨 ${D.edges.alignment['多头排列'].p_up}% / ${pct(D.edges.alignment['多头排列'].ret20)}。下一观察点：每日 08:00 日线收盘。</div>`),
      ruleCard(r.C, r.C.zones ? `<div class="rb">下跌段 ${fmt(r.C.decline_hi)}（${D.structure.full_decline.hi_date.slice(0, 11)}）→ ${fmt(r.C.decline_lo)}（${D.structure.full_decline.lo_date.slice(0, 11)}）${D.structure.full_decline.higher_low ? '，之后更高低点 ' + fmt(D.structure.full_decline.higher_low.price) : ''}<br>E 区 <b>${fmt(r.C.zoneE_lo)} – ${fmt(r.C.zoneE_hi)}</b> · 止损 <b>${fmt(r.C.stop)}</b> · 目标 <b>${fmt(r.C.target)}</b> · R:R ${r.C.rr}<br><span class="muted">历史（空头排列时）：胜率 33%、期望 ≈ 0（n=12）——不是好交易，是最少差的空单位置；E 区以下出现的分型 / 压力一律不空。</span></div>` : `<div class="rb muted">${r.C.status}</div>`)
    ].join('');
  }
  function renderStructure() {
    const s = D.structure;
    $('swings').querySelector('tbody').innerHTML = (s.full_decline ? s.full_decline.swings : s.pivots4h).slice().reverse().map(p => `<tr><td>${p[0]}</td><td class="${p[1] === 'H' ? 'neg' : 'pos'}">${p[1] === 'H' ? '高' : '低'}</td><td>${fmt(p[2])}</td></tr>`).join('');
    const a = s.full_decline && s.full_decline.abc;
    if (a) {
      $('decline-span').textContent = `${fmt(s.full_decline.hi)} → ${fmt(s.full_decline.lo)}`;
      $('abc').innerHTML = `<tr><th>a / b / c</th><td>${fmt(a.a)} / ${fmt(a.b)} / ${fmt(a.c)}</td></tr><tr><th>b/a · c/a</th><td>${a.b_over_a} · <b>${a.c_over_a}</b>${a.c_over_a > 1.5 ? '（扩展）' : a.c_over_a > 0.95 ? '（≈ 等长）' : '（<1，未走完或已衰竭）'}</td></tr><tr><th>反弹目标</th><td>0.618c ${fmt(a.fib['0.618'])} · 1.0c ${fmt(a.fib['1.0'])}（= b 高）· 1.618c ${fmt(a.fib['1.618'])}</td></tr><tr><th>统计口径</th><td class="muted">c/a 中位 0.98；0.618 档占比 8.4% vs 邻域 ~6%，1.618 无支持</td></tr>`;
    } else { $('abc').innerHTML = '<tr><td class="muted">下跌段内不足 4 个摆动点</td></tr>'; }
    $('zones').querySelector('tbody').innerHTML = (r => r.map(z => `<tr class="${z.inside ? 'inside' : ''}"><td>${z.zone}${z.inside ? ' ◀ 现价' : ''}</td><td>${fmt(z.lo)} – ${fmt(z.hi)}</td><td class="${z.stats[0] >= 30 ? 'pos' : 'neg'}">${z.stats[0]}%</td><td>${z.stats[1].toFixed(2)}</td><td class="${z.stats[2] >= 0 ? 'pos' : 'neg'}">${z.stats[2] >= 0 ? '+' : ''}${z.stats[2].toFixed(2)}</td></tr>`).join(''))(D.rules.C.zones || []);
    const c = s.ma83_cross_days; $('ma83').innerHTML = `MA83 ${fmt(D.daily.ma83)} 下行中，现价距它 ${pct((D.price / D.daily.ma83 - 1) * 100)}。按价格路径推演的追平日：持平 <b>${c['+0.0%/日']} 天</b> · +0.5%/日 <b>${c['+0.5%/日']} 天</b> · +1%/日 <b>${c['+1.0%/日']} 天</b> · +2%/日 <b>${c['+2.0%/日']} 天</b>。历史：大跌后低点→首触中位 ${D.edges.ma83.median_days} 天（四分位 ${D.edges.ma83.iqr.join('–')}），触后 10 日内站上 ${D.edges.ma83.reclaim10}/10，10 日均 +${D.edges.ma83.ret10}% —— MA83 是动量确认位，不是空单位置。`;
  }

  // ------------------------------------------------------------ 计算器（镜像 calc.py）
  const INST = () => D.instrument;
  const tierFor = (n, tiers) => tiers.find(t => n >= t.minSz && (t.maxSz == null || n <= t.maxSz)) || tiers[tiers.length - 1];
  const liq = (dir, E, n, m, ct, mmr) => { const f = ct * n; if (dir === 'long') { const d = m + f / E; return d <= 0 ? null : f * (1 + mmr) / d; } const d = f / E - m; return d <= 0 ? null : f * (1 - mmr) / d; };
  const floorLot = (x, l) => Math.floor(x / l) * l;
  function newPosition(E, S, T, dir, equity, riskPct, lev) {
    const inst = INST(), ct = inst.ctVal, lot = inst.lotSz, risk = equity * riskPct / 100;
    const per = ct * Math.abs(1 / E - 1 / S) * S;
    let n = per > 0 ? floorLot(risk / per, lot) : 0; if (n > 0 && n < inst.minSz) n = inst.minSz;
    if (n <= 0) return { contracts: 0 };
    const m = ct * n / (E * lev), mmr = tierFor(n, inst.tiers).mmr, L = liq(dir, E, n, m, ct, mmr);
    return { contracts: +n.toFixed(4), risk, loss: ct * n * Math.abs(1 / E - 1 / S) * S, m, mUsd: m * E, notional: ct * n, lev: (ct * n) / (m * E), tier: tierFor(n, inst.tiers).tier, mmr, liq: L,
      liqDist: L ? (L / E - 1) * 100 : null, stopDist: (S / E - 1) * 100, rr: T ? Math.abs(1 / T - 1 / E) / Math.abs(1 / E - 1 / S) : null };
  }
  function existing(E, n, dir, lev, P) {
    const inst = INST(), ct = inst.ctVal, m = ct * n / (E * lev), mmr = tierFor(n, inst.tiers).mmr;
    const pnl = ct * n * (dir === 'long' ? (1 / E - 1 / P) : (1 / P - 1 / E)), L = liq(dir, E, n, m, ct, mmr);
    const n2 = floorLot(n / 2, inst.lotSz), realized = ct * (n - n2) * (dir === 'long' ? (1 / E - 1 / P) : (1 / P - 1 / E)), m2 = m * n2 / n + realized;
    const L2 = n2 > 0 ? liq(dir, E, n2, m2, ct, tierFor(n2, inst.tiers).mmr) : null, L2t = n2 > 0 ? liq(dir, E, n2, m * n2 / n, ct, tierFor(n2, inst.tiers).mmr) : null;
    return { m, mUsd: m * P, notional: ct * n, lev: (ct * n) / (m * P), pnl, pnlUsd: pnl * P, pnlPct: pnl / m * 100, tier: tierFor(n, inst.tiers).tier, mmr, liq: L, liqDist: L ? (L / P - 1) * 100 : null,
      half: { n2, realized: realized * P, m2, L2, L2dist: L2 ? (L2 / P - 1) * 100 : null, L2t, topUp: m * n2 / n - m2 } };
  }
  const kv = (k, v, cls) => `<div class="kv2"><span class="k">${k}</span><span class="v ${cls || ''}">${v}</span></div>`;
  function calcNew() {
    const E = +$('np-entry').value, S = +$('np-stop').value, T = +$('np-target').value, dir = $('np-dir').value, eq = +$('np-equity').value, rp = +$('np-risk').value, lev = +$('np-lev').value;
    if (!(E > 0 && S > 0)) { $('np-out').innerHTML = '<span class="muted">填写入场与止损</span>'; return; }
    const wrong = dir === 'long' ? S >= E : S <= E; if (wrong) { $('np-out').innerHTML = '<span class="neg">止损方向错误</span>'; return; }
    const r = newPosition(E, S, T, dir, eq, rp, lev), o = $('np-out');
    if (!r.contracts) { o.innerHTML = '<span class="neg">风险预算不足 1 张或止损无效</span>'; return; }
    const warn = []; if (Math.abs(r.stopDist) > 8) warn.push('止损距离 >8%，仓位极小'); if (lev > 3) warn.push('杠杆 >3x，强平距离收窄'); if (r.liq != null && Math.abs(r.liqDist) < Math.abs(r.stopDist) * 1.5) warn.push('强平价离止损太近');
    o.innerHTML = kv('张数', `<b>${r.contracts}</b> 张（${r.tier} 档 mmr ${(r.mmr * 100).toFixed(2)}%）`) + kv('止损亏损', `$${fmt(r.loss, 0)} / 预算 $${fmt(r.risk)}`, 'neg') + kv('保证金', `${r.m.toFixed(4)} BTC ≈ $${fmt(r.mUsd)}`) + kv('名义 / 有效杠杆', `$${fmt(r.notional)} / ${r.lev.toFixed(2)}x`) +
      kv('强平价', `${fmt(r.liq)}（${pct(r.liqDist)}）`, 'neg') + kv('止损距离', pct(r.stopDist, 2)) + (r.rr ? kv('盈亏比（到目标）', r.rr.toFixed(2), 'pos') : '') + (warn.length ? `<div class="warn">⚠️ ${warn.join('；')}</div>` : '') +
      `<div class="muted small">名义 = 面值 × 张数；保证金以 BTC 计。跳空 / 流动性不足时实际亏损可超过预算。</div>`;
  }
  function calcExisting() {
    const E = +$('ex-entry').value, n = +$('ex-n').value, dir = $('ex-dir').value, lev = +$('ex-lev').value, P = +$('ex-px').value, o = $('ex-out');
    if (!(E > 0 && n > 0 && P > 0)) { o.innerHTML = '<span class="muted">填写入场 / 张数 / 现价</span>'; return; }
    const r = existing(E, n, dir, lev, P), h = r.half, cls = r.pnl >= 0 ? 'pos' : 'neg';
    const closer = h.L2 && ((dir === 'long' && h.L2 > r.liq) || (dir === 'short' && h.L2 < r.liq));
    o.innerHTML = kv('保证金', `${r.m.toFixed(4)} BTC ≈ $${fmt(r.mUsd)} · ${r.tier} 档`) + kv('名义 / 有效杠杆（按现价）', `$${fmt(r.notional)} / ${r.lev.toFixed(2)}x`) + kv('浮动盈亏', `${r.pnl.toFixed(4)} BTC ≈ ${r.pnlUsd < 0 ? '−' : ''}$${fmt(Math.abs(r.pnlUsd))}（${pct(r.pnlPct)} 保证金）`, cls) +
      kv('强平价', `${fmt(r.liq)}（距现价 ${pct(r.liqDist)}）`, 'neg') +
      `<div class="sub-h">平一半（按现价 ${fmt(P)}）</div>` + kv('剩余 / 已实现', `${h.n2} 张 / ${h.realized >= 0 ? '+' : '−'}$${fmt(Math.abs(h.realized))}`, h.realized >= 0 ? 'pos' : 'neg') +
      kv('平后强平价', `${fmt(h.L2)}（距现价 ${pct(h.L2dist)}）`, closer ? 'neg' : 'pos') +
      (closer ? `<div class="warn">⚠️ 亏损时平一半，已实现亏损从保证金里扣，剩余每张保证金变薄 → 强平价反而更近。补 <b>${h.topUp.toFixed(4)} BTC</b>（≈$${fmt(h.topUp * P)}）回到原杠杆，强平价回到 ${fmt(h.L2t)}；要拉得更远需补更多或再减仓。</div>` : `<div class="muted small">盈利中平一半：强平价更远。</div>`);
  }

  // ------------------------------------------------------------ 装载
  async function load() {
    try { D = await (await fetch('data/decision.json' + bust(), { cache: 'no-store' })).json(); } catch (e) { $('verdict').textContent = '读取失败：' + e.message; return; }
    renderHeader(); renderWyckoff(); renderChips(); renderLevels(); renderRules(); renderStructure();
    $('inst-info').textContent = `1 张 = ${D.instrument.ctVal} ${D.instrument.ctValCcy}，${D.instrument.lotSz} 张起，${D.instrument.tiers.length} 档分层（第 1 档 ≤${fmt(D.instrument.tiers[0].maxSz)} 张 mmr ${D.instrument.tiers[0].mmr * 100}%）`;
    if (!$('np-entry').value && D.rules.A.entry) fillA();
    if (!$('ex-px').value) $('ex-px').value = D.okx_swap || D.price;
    calcNew(); calcExisting();
  }
  function fillA() { const a = D.rules.A; $('np-dir').value = 'long'; $('np-entry').value = a.entry; $('np-stop').value = a.stop; $('np-target').value = a.t1 || ''; }
  $('np-calc').onclick = calcNew; $('np-fill').onclick = () => { fillA(); calcNew(); }; $('ex-calc').onclick = calcExisting;
  ['np-entry', 'np-stop', 'np-target', 'np-equity', 'np-risk', 'np-lev', 'ex-entry', 'ex-n', 'ex-lev', 'ex-px'].forEach(id => $(id).addEventListener('input', () => { id.startsWith('np') ? calcNew() : calcExisting(); }));
  load(); setInterval(load, 60000);
})();
