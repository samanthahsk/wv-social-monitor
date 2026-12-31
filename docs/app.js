(() => {
  'use strict';

  const DATA_URL = './data/news.json';
  const STAR_KEY = 'wv_china_dual_monitor_starred_v1';
  const PAGE_SIZE = 30;

  const RISK_ORDER = ['high', 'watch', 'positive', 'neutral'];
  const RISK_META = {
    high: { label: '🚨 高風險預警', short: '高風險預警' },
    watch: { label: '⚠️ 需關注爭議', short: '需關注爭議' },
    positive: { label: '✨ 正面動態', short: '正面／公益動態' },
    neutral: { label: '中性資訊', short: '中性資訊' },
  };

  const state = {
    data: null,
    activeTab: 'media',     // media | offices
    subFilter: 'all',       // media: all|hk|overseas ; offices: all|instagram|linkedin|facebook|website
    officeId: 'all',        // WV office filter on offices tab
    riskLevel: 'all',
    riskOnly: false,
    region: 'all',
    topic: 'all',
    entity: 'all',          // outlet (media) or office_label (offices)
    timeRange: 'all',
    monthBucket: null,
    search: '',
    starredOnly: false,
    breakdownMode: 'risk',  // risk | topic | entity
    digestMode: 'filtered',
    visibleCount: PAGE_SIZE,
    starred: loadStarred(),
  };

  function loadStarred() {
    try {
      const raw = JSON.parse(localStorage.getItem(STAR_KEY) || '[]');
      return new Set(Array.isArray(raw) ? raw : []);
    } catch {
      return new Set();
    }
  }

  function saveStarred() {
    try { localStorage.setItem(STAR_KEY, JSON.stringify([...state.starred])); } catch {}
  }

  function escHtml(str) {
    return String(str ?? '')
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;')
      .replace(/'/g, '&#39;');
  }

  function formatHkt(iso) {
    if (!iso) return '—';
    const d = new Date(iso);
    if (Number.isNaN(d.getTime())) return iso;
    return new Intl.DateTimeFormat('zh-HK', {
      timeZone: 'Asia/Hong_Kong',
      year: 'numeric',
      month: '2-digit',
      day: '2-digit',
      hour: '2-digit',
      minute: '2-digit',
      hour12: false,
    }).format(d) + ' HKT';
  }

  function hktMonthKey(iso) {
    const d = new Date(iso);
    if (Number.isNaN(d.getTime())) return '';
    return new Intl.DateTimeFormat('en-CA', { timeZone: 'Asia/Hong_Kong', year: 'numeric', month: '2-digit' }).format(d);
  }

  function hktDateKey(iso) {
    const d = new Date(iso);
    if (Number.isNaN(d.getTime())) return '';
    return new Intl.DateTimeFormat('en-CA', { timeZone: 'Asia/Hong_Kong', year: 'numeric', month: '2-digit', day: '2-digit' }).format(d);
  }

  function timeCutoffMs(range) {
    const map = { '7d': 7 * 86400000, '30d': 30 * 86400000, '90d': 90 * 86400000, '180d': 180 * 86400000, '365d': 365 * 86400000 };
    return map[range] ? Date.now() - map[range] : 0;
  }

  function showToast(msg) {
    const el = document.getElementById('toast');
    el.textContent = msg;
    el.hidden = false;
    clearTimeout(showToast._t);
    showToast._t = setTimeout(() => { el.hidden = true; }, 2600);
  }

  function currentCollection() {
    if (!state.data) return [];
    return state.activeTab === 'media'
      ? (state.data.articles || [])
      : (state.data.office_posts || []);
  }

  function getFilteredItems(opts = {}) {
    const items = currentCollection();
    const ignoreBucket = Boolean(opts.ignoreBucket);
    const cutoff = timeCutoffMs(state.timeRange);
    const q = state.search.trim().toLowerCase();

    return items.filter((item) => {
      if (state.activeTab === 'media') {
        if (state.subFilter !== 'all' && item.group !== state.subFilter) return false;
      } else {
        if (state.subFilter !== 'all' && item.channel !== state.subFilter) return false;
        if (state.officeId !== 'all' && item.office_id !== state.officeId) return false;
      }
      if (state.riskOnly && item.risk_level !== 'high' && item.risk_level !== 'watch') return false;
      if (state.riskLevel !== 'all' && item.risk_level !== state.riskLevel) return false;
      if (state.region !== 'all' && !(item.priority_regions || []).includes(state.region)) return false;
      if (state.topic !== 'all' && !(item.topics || [item.topic]).includes(state.topic)) return false;
      if (state.entity !== 'all') {
        const ent = state.activeTab === 'media' ? item.outlet : item.office_label;
        if (ent !== state.entity) return false;
      }
      if (state.starredOnly && !state.starred.has(item.id)) return false;
      if (cutoff > 0) {
        const ts = new Date(item.published_at).getTime();
        if (!Number.isNaN(ts) && ts < cutoff) return false;
      }
      if (!ignoreBucket && state.monthBucket && hktMonthKey(item.published_at) !== state.monthBucket) return false;
      if (q) {
        const hay = [
          item.title,
          item.summary,
          item.outlet,
          item.office_label,
          item.channel_label,
          item.domain,
          ...(item.matched_keywords || []),
          ...(item.priority_labels || []),
          ...(item.risk_triggers || []),
        ].join(' ').toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });
  }

  function renderHeaderAndHealth() {
    const d = state.data;
    document.getElementById('last-updated').textContent = d.updated_at_hkt || formatHkt(d.updated_at);
    document.getElementById('footer-updated').textContent = `最後同步：${d.updated_at_hkt || formatHkt(d.updated_at)}`;
    document.getElementById('tab-count-media').textContent = (d.articles || []).length;
    document.getElementById('tab-count-offices').textContent = (d.office_posts || []).length;

    const mh = Array.isArray(d.source_health) ? d.source_health : [];
    const oh = Array.isArray(d.office_source_health) ? d.office_source_health : [];
    const allH = [...mh, ...oh];
    const okCnt = allH.filter((h) => h.status === 'ok').length;
    const errCnt = allH.filter((h) => h.status === 'error').length;
    const dot = document.getElementById('health-dot');
    dot.classList.remove('warn', 'err');
    if (errCnt > 0 && okCnt === 0) dot.classList.add('err');
    else if (errCnt > 0) dot.classList.add('warn');
    document.getElementById('sources-summary').textContent = `${okCnt}/${allH.length} 正常`;
    document.getElementById('modal-sources-sub').textContent =
      `上次掃描：${d.updated_at_hkt || formatHkt(d.updated_at)} · 傳媒 ${mh.length} 組 ＋ 全球分會 ${oh.length} 組`;

    const renderRows = (list, isOffice) => list.map((h) => {
      const cat = isOffice
        ? ({ instagram: 'Instagram', linkedin: 'LinkedIn', facebook: 'Facebook', website: '分會官網' }[h.channel] || h.channel)
        : (h.group === 'hk' ? '香港傳媒' : '海外傳媒');
      const cls = h.status === 'ok' ? 'status-ok' : h.status === 'error' ? 'status-error' : 'status-skipped';
      const txt = h.status === 'ok' ? '正常' : h.status === 'error' ? '異常' : '停用';
      return `
        <tr>
          <td><strong>${escHtml(h.name)}</strong></td>
          <td>${escHtml(cat)}</td>
          <td>${escHtml(h.language || '')}</td>
          <td><span class="status-pill ${cls}">${txt}</span></td>
          <td class="num">${Number(h.fetched || 0)}</td>
          <td class="num">${Number(h.matched || 0)}</td>
          <td>${escHtml(h.message || h.note || '')}</td>
        </tr>
      `;
    }).join('');

    document.getElementById('sources-tbody').innerHTML = renderRows(mh, false);
    document.getElementById('office-sources-tbody').innerHTML = renderRows(oh, true);
  }

  function renderSubFilterSegmented() {
    const wrap = document.getElementById('subfilter-segmented');
    const options = state.activeTab === 'media'
      ? [
          { id: 'all', label: '全部傳媒' },
          { id: 'hk', label: '香港傳媒' },
          { id: 'overseas', label: '海外傳媒' },
        ]
      : [
          { id: 'all', label: '全部渠道' },
          { id: 'instagram', label: 'Instagram' },
          { id: 'linkedin', label: 'LinkedIn' },
          { id: 'facebook', label: 'Facebook' },
          { id: 'website', label: '分會官網' },
        ];
    wrap.innerHTML = options.map((o) => `
      <button type="button" class="seg-btn ${state.subFilter === o.id ? 'active' : ''}" data-sub="${o.id}" role="tab" aria-selected="${state.subFilter === o.id}">
        ${escHtml(o.label)}
      </button>
    `).join('');

    document.getElementById('tab-bd-entity').textContent = state.activeTab === 'media' ? '傳媒' : '分會';
    document.getElementById('office-chips-bar').hidden = state.activeTab !== 'offices';
  }

  function renderKpis(filtered) {
    const now = Date.now();
    const last30 = filtered.filter((a) => new Date(a.published_at).getTime() >= now - 30 * 86400000).length;
    const last7 = filtered.filter((a) => new Date(a.published_at).getTime() >= now - 7 * 86400000).length;
    const hi = filtered.filter((a) => a.risk_level === 'high').length;
    const wa = filtered.filter((a) => a.risk_level === 'watch').length;

    document.getElementById('kpi-total').textContent = filtered.length.toLocaleString('zh-HK');
    document.getElementById('kpi-risk').textContent = (hi + wa).toLocaleString('zh-HK');
    document.getElementById('kpi-risk-note').textContent = `高風險 ${hi} · 需關注 ${wa}`;
    document.getElementById('kpi-30d').textContent = last30.toLocaleString('zh-HK');
    document.getElementById('kpi-7d-note').textContent = `過去 7 日：${last7} 則`;

    if (state.activeTab === 'media') {
      const hk = filtered.filter((a) => a.group === 'hk').length;
      const os = filtered.filter((a) => a.group === 'overseas').length;
      const counts = {};
      filtered.forEach((a) => { const k = a.outlet || '未知'; counts[k] = (counts[k] || 0) + 1; });
      const top = Object.entries(counts).sort((a, b) => b[1] - a[1])[0];
      document.getElementById('kpi-lbl-1').textContent = '符合條件報導';
      document.getElementById('kpi-split').textContent = `香港傳媒 ${hk} · 海外傳媒 ${os}`;
      document.getElementById('kpi-lbl-4').textContent = '涵蓋傳媒機構';
      document.getElementById('kpi-entities').textContent = Object.keys(counts).length;
      document.getElementById('kpi-top-entity').textContent = top ? `最常報導：${top[0]} (${top[1]})` : '最常報導：—';
    } else {
      const ig = filtered.filter((p) => p.channel === 'instagram').length;
      const li = filtered.filter((p) => p.channel === 'linkedin').length;
      const fb = filtered.filter((p) => p.channel === 'facebook').length;
      const web = filtered.filter((p) => p.channel === 'website').length;
      const counts = {};
      filtered.forEach((p) => { const k = p.office_label || '其他分會'; counts[k] = (counts[k] || 0) + 1; });
      const top = Object.entries(counts).sort((a, b) => b[1] - a[1])[0];
      document.getElementById('kpi-lbl-1').textContent = '分會動態帖文';
      document.getElementById('kpi-split').textContent = `IG ${ig} · LI ${li} · FB ${fb} · 官網 ${web}`;
      document.getElementById('kpi-lbl-4').textContent = '涉及全球分會';
      document.getElementById('kpi-entities').textContent = Object.keys(counts).length;
      document.getElementById('kpi-top-entity').textContent = top ? `最活躍：${top[0]} (${top[1]})` : '最活躍：—';
    }

    const coll = currentCollection();
    document.getElementById('risk-total-count').textContent = coll.filter((x) => x.risk_level === 'high' || x.risk_level === 'watch').length;
    document.getElementById('starred-count').textContent = state.starred.size;
  }

  function renderChips() {
    const coll = currentCollection();
    const regions = state.data.priority_regions || [];
    const rCounts = {};
    coll.forEach((x) => (x.priority_regions || []).forEach((r) => { rCounts[r] = (rCounts[r] || 0) + 1; }));
    document.getElementById('region-chips').innerHTML = regions.map((r) => `
      <button type="button" class="kw-chip ${state.region === r.id ? 'active' : ''}" data-region="${escHtml(r.id)}">
        <span>${escHtml(r.label)}</span>
        <span class="chip-num">${rCounts[r.id] || 0}</span>
      </button>
    `).join('');

    if (state.activeTab === 'offices') {
      const offices = state.data.wv_offices || [];
      const oCounts = {};
      coll.forEach((x) => { oCounts[x.office_id] = (oCounts[x.office_id] || 0) + 1; });
      const activeOffices = offices.filter((o) => (oCounts[o.id] || 0) > 0 || ['wv_sg', 'wv_hk', 'wv_cn', 'wv_intl', 'wv_my'].includes(o.id));
      document.getElementById('office-chips').innerHTML = activeOffices.map((o) => `
        <button type="button" class="kw-chip ${state.officeId === o.id ? 'active' : ''}" data-office="${escHtml(o.id)}">
          <span>${escHtml(o.label)}</span>
          <span class="chip-num">${oCounts[o.id] || 0}</span>
        </button>
      `).join('');
    }
  }

  function renderRiskPills() {
    const coll = currentCollection();
    const counts = { all: coll.length, high: 0, watch: 0, positive: 0, neutral: 0 };
    coll.forEach((x) => { if (counts[x.risk_level] !== undefined) counts[x.risk_level] += 1; });

    const items = [
      { id: 'all', label: '全部情緒／風險', count: counts.all },
      ...RISK_ORDER.map((lv) => ({ id: lv, label: RISK_META[lv].label, count: counts[lv] || 0 })),
    ];
    document.getElementById('risk-pills').innerHTML = items.map((it) => `
      <button type="button" class="risk-pill lv-${it.id} ${state.riskLevel === it.id && !state.riskOnly ? 'active' : ''}" data-risk="${it.id}">
        ${escHtml(it.label)} (${it.count})
      </button>
    `).join('');

    const tags = [];
    if (state.riskOnly) tags.push({ label: '只睇風險＋關注', clear: () => { state.riskOnly = false; } });
    if (state.riskLevel !== 'all') tags.push({ label: RISK_META[state.riskLevel]?.short || state.riskLevel, clear: () => { state.riskLevel = 'all'; } });
    if (state.region !== 'all') {
      const rObj = (state.data.priority_regions || []).find((r) => r.id === state.region);
      tags.push({ label: `省市：${rObj ? rObj.label : state.region}`, clear: () => { state.region = 'all'; } });
    }
    if (state.officeId !== 'all') {
      const oObj = (state.data.wv_offices || []).find((o) => o.id === state.officeId);
      tags.push({ label: `分會：${oObj ? oObj.label : state.officeId}`, clear: () => { state.officeId = 'all'; } });
    }
    if (state.topic !== 'all') tags.push({ label: `議題：${state.data.topics?.[state.topic]?.label_zh || state.topic}`, clear: () => { state.topic = 'all'; } });
    if (state.entity !== 'all') tags.push({ label: `${state.activeTab === 'media' ? '傳媒' : '分會'}：${state.entity}`, clear: () => { state.entity = 'all'; } });
    if (state.monthBucket) tags.push({ label: `月份：${state.monthBucket}`, clear: () => { state.monthBucket = null; } });
    if (state.starredOnly) tags.push({ label: '★ 已標記', clear: () => { state.starredOnly = false; } });
    if (state.search.trim()) tags.push({ label: `搜尋：${state.search.trim()}`, clear: () => { state.search = ''; document.getElementById('search-input').value = ''; } });

    const af = document.getElementById('active-filters');
    if (!tags.length) { af.innerHTML = ''; return; }
    af.innerHTML = tags.map((t, idx) => `<span class="filter-tag">${escHtml(t.label)} <button type="button" data-clear-idx="${idx}">✕</button></span>`).join('')
      + `<button type="button" class="filter-clear-btn" id="btn-clear-all">清除全部</button>`;
    af.querySelectorAll('[data-clear-idx]').forEach((b) => b.addEventListener('click', () => {
      tags[Number(b.dataset.clearIdx)].clear();
      state.visibleCount = PAGE_SIZE;
      renderAll();
    }));
    document.getElementById('btn-clear-all')?.addEventListener('click', () => {
      state.subFilter = 'all';
      state.officeId = 'all';
      state.riskLevel = 'all';
      state.riskOnly = false;
      state.region = 'all';
      state.topic = 'all';
      state.entity = 'all';
      state.monthBucket = null;
      state.starredOnly = false;
      state.search = '';
      document.getElementById('search-input').value = '';
      state.visibleCount = PAGE_SIZE;
      renderAll();
    });
  }

  function renderTimeline() {
    const items = getFilteredItems({ ignoreBucket: true });
    const isMedia = state.activeTab === 'media';
    document.getElementById('timeline-title').textContent = isMedia
      ? '過去 12 個月報導趨勢（香港傳媒 vs 海外傳媒）'
      : '過去 12 個月分會動態趨勢（社媒 IG/LI/FB vs 分會官網）';
    document.getElementById('timeline-legend').innerHTML = isMedia
      ? '<span class="legend-item"><i class="swatch swatch-hk"></i>香港傳媒</span><span class="legend-item"><i class="swatch swatch-overseas"></i>海外傳媒</span>'
      : '<span class="legend-item"><i class="swatch swatch-social"></i>社媒（IG/LI/FB）</span><span class="legend-item"><i class="swatch swatch-web"></i>分會官網</span>';

    const now = new Date();
    const buckets = [];
    for (let i = 11; i >= 0; i -= 1) {
      const d = new Date(Date.UTC(now.getUTCFullYear(), now.getUTCMonth() - i, 1));
      const key = `${d.getUTCFullYear()}-${String(d.getUTCMonth() + 1).padStart(2, '0')}`;
      buckets.push({ key, label: `${String(d.getUTCMonth() + 1).padStart(2, '0')}月`, a: 0, b: 0 });
    }
    const map = Object.fromEntries(buckets.map((b) => [b.key, b]));
    items.forEach((x) => {
      const k = hktMonthKey(x.published_at);
      if (!map[k]) return;
      if (isMedia) {
        if (x.group === 'hk') map[k].a += 1; else map[k].b += 1;
      } else {
        if (x.channel === 'website') map[k].b += 1; else map[k].a += 1;
      }
    });

    const maxVal = Math.max(1, ...buckets.map((b) => b.a + b.b));
    const wrap = document.getElementById('timeline-chart');
    const tooltip = document.getElementById('chart-tooltip');
    const clsA = isMedia ? 'bar-seg-a' : 'bar-seg-social';
    const clsB = isMedia ? 'bar-seg-b' : 'bar-seg-web';

    wrap.innerHTML = buckets.map((b) => {
      const tot = b.a + b.b;
      const hA = Math.round((b.a / maxVal) * 124);
      const hB = Math.round((b.b / maxVal) * 124);
      return `
        <div class="bar-col ${state.monthBucket === b.key ? 'selected' : ''}" data-bucket="${b.key}" data-a="${b.a}" data-b="${b.b}">
          <div class="bar-stack">
            ${tot === 0 ? '<div class="bar-seg-zero"></div>' : `
              ${b.a > 0 ? `<div class="${clsA}" style="height:${Math.max(4, hA)}px"></div>` : ''}
              ${b.b > 0 ? `<div class="${clsB}" style="height:${Math.max(4, hB)}px"></div>` : ''}
            `}
          </div>
          <span class="bar-label">${b.label}</span>
        </div>
      `;
    }).join('');

    wrap.querySelectorAll('.bar-col').forEach((col) => {
      col.addEventListener('click', () => {
        const k = col.dataset.bucket;
        state.monthBucket = state.monthBucket === k ? null : k;
        state.visibleCount = PAGE_SIZE;
        renderAll();
      });
      col.addEventListener('mousemove', (e) => {
        const k = col.dataset.bucket;
        const a = Number(col.dataset.a);
        const b = Number(col.dataset.b);
        const lbls = isMedia ? ['香港傳媒', '海外傳媒'] : ['社媒(IG/LI/FB)', '分會官網'];
        tooltip.innerHTML = `<strong>${k}</strong><br>${lbls[0]}：${a}｜${lbls[1]}：${b}<br>合計：${a + b} 則`;
        tooltip.style.left = `${Math.min(window.innerWidth - 200, e.clientX + 12)}px`;
        tooltip.style.top = `${Math.max(12, e.clientY - 58)}px`;
        tooltip.hidden = false;
      });
      col.addEventListener('mouseleave', () => { tooltip.hidden = true; });
    });
  }

  function renderBreakdown(filtered) {
    const wrap = document.getElementById('breakdown-list');
    let rows = [];

    if (state.breakdownMode === 'risk') {
      rows = RISK_ORDER.map((lv) => ({
        label: RISK_META[lv].short,
        count: filtered.filter((x) => x.risk_level === lv).length,
        fillClass: `risk-${lv}`,
        selected: state.riskLevel === lv,
        onClick: () => { state.riskOnly = false; state.riskLevel = state.riskLevel === lv ? 'all' : lv; },
      }));
    } else if (state.breakdownMode === 'topic') {
      const tMap = state.data.topics || {};
      rows = Object.entries(tMap).map(([tid, meta]) => ({
        label: meta.label_zh || tid,
        count: filtered.filter((x) => (x.topics || [x.topic]).includes(tid)).length,
        fillClass: tid === 'crisis_risk' ? 'risk-high' : '',
        selected: state.topic === tid,
        onClick: () => { state.topic = state.topic === tid ? 'all' : tid; },
      })).sort((a, b) => b.count - a.count);
    } else {
      const counts = {};
      filtered.forEach((x) => {
        const k = state.activeTab === 'media' ? (x.outlet || '未知傳媒') : (x.office_label || '其他分會');
        counts[k] = (counts[k] || 0) + 1;
      });
      rows = Object.entries(counts).sort((a, b) => b[1] - a[1]).slice(0, 7).map(([name, cnt]) => ({
        label: name,
        count: cnt,
        fillClass: '',
        selected: state.entity === name,
        onClick: () => { state.entity = state.entity === name ? 'all' : name; },
      }));
    }

    const max = Math.max(1, ...rows.map((r) => r.count));
    wrap.innerHTML = rows.map((r, idx) => `
      <div class="bd-row ${r.selected ? 'selected' : ''}" data-bd-idx="${idx}">
        <span class="bd-label" title="${escHtml(r.label)}">${escHtml(r.label)}</span>
        <div class="bd-track"><div class="bd-fill ${r.fillClass}" style="width:${Math.round((r.count / max) * 100)}%"></div></div>
        <span class="bd-val">${r.count}</span>
      </div>
    `).join('');

    wrap.querySelectorAll('.bd-row').forEach((el) => el.addEventListener('click', () => {
      rows[Number(el.dataset.bdIdx)].onClick();
      state.visibleCount = PAGE_SIZE;
      renderAll();
    }));
  }

  function renderFeed(filtered) {
    const list = document.getElementById('feed-list');
    const isMedia = state.activeTab === 'media';
    document.getElementById('feed-count').textContent = `顯示 ${Math.min(state.visibleCount, filtered.length)} / 共 ${filtered.length} 則${isMedia ? '符合條件報導' : '分會動態'}`;

    if (!filtered.length) {
      list.innerHTML = `<div class="empty-state"><strong>目前條件下暫無項目</strong><br>可嘗試切換「全部收錄（近 2 年）」或清除部分篩選條件。</div>`;
      document.getElementById('load-more-wrap').hidden = true;
      return;
    }

    const slice = filtered.slice(0, state.visibleCount);
    const topicsMap = state.data.topics || {};

    list.innerHTML = slice.map((item) => {
      const riskCls = `badge-${item.risk_level || 'neutral'}`;
      const riskLbl = RISK_META[item.risk_level]?.label || item.risk_label_zh || '中性資訊';
      const topicLbl = topicsMap[item.topic]?.label_zh || item.topic || '一般動態';
      const isStarred = state.starred.has(item.id);
      const regionBadges = (item.priority_labels || []).map((r) => `<span class="badge badge-region">📍 ${escHtml(r)}</span>`).join('');
      const triggerCls = item.risk_level === 'watch' ? 'watch' : item.risk_level === 'positive' ? 'positive' : '';
      const triggersHtml = (item.risk_triggers || []).slice(0, 4).map((t) => `<span class="trigger-mini ${triggerCls}">${escHtml(t)}</span>`).join('');
      const kwHtml = (item.matched_keywords || []).map((k) => `<span class="kw-mini">${escHtml(k)}</span>`).join('');

      const leadBadges = isMedia
        ? `<span class="badge ${item.group === 'hk' ? 'badge-hk' : 'badge-overseas'}">${escHtml(item.group_label || '傳媒')}</span>`
        : `<span class="badge badge-${escHtml(item.channel || 'website')}">${escHtml(item.channel_label || '分會官網')}</span>
           <span class="badge badge-office">${escHtml(item.office_label || 'World Vision')}</span>`;

      const authorText = isMedia ? (item.outlet || 'Media') : (item.office_label || 'World Vision');

      return `
        <article class="post-card risk-${escHtml(item.risk_level || 'neutral')}">
          <div class="post-top">
            <div class="post-badges">
              ${leadBadges}
              <span class="badge ${riskCls}">${escHtml(riskLbl)}</span>
              <span class="badge badge-topic">${escHtml(topicLbl)}</span>
              ${regionBadges}
            </div>
            <div class="post-right-meta">
              <span>${escHtml(formatHkt(item.published_at))}</span>
              <button type="button" class="star-btn ${isStarred ? 'starred' : ''}" data-star-id="${escHtml(item.id)}" aria-label="標記">★</button>
            </div>
          </div>
          <h3 class="post-title"><a href="${escHtml(item.url)}" target="_blank" rel="noopener noreferrer">${escHtml(item.title)}</a></h3>
          ${item.summary ? `<p class="post-summary">${escHtml(item.summary)}</p>` : ''}
          <div class="post-footer">
            <div class="post-author-row">
              <span class="author-name">${escHtml(authorText)}</span>
              ${item.domain ? `<span>· ${escHtml(item.domain)}</span>` : ''}
              <div class="post-tags-row">${kwHtml}${triggersHtml}</div>
            </div>
            <div class="post-metrics-row">
              <a href="${escHtml(item.url)}" target="_blank" rel="noopener noreferrer">查看原文 ↗</a>
            </div>
          </div>
        </article>
      `;
    }).join('');

    list.querySelectorAll('.star-btn').forEach((btn) => btn.addEventListener('click', () => {
      const id = btn.dataset.starId;
      if (state.starred.has(id)) state.starred.delete(id); else state.starred.add(id);
      saveStarred();
      renderAll();
    }));

    document.getElementById('load-more-wrap').hidden = filtered.length <= state.visibleCount;
  }

  function buildDigestText(mode) {
    const coll = currentCollection();
    const isMedia = state.activeTab === 'media';
    let items = [];
    if (mode === 'filtered') items = getFilteredItems();
    else if (mode === 'risk') items = coll.filter((x) => x.risk_level === 'high' || x.risk_level === 'watch');
    else if (mode === '30d') items = coll.filter((x) => new Date(x.published_at).getTime() >= Date.now() - 30 * 86400000);
    else if (mode === 'starred') items = coll.filter((x) => state.starred.has(x.id));

    const prio = { high: 1, watch: 2, positive: 3, neutral: 4 };
    items = [...items].sort((a, b) => (prio[a.risk_level] || 9) - (prio[b.risk_level] || 9) || String(b.published_at).localeCompare(String(a.published_at)));

    const titleHead = isMedia ? '【World Vision China 港媒及海外傳媒監察簡報】' : '【World Vision 全球各國分會・中國內地工作動態簡報】';
    const lines = [titleHead, `整理時間：${formatHkt(new Date().toISOString())}`, `收錄數量：共 ${items.length} 則`, '========================================', ''];
    if (!items.length) {
      lines.push('（此範圍內暫無項目）');
    } else {
      items.slice(0, 40).forEach((x, idx) => {
        const tag = isMedia ? x.group_label : `${x.office_label} · ${x.channel_label}`;
        const pr = (x.priority_labels || []).join('、');
        lines.push(`${idx + 1}. [${RISK_META[x.risk_level]?.label || ''}｜${tag}] ${x.title}`);
        lines.push(`   來源：${isMedia ? x.outlet : x.office_label} ｜ 時間：${formatHkt(x.published_at)}` + (pr ? ` ｜ 省市：${pr}` : ''));
        if (x.summary) lines.push(`   摘要：${x.summary.slice(0, 150)}`);
        lines.push(`   連結：${x.url}`);
        lines.push('');
      });
    }
    return lines.join('\n');
  }

  function exportCsv() {
    const rows = getFilteredItems();
    if (!rows.length) { showToast('目前無資料可匯出'); return; }
    const isMedia = state.activeTab === 'media';
    const headers = isMedia
      ? ['發佈時間(HKT)', '分類', '傳媒', '風險等級', '議題', '重點省市', '標題', '摘要', '原文連結']
      : ['發佈時間(HKT)', '渠道', 'World Vision 分會', '風險／情緒', '議題', '重點省市', '標題', '摘要', '原文連結'];
    const escCsv = (v) => `"${String(v ?? '').replace(/"/g, '""')}"`;
    const lines = [headers.map(escCsv).join(',')];
    rows.forEach((x) => {
      lines.push([
        formatHkt(x.published_at),
        isMedia ? x.group_label : x.channel_label,
        isMedia ? x.outlet : x.office_label,
        x.risk_label_zh,
        state.data.topics?.[x.topic]?.label_zh || x.topic,
        (x.priority_labels || []).join(' / '),
        x.title,
        x.summary,
        x.url,
      ].map(escCsv).join(','));
    });
    const blob = new Blob(['\uFEFF' + lines.join('\r\n')], { type: 'text/csv;charset=utf-8;' });
    const a = document.createElement('a');
    a.href = URL.createObjectURL(blob);
    a.download = `wv-china-${state.activeTab}-${hktDateKey(new Date().toISOString())}.csv`;
    a.click();
    URL.revokeObjectURL(a.href);
    showToast(`已匯出 ${rows.length} 筆 CSV`);
  }

  function renderAll() {
    if (!state.data) return;
    document.querySelectorAll('.primary-tab').forEach((t) => {
      const active = t.dataset.tab === state.activeTab;
      t.classList.toggle('active', active);
      t.setAttribute('aria-selected', String(active));
    });
    document.getElementById('btn-risk-only').setAttribute('aria-pressed', String(state.riskOnly));
    document.getElementById('btn-starred-only').setAttribute('aria-pressed', String(state.starredOnly));

    renderHeaderAndHealth();
    renderSubFilterSegmented();
    const filtered = getFilteredItems();
    renderKpis(filtered);
    renderChips();
    renderRiskPills();
    renderTimeline();
    renderBreakdown(filtered);
    renderFeed(filtered);
  }

  function bindEvents() {
    document.querySelectorAll('.primary-tab').forEach((btn) => btn.addEventListener('click', () => {
      if (state.activeTab === btn.dataset.tab) return;
      state.activeTab = btn.dataset.tab;
      state.subFilter = 'all';
      state.officeId = 'all';
      state.riskLevel = 'all';
      state.riskOnly = false;
      state.region = 'all';
      state.topic = 'all';
      state.entity = 'all';
      state.monthBucket = null;
      state.visibleCount = PAGE_SIZE;
      renderAll();
    }));

    document.getElementById('subfilter-segmented').addEventListener('click', (e) => {
      const btn = e.target.closest('[data-sub]');
      if (!btn) return;
      state.subFilter = btn.dataset.sub;
      state.visibleCount = PAGE_SIZE;
      renderAll();
    });

    document.getElementById('region-chips').addEventListener('click', (e) => {
      const btn = e.target.closest('[data-region]');
      if (!btn) return;
      state.region = state.region === btn.dataset.region ? 'all' : btn.dataset.region;
      state.visibleCount = PAGE_SIZE;
      renderAll();
    });

    document.getElementById('office-chips').addEventListener('click', (e) => {
      const btn = e.target.closest('[data-office]');
      if (!btn) return;
      state.officeId = state.officeId === btn.dataset.office ? 'all' : btn.dataset.office;
      state.visibleCount = PAGE_SIZE;
      renderAll();
    });

    document.getElementById('risk-pills').addEventListener('click', (e) => {
      const btn = e.target.closest('[data-risk]');
      if (!btn) return;
      state.riskOnly = false;
      state.riskLevel = btn.dataset.risk;
      state.visibleCount = PAGE_SIZE;
      renderAll();
    });

    const toggleRisk = () => {
      state.riskOnly = !state.riskOnly;
      if (state.riskOnly) state.riskLevel = 'all';
      state.visibleCount = PAGE_SIZE;
      renderAll();
    };
    document.getElementById('btn-risk-only').addEventListener('click', toggleRisk);
    document.getElementById('kpi-risk-card').addEventListener('click', toggleRisk);

    document.getElementById('search-input').addEventListener('input', (e) => {
      state.search = e.target.value;
      state.visibleCount = PAGE_SIZE;
      renderAll();
    });

    document.getElementById('time-filter').addEventListener('change', (e) => {
      state.timeRange = e.target.value;
      state.monthBucket = null;
      state.visibleCount = PAGE_SIZE;
      renderAll();
    });

    document.getElementById('btn-starred-only').addEventListener('click', () => {
      state.starredOnly = !state.starredOnly;
      state.visibleCount = PAGE_SIZE;
      renderAll();
    });

    document.querySelectorAll('.tab-mini-btn').forEach((btn) => btn.addEventListener('click', () => {
      state.breakdownMode = btn.dataset.mode;
      document.querySelectorAll('.tab-mini-btn').forEach((b) => {
        const active = b === btn;
        b.classList.toggle('active', active);
        b.setAttribute('aria-selected', String(active));
      });
      renderBreakdown(getFilteredItems());
    }));

    document.getElementById('btn-load-more').addEventListener('click', () => {
      state.visibleCount += PAGE_SIZE;
      renderFeed(getFilteredItems());
    });

    document.getElementById('btn-export-csv').addEventListener('click', exportCsv);

    const openModal = (id) => { document.getElementById(id).hidden = false; };
    const closeModal = (id) => { document.getElementById(id).hidden = true; };
    document.getElementById('btn-sources').addEventListener('click', () => openModal('modal-sources'));
    document.getElementById('btn-digest').addEventListener('click', () => {
      document.getElementById('digest-textarea').value = buildDigestText(state.digestMode);
      openModal('modal-digest');
    });

    document.querySelectorAll('[data-digest]').forEach((btn) => btn.addEventListener('click', () => {
      state.digestMode = btn.dataset.digest;
      document.querySelectorAll('[data-digest]').forEach((b) => b.classList.toggle('active', b === btn));
      document.getElementById('digest-textarea').value = buildDigestText(state.digestMode);
    }));

    document.getElementById('btn-copy-digest').addEventListener('click', async () => {
      const txt = document.getElementById('digest-textarea').value;
      try { await navigator.clipboard.writeText(txt); } catch {
        const ta = document.getElementById('digest-textarea'); ta.select(); document.execCommand('copy');
      }
      showToast('已複製日報摘要');
    });

    document.querySelectorAll('[data-close]').forEach((b) => b.addEventListener('click', () => closeModal(b.dataset.close)));
    document.querySelectorAll('.modal-backdrop').forEach((bg) => bg.addEventListener('click', (e) => { if (e.target === bg) bg.hidden = true; }));
    document.addEventListener('keydown', (e) => { if (e.key === 'Escape') document.querySelectorAll('.modal-backdrop').forEach((m) => { m.hidden = true; }); });
  }

  async function init() {
    bindEvents();
    try {
      const resp = await fetch(`${DATA_URL}?t=${Date.now()}`, { cache: 'no-store' });
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
      state.data = await resp.json();
      renderAll();
    } catch (err) {
      document.getElementById('feed-list').innerHTML = `<div class="empty-state"><strong>載入監察資料失敗</strong><br>${escHtml(err.message)}</div>`;
    }
  }

  init();
})();
