(() => {
  'use strict';

  const DATA_URL = './data/posts.json';
  const STAR_KEY = 'wv_social_monitor_starred_v1';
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
    posts: [],
    platform: 'all',      // all | wechat | weibo
    riskLevel: 'all',     // all | high | watch | positive | neutral
    riskOnly: false,      // high + watch shortcut
    topic: 'all',
    keyword: 'all',
    timeRange: '30d',     // 24h | 7d | 30d | 90d | 180d | all
    dateBucket: null,     // YYYY-MM-DD when clicking timeline bar
    search: '',
    starredOnly: false,
    breakdownMode: 'risk', // risk | topic | keyword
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
      // ignore storage quota errors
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
    const fmt = new Intl.DateTimeFormat('zh-HK', {
      timeZone: 'Asia/Hong_Kong',
      year: 'numeric',
      month: '2-digit',
      day: '2-digit',
      hour: '2-digit',
      minute: '2-digit',
      hour12: false,
    });
    return fmt.format(d) + ' HKT';
  }

  function hktDateKey(iso) {
    const d = new Date(iso);
    if (Number.isNaN(d.getTime())) return '';
    const parts = new Intl.DateTimeFormat('en-CA', {
      timeZone: 'Asia/Hong_Kong',
      year: 'numeric',
      month: '2-digit',
      day: '2-digit',
    }).format(d);
    return parts; // YYYY-MM-DD
  }

  function timeCutoffMs(range) {
    const now = Date.now();
    const map = {
      '24h': 24 * 3600 * 1000,
      '7d': 7 * 86400 * 1000,
      '30d': 30 * 86400 * 1000,
      '90d': 90 * 86400 * 1000,
      '180d': 180 * 86400 * 1000,
    };
    return map[range] ? now - map[range] : 0;
  }

  function formatNumber(n) {
    const num = Number(n) || 0;
    if (num >= 10000) return (num / 10000).toFixed(1).replace(/\.0$/, '') + '萬';
    return num.toLocaleString('zh-HK');
  }

  function showToast(msg) {
    const el = document.getElementById('toast');
    el.textContent = msg;
    el.hidden = false;
    clearTimeout(showToast._t);
    showToast._t = setTimeout(() => { el.hidden = true; }, 2600);
  }

  function getFilteredPosts(opts = {}) {
    const ignoreDateBucket = Boolean(opts.ignoreDateBucket);
    const ignoreTime = Boolean(opts.ignoreTime);
    const cutoff = ignoreTime ? 0 : timeCutoffMs(state.timeRange);
    const q = state.search.trim().toLowerCase();

    return state.posts.filter((p) => {
      if (state.platform !== 'all' && p.platform !== state.platform) return false;
      if (state.riskOnly && p.risk_level !== 'high' && p.risk_level !== 'watch') return false;
      if (state.riskLevel !== 'all' && p.risk_level !== state.riskLevel) return false;
      if (state.topic !== 'all') {
        const topics = Array.isArray(p.topics) ? p.topics : [p.topic];
        if (!topics.includes(state.topic)) return false;
      }
      if (state.keyword !== 'all') {
        const kws = Array.isArray(p.matched_keywords) ? p.matched_keywords : [];
        if (!kws.includes(state.keyword)) return false;
      }
      if (state.starredOnly && !state.starred.has(p.id)) return false;
      if (cutoff > 0) {
        const ts = new Date(p.published_at).getTime();
        if (!Number.isNaN(ts) && ts < cutoff) return false;
      }
      if (!ignoreDateBucket && state.dateBucket) {
        if (hktDateKey(p.published_at) !== state.dateBucket) return false;
      }
      if (q) {
        const hay = [
          p.title,
          p.summary,
          p.content,
          p.author,
          p.platform_label,
          ...(p.matched_keywords || []),
          ...(p.risk_triggers || []),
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

    const banner = document.getElementById('setup-banner');
    banner.hidden = !d.setup_required;

    const health = Array.isArray(d.provider_health) ? d.provider_health : [];
    const okCount = health.filter((h) => h.status === 'ok').length;
    const errCount = health.filter((h) => h.status === 'error').length;
    const dot = document.getElementById('health-dot');
    const summary = document.getElementById('sources-summary');

    dot.classList.remove('warn', 'err');
    if (d.setup_required) {
      dot.classList.add('warn');
      summary.textContent = '待設定 Key';
    } else if (errCount > 0 && okCount === 0) {
      dot.classList.add('err');
      summary.textContent = `${errCount} 異常`;
    } else if (errCount > 0) {
      dot.classList.add('warn');
      summary.textContent = `${okCount} 正常 / ${errCount} 異常`;
    } else {
      summary.textContent = `${okCount} 正常`;
    }

    document.getElementById('modal-sources-sub').textContent =
      `上次掃描：${d.updated_at_hkt || formatHkt(d.updated_at)} · 已啟用引擎：${
        (d.active_providers && d.active_providers.length) ? d.active_providers.join(' + ').toUpperCase() : '尚未設定（示例模式）'
      }`;

    const statusLabelMap = {
      ok: ['正常', 'status-ok'],
      warn: ['部分異常', 'status-warn'],
      error: ['失敗', 'status-error'],
      unconfigured: ['待設定 Token', 'status-unconfigured'],
      standby: ['可選備用', 'status-standby'],
      skipped: ['已停用', 'status-skipped'],
    };

    const tbody = document.getElementById('sources-tbody');
    tbody.innerHTML = health.map((h) => {
      const [txt, cls] = statusLabelMap[h.status] || [h.status, 'status-standby'];
      const plat = h.platform === 'wechat' ? '微信微文' : '微博推文';
      return `
        <tr>
          <td><strong>${escHtml(h.name)}</strong></td>
          <td>${escHtml(plat)}</td>
          <td><code>${escHtml((h.provider || '').toUpperCase())}</code></td>
          <td><span class="status-pill ${cls}">${escHtml(txt)}</span></td>
          <td class="num">${Number(h.fetched || 0)}</td>
          <td class="num">${Number(h.matched || 0)}</td>
          <td>${escHtml(h.message || '')}</td>
        </tr>
      `;
    }).join('');
  }

  function renderKpis(filtered) {
    const wechatCnt = filtered.filter((p) => p.platform === 'wechat').length;
    const weiboCnt = filtered.filter((p) => p.platform === 'weibo').length;
    const highCnt = filtered.filter((p) => p.risk_level === 'high').length;
    const watchCnt = filtered.filter((p) => p.risk_level === 'watch').length;
    const cutoff24 = Date.now() - 24 * 3600 * 1000;
    const last24 = filtered.filter((p) => new Date(p.published_at).getTime() >= cutoff24).length;
    const authors = new Set(filtered.map((p) => `${p.platform}:${p.author}`));

    const kwCounts = {};
    filtered.forEach((p) => (p.matched_keywords || []).forEach((k) => {
      kwCounts[k] = (kwCounts[k] || 0) + 1;
    }));
    const topKw = Object.entries(kwCounts).sort((a, b) => b[1] - a[1])[0];

    document.getElementById('kpi-total').textContent = filtered.length.toLocaleString('zh-HK');
    document.getElementById('kpi-platform-split').textContent = `微信 ${wechatCnt} · 微博 ${weiboCnt}`;
    document.getElementById('kpi-risk').textContent = (highCnt + watchCnt).toLocaleString('zh-HK');
    document.getElementById('kpi-risk-note').textContent = `高風險 ${highCnt} · 需關注 ${watchCnt}`;
    document.getElementById('kpi-24h').textContent = last24.toLocaleString('zh-HK');
    document.getElementById('kpi-authors').textContent = authors.size.toLocaleString('zh-HK');
    document.getElementById('kpi-top-kw').textContent = topKw ? `最常命中：${topKw[0]} (${topKw[1]})` : '最常命中：—';

    // Update global risk toggle & starred counts
    const allRisk = state.posts.filter((p) => p.risk_level === 'high' || p.risk_level === 'watch').length;
    document.getElementById('risk-total-count').textContent = allRisk;
    document.getElementById('starred-count').textContent = state.starred.size;
  }

  function renderKeywordChips() {
    const terms = (state.data.keywords || []).map((k) => k.term);
    const counts = {};
    state.posts.forEach((p) => (p.matched_keywords || []).forEach((k) => {
      counts[k] = (counts[k] || 0) + 1;
    }));

    const wrap = document.getElementById('keyword-chips');
    wrap.innerHTML = terms.map((term) => {
      const active = state.keyword === term ? 'active' : '';
      return `
        <button type="button" class="kw-chip ${active}" data-kw="${escHtml(term)}">
          <span>${escHtml(term)}</span>
          <span class="chip-num">${counts[term] || 0}</span>
        </button>
      `;
    }).join('');
  }

  function renderRiskPills() {
    const basePosts = getFilteredPosts({ ignoreDateBucket: false });
    const wrap = document.getElementById('risk-pills');
    const counts = { all: state.posts.length, high: 0, watch: 0, positive: 0, neutral: 0 };
    state.posts.forEach((p) => {
      if (counts[p.risk_level] !== undefined) counts[p.risk_level] += 1;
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

    // Active filter tags
    const tags = [];
    if (state.riskOnly) tags.push({ label: '只睇風險＋關注', clear: () => { state.riskOnly = false; } });
    if (state.riskLevel !== 'all') tags.push({ label: RISK_META[state.riskLevel]?.short || state.riskLevel, clear: () => { state.riskLevel = 'all'; } });
    if (state.keyword !== 'all') tags.push({ label: `關鍵詞：${state.keyword}`, clear: () => { state.keyword = 'all'; } });
    if (state.topic !== 'all') {
      const tLabel = state.data.topics?.[state.topic]?.label_zh || state.topic;
      tags.push({ label: `議題：${tLabel}`, clear: () => { state.topic = 'all'; } });
    }
    if (state.dateBucket) tags.push({ label: `日期：${state.dateBucket}`, clear: () => { state.dateBucket = null; } });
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
        renderAll();
      });
    });
    const clearAllBtn = document.getElementById('btn-clear-all');
    if (clearAllBtn) {
      clearAllBtn.addEventListener('click', () => {
        state.platform = 'all';
        state.riskLevel = 'all';
        state.riskOnly = false;
        state.topic = 'all';
        state.keyword = 'all';
        state.dateBucket = null;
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
    const posts = getFilteredPosts({ ignoreDateBucket: true });
    const daysToShow = state.timeRange === '24h' ? 7 : state.timeRange === '7d' ? 7 : 14;
    const buckets = [];
    const now = new Date();
    for (let i = daysToShow - 1; i >= 0; i -= 1) {
      const d = new Date(now.getTime() - i * 86400 * 1000);
      const key = hktDateKey(d.toISOString());
      buckets.push({ key, label: key.slice(5), wechat: 0, weibo: 0 });
    }
    const map = Object.fromEntries(buckets.map((b) => [b.key, b]));
    posts.forEach((p) => {
      const k = hktDateKey(p.published_at);
      if (map[k]) {
        if (p.platform === 'wechat') map[k].wechat += 1;
        else map[k].weibo += 1;
      }
    });

    const maxVal = Math.max(1, ...buckets.map((b) => b.wechat + b.weibo));
    const wrap = document.getElementById('timeline-chart');
    const tooltip = document.getElementById('chart-tooltip');

    wrap.innerHTML = buckets.map((b, i) => {
      const total = b.wechat + b.weibo;
      const wcH = Math.round((b.wechat / maxVal) * 124);
      const wbH = Math.round((b.weibo / maxVal) * 124);
      const selected = state.dateBucket === b.key ? 'selected' : '';
      const showLbl = daysToShow <= 7 || i % 2 === 0 || i === buckets.length - 1;
      return `
        <div class="bar-col ${selected}" data-bucket="${b.key}" data-wc="${b.wechat}" data-wb="${b.weibo}">
          <div class="bar-stack">
            ${total === 0 ? '<div class="bar-seg-zero"></div>' : `
              ${b.wechat > 0 ? `<div class="bar-seg-wechat" style="height:${Math.max(4, wcH)}px"></div>` : ''}
              ${b.weibo > 0 ? `<div class="bar-seg-weibo" style="height:${Math.max(4, wbH)}px"></div>` : ''}
            `}
          </div>
          ${showLbl ? `<span class="bar-label">${b.label}</span>` : ''}
        </div>
      `;
    }).join('');

    wrap.querySelectorAll('.bar-col').forEach((col) => {
      col.addEventListener('click', () => {
        const k = col.dataset.bucket;
        state.dateBucket = state.dateBucket === k ? null : k;
        state.visibleCount = PAGE_SIZE;
        renderAll();
      });
      col.addEventListener('mousemove', (e) => {
        const k = col.dataset.bucket;
        const wc = Number(col.dataset.wc);
        const wb = Number(col.dataset.wb);
        tooltip.innerHTML = `<strong>${k}</strong><br>微信微文：${wc}｜微博推文：${wb}<br>合計：${wc + wb} 則`;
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
        id: lv,
        label: RISK_META[lv].short,
        count: filtered.filter((p) => p.risk_level === lv).length,
        fillClass: `risk-${lv}`,
        selected: state.riskLevel === lv,
        onClick: () => {
          state.riskOnly = false;
          state.riskLevel = state.riskLevel === lv ? 'all' : lv;
        },
      }));
    } else if (state.breakdownMode === 'topic') {
      const topicsMap = state.data.topics || {};
      rows = Object.entries(topicsMap).map(([tid, meta]) => ({
        id: tid,
        label: meta.label_zh || tid,
        count: filtered.filter((p) => (p.topics || [p.topic]).includes(tid)).length,
        fillClass: tid === 'crisis_risk' ? 'risk-high' : '',
        selected: state.topic === tid,
        onClick: () => {
          state.topic = state.topic === tid ? 'all' : tid;
        },
      })).sort((a, b) => b.count - a.count);
    } else {
      const kwList = (state.data.keywords || []).map((k) => k.term);
      rows = kwList.map((term) => ({
        id: term,
        label: term,
        count: filtered.filter((p) => (p.matched_keywords || []).includes(term)).length,
        fillClass: '',
        selected: state.keyword === term,
        onClick: () => {
          state.keyword = state.keyword === term ? 'all' : term;
        },
      })).sort((a, b) => b.count - a.count);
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

    countEl.textContent = `顯示 ${Math.min(state.visibleCount, filtered.length)} / 共 ${filtered.length} 則符合條件貼文`;

    if (!filtered.length) {
      list.innerHTML = `<div class="empty-state"><strong>暫無符合條件的微信或微博貼文</strong><br>可嘗試放寬時間範圍、切換平台或清除篩選條件。</div>`;
      loadMoreWrap.hidden = true;
      return;
    }

    const slice = filtered.slice(0, state.visibleCount);
    const topicsMap = state.data.topics || {};

    list.innerHTML = slice.map((p) => {
      const platCls = p.platform === 'wechat' ? 'badge-wechat' : 'badge-weibo';
      const riskCls = `badge-${p.risk_level || 'neutral'}`;
      const riskLbl = RISK_META[p.risk_level]?.label || p.risk_label_zh || '中性資訊';
      const topicLbl = topicsMap[p.topic]?.label_zh || p.topic || '一般提及';
      const isStarred = state.starred.has(p.id);
      const m = p.metrics || {};

      const metricChips = [];
      if (p.platform === 'wechat' && m.reads > 0) metricChips.push(`閱讀 ${formatNumber(m.reads)}`);
      if (m.likes > 0) metricChips.push(`讚好 ${formatNumber(m.likes)}`);
      if (m.comments > 0) metricChips.push(`評論 ${formatNumber(m.comments)}`);
      if (m.shares > 0) metricChips.push(`${p.platform === 'wechat' ? '轉發／在看' : '轉發'} ${formatNumber(m.shares)}`);

      const triggerCls = p.risk_level === 'watch' ? 'watch' : p.risk_level === 'positive' ? 'positive' : '';
      const triggersHtml = (p.risk_triggers || []).slice(0, 4).map(
        (t) => `<span class="trigger-mini ${triggerCls}">${escHtml(t)}</span>`
      ).join('');

      const kwHtml = (p.matched_keywords || []).map(
        (k) => `<span class="kw-mini">${escHtml(k)}</span>`
      ).join('');

      const linkOpen = p.url
        ? `<a href="${escHtml(p.url)}" target="_blank" rel="noopener noreferrer">${escHtml(p.title)}</a>`
        : escHtml(p.title);

      return `
        <article class="post-card risk-${escHtml(p.risk_level || 'neutral')}">
          <div class="post-top">
            <div class="post-badges">
              <span class="badge ${platCls}">${escHtml(p.platform_label || (p.platform === 'wechat' ? '微信微文' : '微博推文'))}</span>
              <span class="badge ${riskCls}">${escHtml(riskLbl)}</span>
              <span class="badge badge-topic">${escHtml(topicLbl)}</span>
              ${p.is_demo ? '<span class="badge badge-demo">示例 DEMO</span>' : ''}
            </div>
            <div class="post-right-meta">
              <span>${escHtml(formatHkt(p.published_at))}</span>
              <button type="button" class="star-btn ${isStarred ? 'starred' : ''}" data-star-id="${escHtml(p.id)}" aria-label="標記貼文" title="標記此貼文">★</button>
            </div>
          </div>

          <h3 class="post-title">${linkOpen}</h3>
          ${p.summary && p.summary !== p.title ? `<p class="post-summary">${escHtml(p.summary)}</p>` : ''}

          <div class="post-footer">
            <div class="post-author-row">
              <span class="author-name">${escHtml(p.author || '未知帳號')}</span>
              ${p.author_verified_info ? `<span>· ${escHtml(p.author_verified_info)}</span>` : ''}
              <div class="post-tags-row">
                ${kwHtml}
                ${triggersHtml}
              </div>
            </div>
            <div class="post-metrics-row">
              ${metricChips.map((c) => `<span class="metric-chip">${escHtml(c)}</span>`).join('')}
              ${p.url ? `<a href="${escHtml(p.url)}" target="_blank" rel="noopener noreferrer">查看原文 ↗</a>` : ''}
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
    if (mode === 'filtered') items = getFilteredPosts();
    else if (mode === 'risk') items = state.posts.filter((p) => p.risk_level === 'high' || p.risk_level === 'watch');
    else if (mode === '24h') items = state.posts.filter((p) => new Date(p.published_at).getTime() >= Date.now() - 86400000);
    else if (mode === '7d') items = state.posts.filter((p) => new Date(p.published_at).getTime() >= Date.now() - 7 * 86400000);
    else if (mode === 'starred') items = state.posts.filter((p) => state.starred.has(p.id));

    const prio = { high: 1, watch: 2, positive: 3, neutral: 4 };
    items = [...items].sort((a, b) => (prio[a.risk_level] || 9) - (prio[b.risk_level] || 9) || String(b.published_at).localeCompare(String(a.published_at)));

    const nowStr = formatHkt(new Date().toISOString());
    const wc = items.filter((p) => p.platform === 'wechat').length;
    const wb = items.filter((p) => p.platform === 'weibo').length;
    const hi = items.filter((p) => p.risk_level === 'high').length;
    const wa = items.filter((p) => p.risk_level === 'watch').length;

    const lines = [
      `【世界宣明會社媒輿情簡報｜微信微文 × 微博】`,
      `整理時間：${nowStr}`,
      `收錄數量：共 ${items.length} 則（微信 ${wc}｜微博 ${wb}｜高風險預警 ${hi}｜需關注 ${wa}）`,
      `========================================`,
      '',
    ];

    if (!items.length) {
      lines.push('（此範圍內暫無符合條件的社媒提及）');
    } else {
      items.slice(0, 40).forEach((p, idx) => {
        const riskTxt = RISK_META[p.risk_level]?.label || p.risk_label_zh || '';
        const kws = (p.matched_keywords || []).join('、');
        const trigs = (p.risk_triggers || []).join('、');
        lines.push(`${idx + 1}. [${riskTxt}｜${p.platform_label}] ${p.title}`);
        lines.push(`   帳號：${p.author} ｜ 時間：${formatHkt(p.published_at)}`);
        if (kws) lines.push(`   命中詞：${kws}` + (trigs ? ` ｜ 標籤詞：${trigs}` : ''));
        if (p.summary && p.summary !== p.title) lines.push(`   摘要：${p.summary.slice(0, 140)}`);
        if (p.url) lines.push(`   連結：${p.url}`);
        lines.push('');
      });
    }
    return lines.join('\n');
  }

  function exportCsv() {
    const rows = getFilteredPosts();
    if (!rows.length) {
      showToast('目前無資料可匯出');
      return;
    }
    const headers = ['發佈時間(HKT)', '平台', '風險等級', '風險觸發詞', '議題分類', '命中關鍵詞', '帳號／公眾號', '標題', '摘要', '閱讀數', '讚好數', '評論數', '轉發數', '來源引擎', '原文連結'];
    const escCsv = (v) => `"${String(v ?? '').replace(/"/g, '""')}"`;
    const lines = [headers.map(escCsv).join(',')];
    rows.forEach((p) => {
      const m = p.metrics || {};
      lines.push([
        formatHkt(p.published_at),
        p.platform_label,
        p.risk_label_zh,
        (p.risk_triggers || []).join(' / '),
        state.data.topics?.[p.topic]?.label_zh || p.topic,
        (p.matched_keywords || []).join(' / '),
        p.author,
        p.title,
        p.summary,
        m.reads || 0,
        m.likes || 0,
        m.comments || 0,
        m.shares || 0,
        p.provider,
        p.url,
      ].map(escCsv).join(','));
    });

    const blob = new Blob(['\uFEFF' + lines.join('\r\n')], { type: 'text/csv;charset=utf-8;' });
    const a = document.createElement('a');
    a.href = URL.createObjectURL(blob);
    a.download = `wv-social-monitor-${hktDateKey(new Date().toISOString())}.csv`;
    a.click();
    URL.revokeObjectURL(a.href);
    showToast(`已匯出 ${rows.length} 則貼文 CSV`);
  }

  function syncToolbarDom() {
    document.querySelectorAll('[data-platform]').forEach((b) => {
      const active = b.dataset.platform === state.platform;
      b.classList.toggle('active', active);
      b.setAttribute('aria-selected', String(active));
    });
    document.getElementById('btn-risk-only').setAttribute('aria-pressed', String(state.riskOnly));
    document.getElementById('btn-starred-only').setAttribute('aria-pressed', String(state.starredOnly));
  }

  function renderAll() {
    if (!state.data) return;
    const filtered = getFilteredPosts();
    renderHeaderAndHealth();
    renderKpis(filtered);
    renderKeywordChips();
    renderRiskPills();
    renderTimeline();
    renderBreakdown(filtered);
    renderFeed(filtered);
  }

  function bindEvents() {
    // Platform segmented buttons
    document.querySelectorAll('[data-platform]').forEach((btn) => {
      btn.addEventListener('click', () => {
        state.platform = btn.dataset.platform;
        state.visibleCount = PAGE_SIZE;
        syncToolbarDom();
        renderAll();
      });
    });

    // Keyword chips (delegated)
    document.getElementById('keyword-chips').addEventListener('click', (e) => {
      const btn = e.target.closest('.kw-chip');
      if (!btn) return;
      const kw = btn.dataset.kw;
      state.keyword = state.keyword === kw ? 'all' : kw;
      state.visibleCount = PAGE_SIZE;
      renderAll();
    });

    // Risk pills (delegated)
    document.getElementById('risk-pills').addEventListener('click', (e) => {
      const btn = e.target.closest('.risk-pill');
      if (!btn) return;
      state.riskOnly = false;
      state.riskLevel = btn.dataset.risk;
      state.visibleCount = PAGE_SIZE;
      syncToolbarDom();
      renderAll();
    });

    // Risk-only toggle + KPI alert card shortcut
    const toggleRiskOnly = () => {
      state.riskOnly = !state.riskOnly;
      if (state.riskOnly) state.riskLevel = 'all';
      state.visibleCount = PAGE_SIZE;
      syncToolbarDom();
      renderAll();
    };
    document.getElementById('btn-risk-only').addEventListener('click', toggleRiskOnly);
    document.getElementById('kpi-risk-card').addEventListener('click', toggleRiskOnly);

    // Search
    document.getElementById('search-input').addEventListener('input', (e) => {
      state.search = e.target.value;
      state.visibleCount = PAGE_SIZE;
      renderAll();
    });

    // Time range
    document.getElementById('time-filter').addEventListener('change', (e) => {
      state.timeRange = e.target.value;
      state.dateBucket = null;
      state.visibleCount = PAGE_SIZE;
      renderAll();
    });

    // Starred only
    document.getElementById('btn-starred-only').addEventListener('click', () => {
      state.starredOnly = !state.starredOnly;
      state.visibleCount = PAGE_SIZE;
      syncToolbarDom();
      renderAll();
    });

    // Breakdown tabs
    document.querySelectorAll('.tab-mini-btn').forEach((btn) => {
      btn.addEventListener('click', () => {
        state.breakdownMode = btn.dataset.mode;
        document.querySelectorAll('.tab-mini-btn').forEach((b) => {
          const active = b === btn;
          b.classList.toggle('active', active);
          b.setAttribute('aria-selected', String(active));
        });
        renderBreakdown(getFilteredPosts());
      });
    });

    // Load more
    document.getElementById('btn-load-more').addEventListener('click', () => {
      state.visibleCount += PAGE_SIZE;
      renderFeed(getFilteredPosts());
    });

    // Export CSV
    document.getElementById('btn-export-csv').addEventListener('click', exportCsv);

    // Modals
    const openModal = (id) => { document.getElementById(id).hidden = false; };
    const closeModal = (id) => { document.getElementById(id).hidden = true; };

    document.getElementById('btn-sources').addEventListener('click', () => openModal('modal-sources'));
    document.getElementById('btn-open-setup').addEventListener('click', () => openModal('modal-sources'));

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
        showToast('已複製輿情日報摘要');
      } catch {
        const ta = document.getElementById('digest-textarea');
        ta.select();
        document.execCommand('copy');
        showToast('已複製輿情日報摘要');
      }
    });

    document.querySelectorAll('[data-close]').forEach((btn) => {
      btn.addEventListener('click', () => closeModal(btn.dataset.close));
    });
    document.querySelectorAll('.modal-backdrop').forEach((bg) => {
      bg.addEventListener('click', (e) => { if (e.target === bg) bg.hidden = true; });
    });
    document.addEventListener('keydown', (e) => {
      if (e.key === 'Escape') {
        document.querySelectorAll('.modal-backdrop').forEach((m) => { m.hidden = true; });
      }
    });
  }

  async function init() {
    bindEvents();
    try {
      const resp = await fetch(`${DATA_URL}?t=${Date.now()}`, { cache: 'no-store' });
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
      state.data = await resp.json();
      state.posts = Array.isArray(state.data.posts) ? state.data.posts : [];
      syncToolbarDom();
      renderAll();
    } catch (err) {
      document.getElementById('feed-list').innerHTML =
        `<div class="empty-state"><strong>載入監測資料失敗</strong><br>${escHtml(err.message)}</div>`;
    }
  }

  init();
})();
