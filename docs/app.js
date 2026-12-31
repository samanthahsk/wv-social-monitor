(() => {
  'use strict';

  const DATA_URL = './data/news.json';
  const STAR_KEY = 'wv_china_media_starred_v1';
  const PAGE_SIZE = 30;

  const RISK_ORDER = ['high', 'watch', 'positive', 'neutral'];
  const RISK_META = {
    high: { label: '🚨 高風險預警', short: '高風險預警' },
    watch: { label: '⚠️ 需關注爭議', short: '需關注爭議' },
    positive: { label: '✨ 正面報導', short: '正面／公益報導' },
    neutral: { label: '中性資訊', short: '中性資訊' },
  };

  const state = {
    data: null,
    articles: [],
    group: 'all',          // all | hk | overseas
    riskLevel: 'all',      // all | high | watch | positive | neutral
    riskOnly: false,
    region: 'all',
    topic: 'all',
    outlet: 'all',
    timeRange: '365d',     // 7d | 30d | 90d | 180d | 365d | all
    monthBucket: null,     // YYYY-MM when clicking timeline bar
    search: '',
    starredOnly: false,
    breakdownMode: 'risk', // risk | topic | outlet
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
    try {
      localStorage.setItem(STAR_KEY, JSON.stringify([...state.starred]));
    } catch {
      // ignore
    }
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
    return new Intl.DateTimeFormat('en-CA', {
      timeZone: 'Asia/Hong_Kong',
      year: 'numeric',
      month: '2-digit',
    }).format(d); // YYYY-MM
  }

  function hktDateKey(iso) {
    const d = new Date(iso);
    if (Number.isNaN(d.getTime())) return '';
    return new Intl.DateTimeFormat('en-CA', {
      timeZone: 'Asia/Hong_Kong',
      year: 'numeric',
      month: '2-digit',
      day: '2-digit',
    }).format(d);
  }

  function timeCutoffMs(range) {
    const now = Date.now();
    const map = {
      '7d': 7 * 86400000,
      '30d': 30 * 86400000,
      '90d': 90 * 86400000,
      '180d': 180 * 86400000,
      '365d': 365 * 86400000,
    };
    return map[range] ? now - map[range] : 0;
  }

  function showToast(msg) {
    const el = document.getElementById('toast');
    el.textContent = msg;
    el.hidden = false;
    clearTimeout(showToast._t);
    showToast._t = setTimeout(() => { el.hidden = true; }, 2600);
  }

  function getFilteredArticles(opts = {}) {
    const ignoreBucket = Boolean(opts.ignoreBucket);
    const cutoff = timeCutoffMs(state.timeRange);
    const q = state.search.trim().toLowerCase();

    return state.articles.filter((a) => {
      if (state.group !== 'all' && a.group !== state.group) return false;
      if (state.riskOnly && a.risk_level !== 'high' && a.risk_level !== 'watch') return false;
      if (state.riskLevel !== 'all' && a.risk_level !== state.riskLevel) return false;
      if (state.region !== 'all' && !(a.priority_regions || []).includes(state.region)) return false;
      if (state.topic !== 'all' && !(a.topics || [a.topic]).includes(state.topic)) return false;
      if (state.outlet !== 'all' && a.outlet !== state.outlet) return false;
      if (state.starredOnly && !state.starred.has(a.id)) return false;
      if (cutoff > 0) {
        const ts = new Date(a.published_at).getTime();
        if (!Number.isNaN(ts) && ts < cutoff) return false;
      }
      if (!ignoreBucket && state.monthBucket) {
        if (hktMonthKey(a.published_at) !== state.monthBucket) return false;
      }
      if (q) {
        const hay = [
          a.title,
          a.summary,
          a.outlet,
          a.domain,
          ...(a.matched_keywords || []),
          ...(a.priority_labels || []),
          ...(a.risk_triggers || []),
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

    const health = Array.isArray(d.source_health) ? d.source_health : [];
    const okCount = health.filter((h) => h.status === 'ok').length;
    const errCount = health.filter((h) => h.status === 'error').length;
    const dot = document.getElementById('health-dot');
    const summary = document.getElementById('sources-summary');

    dot.classList.remove('warn', 'err');
    if (errCount > 0 && okCount === 0) {
      dot.classList.add('err');
      summary.textContent = `${errCount} 異常`;
    } else if (errCount > 0) {
      dot.classList.add('warn');
      summary.textContent = `${okCount}/${health.length} 正常`;
    } else {
      summary.textContent = `${okCount}/${health.length} 正常`;
    }

    document.getElementById('modal-sources-sub').textContent =
      `上次掃描：${d.updated_at_hkt || formatHkt(d.updated_at)} · 共 ${health.length} 個免費 RSS 來源`;

    const tbody = document.getElementById('sources-tbody');
    tbody.innerHTML = health.map((h) => {
      const grp = h.group === 'hk' ? '香港傳媒' : '海外傳媒';
      const stCls = h.status === 'ok' ? 'status-ok' : h.status === 'error' ? 'status-error' : 'status-skipped';
      const stTxt = h.status === 'ok' ? '正常' : h.status === 'error' ? '異常' : '停用';
      return `
        <tr>
          <td><strong>${escHtml(h.name)}</strong></td>
          <td>${escHtml(grp)}</td>
          <td>${escHtml(h.language || '')}</td>
          <td><span class="status-pill ${stCls}">${stTxt}</span></td>
          <td class="num">${Number(h.fetched || 0)}</td>
          <td class="num">${Number(h.matched || 0)}</td>
          <td>${escHtml(h.message || h.note || '')}</td>
        </tr>
      `;
    }).join('');
  }

  function renderKpis(filtered) {
    const hkCnt = filtered.filter((a) => a.group === 'hk').length;
    const osCnt = filtered.filter((a) => a.group === 'overseas').length;
    const hiCnt = filtered.filter((a) => a.risk_level === 'high').length;
    const waCnt = filtered.filter((a) => a.risk_level === 'watch').length;
    const now = Date.now();
    const last30 = filtered.filter((a) => new Date(a.published_at).getTime() >= now - 30 * 86400000).length;
    const last7 = filtered.filter((a) => new Date(a.published_at).getTime() >= now - 7 * 86400000).length;

    const outletCounts = {};
    filtered.forEach((a) => {
      const o = a.outlet || '未知傳媒';
      outletCounts[o] = (outletCounts[o] || 0) + 1;
    });
    const topOutlet = Object.entries(outletCounts).sort((a, b) => b[1] - a[1])[0];

    document.getElementById('kpi-total').textContent = filtered.length.toLocaleString('zh-HK');
    document.getElementById('kpi-group-split').textContent = `香港傳媒 ${hkCnt} · 海外傳媒 ${osCnt}`;
    document.getElementById('kpi-risk').textContent = (hiCnt + waCnt).toLocaleString('zh-HK');
    document.getElementById('kpi-risk-note').textContent = `高風險 ${hiCnt} · 需關注 ${waCnt}`;
    document.getElementById('kpi-30d').textContent = last30.toLocaleString('zh-HK');
    document.getElementById('kpi-7d-note').textContent = `過去 7 日：${last7} 則`;
    document.getElementById('kpi-outlets').textContent = Object.keys(outletCounts).length.toLocaleString('zh-HK');
    document.getElementById('kpi-top-outlet').textContent = topOutlet ? `最常報導：${topOutlet[0]} (${topOutlet[1]})` : '最常報導：—';

    const allRisk = state.articles.filter((a) => a.risk_level === 'high' || a.risk_level === 'watch').length;
    document.getElementById('risk-total-count').textContent = allRisk;
    document.getElementById('starred-count').textContent = state.starred.size;
  }

  function renderRegionChips() {
    const regions = state.data.priority_regions || [];
    const counts = {};
    state.articles.forEach((a) => (a.priority_regions || []).forEach((r) => {
      counts[r] = (counts[r] || 0) + 1;
    }));
    const wrap = document.getElementById('region-chips');
    wrap.innerHTML = regions.map((r) => {
      const active = state.region === r.id ? 'active' : '';
      return `
        <button type="button" class="kw-chip ${active}" data-region="${escHtml(r.id)}">
          <span>${escHtml(r.label)}</span>
          <span class="chip-num">${counts[r.id] || 0}</span>
        </button>
      `;
    }).join('');
  }

  function renderRiskPills() {
    const wrap = document.getElementById('risk-pills');
    const counts = { all: state.articles.length, high: 0, watch: 0, positive: 0, neutral: 0 };
    state.articles.forEach((a) => {
      if (counts[a.risk_level] !== undefined) counts[a.risk_level] += 1;
    });

    const items = [
      { id: 'all', label: '全部情緒／風險', count: counts.all },
      ...RISK_ORDER.map((lv) => ({ id: lv, label: RISK_META[lv].label, count: counts[lv] || 0 })),
    ];

    wrap.innerHTML = items.map((it) => {
      const active = state.riskLevel === it.id && !state.riskOnly ? 'active' : '';
      return `
        <button type="button" class="risk-pill lv-${it.id} ${active}" data-risk="${it.id}">
          ${escHtml(it.label)} (${it.count})
        </button>
      `;
    }).join('');

    const tags = [];
    if (state.riskOnly) tags.push({ label: '只睇風險＋關注', clear: () => { state.riskOnly = false; } });
    if (state.riskLevel !== 'all') tags.push({ label: RISK_META[state.riskLevel]?.short || state.riskLevel, clear: () => { state.riskLevel = 'all'; } });
    if (state.region !== 'all') {
      const regObj = (state.data.priority_regions || []).find((r) => r.id === state.region);
      tags.push({ label: `重點省市：${regObj ? regObj.label : state.region}`, clear: () => { state.region = 'all'; } });
    }
    if (state.topic !== 'all') {
      const tLbl = state.data.topics?.[state.topic]?.label_zh || state.topic;
      tags.push({ label: `議題：${tLbl}`, clear: () => { state.topic = 'all'; } });
    }
    if (state.outlet !== 'all') tags.push({ label: `傳媒：${state.outlet}`, clear: () => { state.outlet = 'all'; } });
    if (state.monthBucket) tags.push({ label: `月份：${state.monthBucket}`, clear: () => { state.monthBucket = null; } });
    if (state.starredOnly) tags.push({ label: '★ 已標記', clear: () => { state.starredOnly = false; } });
    if (state.search.trim()) tags.push({ label: `搜尋：${state.search.trim()}`, clear: () => { state.search = ''; document.getElementById('search-input').value = ''; } });

    const af = document.getElementById('active-filters');
    if (!tags.length) {
      af.innerHTML = '';
      return;
    }
    af.innerHTML = tags.map((t, idx) => `
      <span class="filter-tag">${escHtml(t.label)} <button type="button" data-clear-idx="${idx}" aria-label="移除篩選">✕</button></span>
    `).join('') + `<button type="button" class="filter-clear-btn" id="btn-clear-all">清除全部</button>`;

    af.querySelectorAll('[data-clear-idx]').forEach((btn) => {
      btn.addEventListener('click', () => {
        tags[Number(btn.dataset.clearIdx)].clear();
        state.visibleCount = PAGE_SIZE;
        syncToolbarDom();
        renderAll();
      });
    });
    const clearAll = document.getElementById('btn-clear-all');
    if (clearAll) {
      clearAll.addEventListener('click', () => {
        state.group = 'all';
        state.riskLevel = 'all';
        state.riskOnly = false;
        state.region = 'all';
        state.topic = 'all';
        state.outlet = 'all';
        state.monthBucket = null;
        state.starredOnly = false;
        state.search = '';
        document.getElementById('search-input').value = '';
        state.visibleCount = PAGE_SIZE;
        syncToolbarDom();
        renderAll();
      });
    }
  }

  function renderTimeline() {
    const items = getFilteredArticles({ ignoreBucket: true });
    // Build 12 monthly buckets ending in current month
    const now = new Date();
    const buckets = [];
    for (let i = 11; i >= 0; i -= 1) {
      const d = new Date(Date.UTC(now.getUTCFullYear(), now.getUTCMonth() - i, 1));
      const key = `${d.getUTCFullYear()}-${String(d.getUTCMonth() + 1).padStart(2, '0')}`;
      buckets.push({ key, label: `${String(d.getUTCMonth() + 1).padStart(2, '0')}月`, hk: 0, overseas: 0 });
    }
    const map = Object.fromEntries(buckets.map((b) => [b.key, b]));
    items.forEach((a) => {
      const k = hktMonthKey(a.published_at);
      if (map[k]) {
        if (a.group === 'hk') map[k].hk += 1;
        else map[k].overseas += 1;
      }
    });

    const maxVal = Math.max(1, ...buckets.map((b) => b.hk + b.overseas));
    const wrap = document.getElementById('timeline-chart');
    const tooltip = document.getElementById('chart-tooltip');

    wrap.innerHTML = buckets.map((b) => {
      const total = b.hk + b.overseas;
      const hkH = Math.round((b.hk / maxVal) * 124);
      const osH = Math.round((b.overseas / maxVal) * 124);
      const selected = state.monthBucket === b.key ? 'selected' : '';
      return `
        <div class="bar-col ${selected}" data-bucket="${b.key}" data-hk="${b.hk}" data-os="${b.overseas}">
          <div class="bar-stack">
            ${total === 0 ? '<div class="bar-seg-zero"></div>' : `
              ${b.hk > 0 ? `<div class="bar-seg-hk" style="height:${Math.max(4, hkH)}px"></div>` : ''}
              ${b.overseas > 0 ? `<div class="bar-seg-overseas" style="height:${Math.max(4, osH)}px"></div>` : ''}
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
        const hk = Number(col.dataset.hk);
        const os = Number(col.dataset.os);
        tooltip.innerHTML = `<strong>${k}</strong><br>香港傳媒：${hk}｜海外傳媒：${os}<br>合計：${hk + os} 則`;
        tooltip.style.left = `${Math.min(window.innerWidth - 190, e.clientX + 12)}px`;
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
        count: filtered.filter((a) => a.risk_level === lv).length,
        fillClass: `risk-${lv}`,
        selected: state.riskLevel === lv,
        onClick: () => { state.riskOnly = false; state.riskLevel = state.riskLevel === lv ? 'all' : lv; },
      }));
    } else if (state.breakdownMode === 'topic') {
      const topicsMap = state.data.topics || {};
      rows = Object.entries(topicsMap).map(([tid, meta]) => ({
        label: meta.label_zh || tid,
        count: filtered.filter((a) => (a.topics || [a.topic]).includes(tid)).length,
        fillClass: tid === 'crisis_risk' ? 'risk-high' : '',
        selected: state.topic === tid,
        onClick: () => { state.topic = state.topic === tid ? 'all' : tid; },
      })).sort((a, b) => b.count - a.count);
    } else {
      const counts = {};
      filtered.forEach((a) => {
        const o = a.outlet || '未知傳媒';
        counts[o] = (counts[o] || 0) + 1;
      });
      rows = Object.entries(counts)
        .sort((a, b) => b[1] - a[1])
        .slice(0, 7)
        .map(([name, cnt]) => ({
          label: name,
          count: cnt,
          fillClass: '',
          selected: state.outlet === name,
          onClick: () => { state.outlet = state.outlet === name ? 'all' : name; },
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

    wrap.querySelectorAll('.bd-row').forEach((el) => {
      el.addEventListener('click', () => {
        rows[Number(el.dataset.bdIdx)].onClick();
        state.visibleCount = PAGE_SIZE;
        syncToolbarDom();
        renderAll();
      });
    });
  }

  function renderFeed(filtered) {
    const list = document.getElementById('feed-list');
    const countEl = document.getElementById('feed-count');
    const loadMoreWrap = document.getElementById('load-more-wrap');

    countEl.textContent = `顯示 ${Math.min(state.visibleCount, filtered.length)} / 共 ${filtered.length} 則符合條件報導`;

    if (!filtered.length) {
      list.innerHTML = `<div class="empty-state"><strong>暫無符合條件的香港或海外傳媒報導</strong><br>可嘗試放寬時間範圍（如「過去 1 年」或「全部時間」），或清除篩選條件。</div>`;
      loadMoreWrap.hidden = true;
      return;
    }

    const slice = filtered.slice(0, state.visibleCount);
    const topicsMap = state.data.topics || {};

    list.innerHTML = slice.map((a) => {
      const grpCls = a.group === 'hk' ? 'badge-hk' : 'badge-overseas';
      const riskCls = `badge-${a.risk_level || 'neutral'}`;
      const riskLbl = RISK_META[a.risk_level]?.label || a.risk_label_zh || '中性資訊';
      const topicLbl = topicsMap[a.topic]?.label_zh || a.topic || '一般報導';
      const isStarred = state.starred.has(a.id);

      const regionBadges = (a.priority_labels || []).map(
        (r) => `<span class="badge badge-region">📍 ${escHtml(r)}</span>`
      ).join('');

      const triggerCls = a.risk_level === 'watch' ? 'watch' : a.risk_level === 'positive' ? 'positive' : '';
      const triggersHtml = (a.risk_triggers || []).slice(0, 4).map(
        (t) => `<span class="trigger-mini ${triggerCls}">${escHtml(t)}</span>`
      ).join('');

      const kwHtml = (a.matched_keywords || []).map(
        (k) => `<span class="kw-mini">${escHtml(k)}</span>`
      ).join('');

      return `
        <article class="post-card risk-${escHtml(a.risk_level || 'neutral')}">
          <div class="post-top">
            <div class="post-badges">
              <span class="badge ${grpCls}">${escHtml(a.group_label || (a.group === 'hk' ? '香港傳媒' : '海外傳媒'))}</span>
              <span class="badge ${riskCls}">${escHtml(riskLbl)}</span>
              <span class="badge badge-topic">${escHtml(topicLbl)}</span>
              ${regionBadges}
            </div>
            <div class="post-right-meta">
              <span>${escHtml(formatHkt(a.published_at))}</span>
              <button type="button" class="star-btn ${isStarred ? 'starred' : ''}" data-star-id="${escHtml(a.id)}" aria-label="標記報導" title="標記此報導">★</button>
            </div>
          </div>

          <h3 class="post-title"><a href="${escHtml(a.url)}" target="_blank" rel="noopener noreferrer">${escHtml(a.title)}</a></h3>
          ${a.summary ? `<p class="post-summary">${escHtml(a.summary)}</p>` : ''}

          <div class="post-footer">
            <div class="post-author-row">
              <span class="author-name">${escHtml(a.outlet || 'Media')}</span>
              ${a.domain ? `<span>· ${escHtml(a.domain)}</span>` : ''}
              <div class="post-tags-row">
                ${kwHtml}
                ${triggersHtml}
              </div>
            </div>
            <div class="post-metrics-row">
              <a href="${escHtml(a.url)}" target="_blank" rel="noopener noreferrer">閱讀原文 ↗</a>
            </div>
          </div>
        </article>
      `;
    }).join('');

    list.querySelectorAll('.star-btn').forEach((btn) => {
      btn.addEventListener('click', () => {
        const id = btn.dataset.starId;
        if (state.starred.has(id)) state.starred.delete(id);
        else state.starred.add(id);
        saveStarred();
        renderAll();
      });
    });

    loadMoreWrap.hidden = filtered.length <= state.visibleCount;
  }

  function buildDigestText(mode) {
    let items = [];
    if (mode === 'filtered') items = getFilteredArticles();
    else if (mode === 'risk') items = state.articles.filter((a) => a.risk_level === 'high' || a.risk_level === 'watch');
    else if (mode === '7d') items = state.articles.filter((a) => new Date(a.published_at).getTime() >= Date.now() - 7 * 86400000);
    else if (mode === '30d') items = state.articles.filter((a) => new Date(a.published_at).getTime() >= Date.now() - 30 * 86400000);
    else if (mode === 'starred') items = state.articles.filter((a) => state.starred.has(a.id));

    const prio = { high: 1, watch: 2, positive: 3, neutral: 4 };
    items = [...items].sort((a, b) => (prio[a.risk_level] || 9) - (prio[b.risk_level] || 9) || String(b.published_at).localeCompare(String(a.published_at)));

    const hk = items.filter((a) => a.group === 'hk').length;
    const os = items.filter((a) => a.group === 'overseas').length;
    const hi = items.filter((a) => a.risk_level === 'high').length;
    const wa = items.filter((a) => a.risk_level === 'watch').length;

    const lines = [
      '【World Vision China 港媒及海外傳媒監察簡報】',
      `整理時間：${formatHkt(new Date().toISOString())}`,
      `收錄報導：共 ${items.length} 則（香港傳媒 ${hk}｜海外傳媒 ${os}｜高風險預警 ${hi}｜需關注 ${wa}）`,
      '========================================',
      '',
    ];

    if (!items.length) {
      lines.push('（此範圍內暫無符合條件的報導）');
    } else {
      items.slice(0, 40).forEach((a, idx) => {
        const riskTxt = RISK_META[a.risk_level]?.label || a.risk_label_zh || '';
        const pr = (a.priority_labels || []).join('、');
        const trigs = (a.risk_triggers || []).join('、');
        lines.push(`${idx + 1}. [${riskTxt}｜${a.group_label}] ${a.title}`);
        lines.push(`   傳媒：${a.outlet} ｜ 時間：${formatHkt(a.published_at)}` + (pr ? ` ｜ 省市：${pr}` : ''));
        if (trigs) lines.push(`   標籤詞：${trigs}`);
        if (a.summary) lines.push(`   摘要：${a.summary.slice(0, 150)}`);
        lines.push(`   連結：${a.url}`);
        lines.push('');
      });
    }
    return lines.join('\n');
  }

  function exportCsv() {
    const rows = getFilteredArticles();
    if (!rows.length) {
      showToast('目前無資料可匯出');
      return;
    }
    const headers = ['發佈時間(HKT)', '分類', '傳媒', '風險等級', '觸發詞', '議題', '重點省市', '命中關鍵詞', '標題', '摘要', '原文連結'];
    const escCsv = (v) => `"${String(v ?? '').replace(/"/g, '""')}"`;
    const lines = [headers.map(escCsv).join(',')];
    rows.forEach((a) => {
      lines.push([
        formatHkt(a.published_at),
        a.group_label,
        a.outlet,
        a.risk_label_zh,
        (a.risk_triggers || []).join(' / '),
        state.data.topics?.[a.topic]?.label_zh || a.topic,
        (a.priority_labels || []).join(' / '),
        (a.matched_keywords || []).join(' / '),
        a.title,
        a.summary,
        a.url,
      ].map(escCsv).join(','));
    });

    const blob = new Blob(['\uFEFF' + lines.join('\r\n')], { type: 'text/csv;charset=utf-8;' });
    const link = document.createElement('a');
    link.href = URL.createObjectURL(blob);
    link.download = `wv-china-media-${hktDateKey(new Date().toISOString())}.csv`;
    link.click();
    URL.revokeObjectURL(link.href);
    showToast(`已匯出 ${rows.length} 則報導 CSV`);
  }

  function syncToolbarDom() {
    document.querySelectorAll('[data-group]').forEach((b) => {
      const active = b.dataset.group === state.group;
      b.classList.toggle('active', active);
      b.setAttribute('aria-selected', String(active));
    });
    document.getElementById('btn-risk-only').setAttribute('aria-pressed', String(state.riskOnly));
    document.getElementById('btn-starred-only').setAttribute('aria-pressed', String(state.starredOnly));
  }

  function renderAll() {
    if (!state.data) return;
    const filtered = getFilteredArticles();
    renderHeaderAndHealth();
    renderKpis(filtered);
    renderRegionChips();
    renderRiskPills();
    renderTimeline();
    renderBreakdown(filtered);
    renderFeed(filtered);
  }

  function bindEvents() {
    document.querySelectorAll('[data-group]').forEach((btn) => {
      btn.addEventListener('click', () => {
        state.group = btn.dataset.group;
        state.visibleCount = PAGE_SIZE;
        syncToolbarDom();
        renderAll();
      });
    });

    document.getElementById('region-chips').addEventListener('click', (e) => {
      const btn = e.target.closest('.kw-chip');
      if (!btn) return;
      const r = btn.dataset.region;
      state.region = state.region === r ? 'all' : r;
      state.visibleCount = PAGE_SIZE;
      renderAll();
    });

    document.getElementById('risk-pills').addEventListener('click', (e) => {
      const btn = e.target.closest('.risk-pill');
      if (!btn) return;
      state.riskOnly = false;
      state.riskLevel = btn.dataset.risk;
      state.visibleCount = PAGE_SIZE;
      syncToolbarDom();
      renderAll();
    });

    const toggleRiskOnly = () => {
      state.riskOnly = !state.riskOnly;
      if (state.riskOnly) state.riskLevel = 'all';
      state.visibleCount = PAGE_SIZE;
      syncToolbarDom();
      renderAll();
    };
    document.getElementById('btn-risk-only').addEventListener('click', toggleRiskOnly);
    document.getElementById('kpi-risk-card').addEventListener('click', toggleRiskOnly);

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
      syncToolbarDom();
      renderAll();
    });

    document.querySelectorAll('.tab-mini-btn').forEach((btn) => {
      btn.addEventListener('click', () => {
        state.breakdownMode = btn.dataset.mode;
        document.querySelectorAll('.tab-mini-btn').forEach((b) => {
          const active = b === btn;
          b.classList.toggle('active', active);
          b.setAttribute('aria-selected', String(active));
        });
        renderBreakdown(getFilteredArticles());
      });
    });

    document.getElementById('btn-load-more').addEventListener('click', () => {
      state.visibleCount += PAGE_SIZE;
      renderFeed(getFilteredArticles());
    });

    document.getElementById('btn-export-csv').addEventListener('click', exportCsv);

    const openModal = (id) => { document.getElementById(id).hidden = false; };
    const closeModal = (id) => { document.getElementById(id).hidden = true; };

    document.getElementById('btn-sources').addEventListener('click', () => openModal('modal-sources'));
    document.getElementById('btn-digest').addEventListener('click', () => {
      document.getElementById('digest-textarea').value = buildDigestText(state.digestMode);
      openModal('modal-digest');
    });

    document.querySelectorAll('[data-digest]').forEach((btn) => {
      btn.addEventListener('click', () => {
        state.digestMode = btn.dataset.digest;
        document.querySelectorAll('[data-digest]').forEach((b) => b.classList.toggle('active', b === btn));
        document.getElementById('digest-textarea').value = buildDigestText(state.digestMode);
      });
    });

    document.getElementById('btn-copy-digest').addEventListener('click', async () => {
      const txt = document.getElementById('digest-textarea').value;
      try {
        await navigator.clipboard.writeText(txt);
        showToast('已複製傳媒日報摘要');
      } catch {
        const ta = document.getElementById('digest-textarea');
        ta.select();
        document.execCommand('copy');
        showToast('已複製傳媒日報摘要');
      }
    });

    document.querySelectorAll('[data-close]').forEach((btn) => {
      btn.addEventListener('click', () => closeModal(btn.dataset.close));
    });
    document.querySelectorAll('.modal-backdrop').forEach((bg) => {
      bg.addEventListener('click', (e) => { if (e.target === bg) bg.hidden = true; });
    });
    document.addEventListener('keydown', (e) => {
      if (e.key === 'Escape') document.querySelectorAll('.modal-backdrop').forEach((m) => { m.hidden = true; });
    });
  }

  async function init() {
    bindEvents();
    try {
      const resp = await fetch(`${DATA_URL}?t=${Date.now()}`, { cache: 'no-store' });
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
      state.data = await resp.json();
      state.articles = Array.isArray(state.data.articles) ? state.data.articles : [];
      syncToolbarDom();
      renderAll();
    } catch (err) {
      document.getElementById('feed-list').innerHTML =
        `<div class="empty-state"><strong>載入監察資料失敗</strong><br>${escHtml(err.message)}</div>`;
    }
  }

  init();
})();
