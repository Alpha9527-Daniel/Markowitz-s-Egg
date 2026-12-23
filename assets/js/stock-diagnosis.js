/**
 * stock-diagnosis.js — 个股诊断的搜索与图表切换
 *
 * 首屏数据卡片由 Hugo 服务端渲染（无 JS 也能看读数），两张图由本脚本填充。
 * 搜索切换时：fetch static 副本 → 重建卡片 DOM → dispose 旧实例 → setOption 新数据。
 * ECharts 引擎与 charts.js 同源（/js/vendor/echarts.min.js），按需加载一次。
 */
(function () {
  'use strict';

  var cfg = window.SD_CONFIG;
  var root = document.querySelector('[data-sd-body]');
  if (!cfg || !root) return;

  var form = document.querySelector('[data-sd-form]');
  var input = document.querySelector('[data-sd-input]');
  var msg = document.querySelector('[data-sd-msg]');
  // 与 charts.js 共用 head.html 注入的站点前缀，避免子路径站点下 fetch 到根路径
  var BASE = (function () {
    var m = document.querySelector('meta[name="me-base"]');
    var b = m ? (m.getAttribute('content') || '/') : '/';
    return b.charAt(b.length - 1) === '/' ? b : b + '/';
  }());
  function prefixed(url) {
    if (!url || url.charAt(0) !== '/' || /^(?:[a-z]+:)?\/\//i.test(url)) return url;
    if (BASE !== '/' && url.indexOf(BASE) === 0) return url;
    return BASE + url.slice(1);
  }
  var ECHARTS_URL = prefixed('/js/vendor/echarts.min.js');
  var charts = {};          // { kline: instance, dividend: instance }
  var engineReady = hasEngine();

  function hasEngine() { return !!(window.echarts && window.echarts.init); }

  function esc(s) {
    return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) {
      return ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c];
    });
  }

  function setMsg(text, kind) {
    if (!msg) return;
    msg.textContent = text || '';
    msg.className = 'sd-search-msg' + (kind ? ' sd-msg-' + kind : '');
  }

  // 按新浪前缀给输入框回填带市场后缀的代码（000001.SH / 600519.SH / 002594.SZ）
  function suffixOf(p) {
    var sina = (p && p.sina) || '';
    if (sina.indexOf('sh') === 0) return '.SH';
    if (sina.indexOf('bj') === 0) return '.BJ';
    return '.SZ';
  }

  // 简称反查代码：名单按需加载（stockCache），纯 6 位代码不需要等名单。
  function resolveCode(raw) {
    var s = String(raw || '').trim().toUpperCase().replace(/\s+/g, '');
    var digits = s.replace(/\.(SH|SZ|SS|BJ)$/, '').replace(/^(SH|SZ|BJ)/, '');
    if (/^\d{6}$/.test(digits)) return digits;
    var all = stocks();
    for (var i = 0; i < all.length; i++) {
      var nm = all[i].name.toUpperCase().replace(/\s+/g, '');
      if (nm === s) return all[i].code;
    }
    return null;
  }

  // ---- 固定宽度模糊搜索下拉 ----
  // 不用原生 datalist：它的弹层宽度会随最长选项撑开（输 1 个数字就能拉出
  // 一整条「000001.SZ 平安银行」的长条），无法用 CSS 约束。这里自建弹层，
  // 宽度固定 240px，代码前缀 + 名称包含双路模糊匹配，最多 8 条。
  // 全量名单约 5500 条，内联进 HTML 会多出 200KB+，改为首次聚焦/输入时 fetch。
  var sugBox = null;
  var sugIdx = -1;
  var stockCache = null;
  var stockLoading = null;

  function parseStock(it) {
    if (Array.isArray(it)) {
      var v = String(it[0] || '');
      var m = v.match(/\.[A-Z]+$/);
      return {
        code: m ? v.slice(0, -m[0].length) : v,
        suffix: m ? m[0] : '',
        name: String(it[1] || ''),
      };
    }
    return { code: String(it.code || ''), suffix: '', name: String(it.name || '') };
  }

  function loadStocks() {
    if (stockCache) return Promise.resolve(stockCache);
    if (stockLoading) return stockLoading;
    var url = cfg.stockList || prefixed(cfg.dataBase + 'stock-list.json');
    stockLoading = fetchJSON(url).then(function (rows) {
      stockCache = (rows || []).map(parseStock);
      return stockCache;
    }).catch(function (e) {
      stockLoading = null;
      throw e;
    });
    return stockLoading;
  }

  function stocks() {
    return stockCache || [];
  }

  function fuzzy(raw, limit) {
    var s = String(raw || '').trim().toUpperCase().replace(/\s+/g, '');
    if (!s) return [];
    var isCode = /^[0-9]+$/.test(s.replace(/\.[A-Z]+$/, ''));
    var q = s.replace(/\.[A-Z]+$/, '');
    var prefix = [], contains = [];
    var all = stocks();
    for (var i = 0; i < all.length; i++) {
      var x = all[i];
      if (isCode) {
        if (x.code.indexOf(q) === 0) prefix.push(x);
        else if (x.code.indexOf(q) > -1) contains.push(x);
      } else {
        var nm = x.name.toUpperCase().replace(/\s+/g, '');
        if (nm.indexOf(s) === 0) prefix.push(x);
        else if (nm.indexOf(s) > -1) contains.push(x);
      }
    }
    return prefix.concat(contains).slice(0, limit);
  }

  function ensureBox() {
    if (sugBox) return sugBox;
    sugBox = document.createElement('div');
    sugBox.className = 'sd-suggest';
    sugBox.setAttribute('role', 'listbox');
    // mousedown 阻止默认：否则输入框先 blur，click 落不到选项上
    sugBox.addEventListener('mousedown', function (e) { e.preventDefault(); });
    sugBox.addEventListener('click', function (e) {
      var it = e.target.closest('[data-sug]');
      if (!it) return;
      var code = it.getAttribute('data-sug');
      input.value = code + it.getAttribute('data-suffix');
      hideSuggest();
      show(code);
    });
    form.appendChild(sugBox);
    return sugBox;
  }

  function hideSuggest() {
    if (!sugBox) return;
    sugBox.hidden = true;
    sugIdx = -1;
    input.setAttribute('aria-expanded', 'false');
  }

  function renderSuggest(raw) {
    if (!stockCache) {
      hideSuggest();
      loadStocks().then(function () {
        if (document.activeElement === input) renderSuggest(input.value);
      }).catch(function (e) {
        setMsg('股票名单加载失败：' + e.message, 'err');
      });
      return;
    }
    var list = fuzzy(raw, 8);
    if (!list.length) { hideSuggest(); return; }
    var box = ensureBox();
    sugIdx = -1;
    var covered = (cfg.available || []);
    box.innerHTML = list.map(function (x) {
      var has = covered.indexOf(x.code) !== -1;
      return '<button type="button" class="sd-sug-item' + (has ? ' is-covered' : '') +
        '" role="option" data-sug="' + x.code +
        '" data-suffix="' + x.suffix + '">' +
        '<span class="sd-sug-code">' + esc(x.code) + esc(x.suffix) + '</span>' +
        '<span class="sd-sug-name">' + esc(x.name) + '</span>' +
        '<span class="sd-sug-cov">' + (has ? '已覆盖' : '未覆盖') + '</span></button>';
    }).join('');
    box.hidden = false;
    input.setAttribute('aria-expanded', 'true');
  }

  function moveSug(step) {
    if (!sugBox || sugBox.hidden) return;
    var items = sugBox.querySelectorAll('.sd-sug-item');
    if (!items.length) return;
    sugIdx = (sugIdx + step + items.length) % items.length;
    for (var i = 0; i < items.length; i++) items[i].classList.toggle('is-active', i === sugIdx);
    items[sugIdx].scrollIntoView({ block: 'nearest' });
  }

  function pickSug(i) {
    var items = sugBox ? sugBox.querySelectorAll('.sd-sug-item') : [];
    if (i < 0 || i >= items.length) return false;
    input.value = items[i].getAttribute('data-sug') + items[i].getAttribute('data-suffix');
    hideSuggest();
    show(items[i].getAttribute('data-sug'));
    return true;
  }

  function loadEngine(cb) {
    if (hasEngine()) { engineReady = true; cb(); return; }
    var s = document.createElement('script');
    s.src = ECHARTS_URL;
    s.async = true;
    s.onload = function () {
      if (!hasEngine()) { setMsg('图表引擎加载失败', 'err'); return; }
      engineReady = true;
      cb();
    };
    s.onerror = function () { setMsg('图表引擎加载失败：' + ECHARTS_URL, 'err'); };
    document.head.appendChild(s);
  }

  function fetchJSON(url) {
    var sep = url.indexOf('?') === -1 ? '?' : '&';
    var vMeta = document.querySelector('meta[name="me-chart-v"]');
    var v = vMeta ? vMeta.getAttribute('content') : '';
    return fetch(url + (v ? sep + 'v=' + encodeURIComponent(v) : ''))
      .then(function (r) { if (!r.ok) throw new Error('HTTP ' + r.status); return r.json(); });
  }

  // 用数据重建名片卡片（图表容器保留，不在此重建）
  function renderCards(p) {
    root.setAttribute('data-code', p.code);
    root.querySelector('[data-sd-name]').textContent = p.name;
    root.querySelector('[data-sd-code]').textContent = p.code;
    var ind = root.querySelector('[data-sd-industry]');
    if (ind) {
      ind.textContent = p.industry || '';
      ind.hidden = !p.industry;
    }
    root.querySelector('.sd-asof').textContent = '数据截至 ' + p.as_of;

    var priceEl = root.querySelector('[data-sd-price]');
    var chg = p.price && typeof p.price.chg === 'number' ? p.price.chg : null;
    priceEl.textContent = p.price ? Number(p.price.close).toFixed(2) : '—';
    priceEl.className = 'tile-value' + (chg > 0 ? ' up' : (chg < 0 ? ' down' : ''));
    root.querySelector('[data-sd-chg]').innerHTML =
      (chg == null ? '—' : '<span class="' + (chg > 0 ? 'up' : (chg < 0 ? 'down' : '')) + '">' +
        (chg >= 0 ? '+' : '') + chg.toFixed(2) + '%</span>') +
      '<span class="tile-sub">' + esc(p.price ? p.price.date : '') + '</span>';

    root.querySelector('[data-sd-pe]').textContent = p.peTTM == null ? '—' : Number(p.peTTM).toFixed(2);
    root.querySelector('[data-sd-div]').innerHTML =
      (p.divYield == null ? '—' : Number(p.divYield).toFixed(2)) + '<span class="tile-unit">%</span>';
    var sum = p.health.summary;
    root.querySelector('[data-sd-score]').textContent = sum.score;
    root.querySelector('[data-sd-counts]').textContent =
      sum.danger + ' 触线 · ' + sum.warn + ' 接近 · ' + sum.ok + ' 正常';
    root.querySelector('[data-sd-period]').textContent = p.health.as_of || '—';

    // 结论条：level 由数据给出，文案不参与判色
    var vScore = root.querySelector('[data-sd-verdict-score]');
    vScore.textContent = sum.score;
    vScore.className = 'sd-verdict-score sd-light-' + (sum.level || 'warn');
    root.querySelector('[data-sd-verdict-text]').textContent = sum.verdict;
    root.querySelector('[data-sd-verdict-count]').textContent =
      sum.danger + ' 触线 / ' + sum.warn + ' 接近 / ' + sum.ok + ' 正常';

    function cardHtml(x) {
      return '<div class="sd-core-card sd-light-' + esc(x.light) + '">' +
        '<div class="sd-core-top"><span class="sd-core-name">' + esc(x.name) + '</span>' +
        '<span class="sd-core-lamp" title="' + esc(x.light) + '"></span></div>' +
        '<div class="sd-core-value">' + esc(x.text) + '</div>' +
        '<div class="sd-core-thr">' + esc(x.threshold || '') + '</div>' +
        '<p class="sd-core-note">' + esc(x.note || '') + '</p></div>';
    }

    // 核心指标卡
    root.querySelector('[data-sd-core]').innerHTML = p.health.core.map(cardHtml).join('');

    // 周转与偿债（非金融）
    var opsBox = root.querySelector('[data-sd-ops]');
    var ops = p.health.operations || [];
    if (opsBox) {
      opsBox.innerHTML = ops.length
        ? '<div class="panel-head sd-block-head"><h3 class="panel-title">周转与偿债</h3>' +
          '<span class="panel-note">TTM 口径 · 天数越短营运资金占用越轻</span></div>' +
          '<div class="sd-ops-grid">' + ops.map(cardHtml).join('') + '</div>'
        : '<p class="section-note sd-ops-empty">金融企业不以周转率衡量经营效率，改看下方的行业指标窗口。</p>';
    }

    // 行业专属指标窗口
    var winBox = root.querySelector('[data-sd-indwin]');
    var win = p.health.industry_window;
    if (winBox) {
      winBox.innerHTML = win ? (
        '<div class="panel-head"><h3 class="panel-title">' + esc(win.title) + '</h3>' +
        '<span class="panel-note">' + esc(win.subtitle || '') + '</span></div>' +
        '<div class="sd-core-grid sd-ind-grid">' + (win.items || []).map(cardHtml).join('') + '</div>' +
        '<p class="panel-foot">' + esc(win.note || '') + '</p>'
      ) : '';
    }

    // 软账 / 存贷
    var softRows = p.health.soft.map(function (x) {
      return '<tr><th>' + esc(x.name) + '</th><td class="num">' + esc(x.value) +
        '</td><td class="sd-subnote">' + esc(x.note) + '</td></tr>';
    }).join('');
    root.querySelectorAll('.sd-subtable')[0].querySelector('tbody').innerHTML = softRows;
    var depRows = p.health.deposit.map(function (x) {
      return '<tr><th>' + esc(x.name) + '</th><td class="num">' + esc(x.value) +
        '</td><td class="sd-subnote">' + esc(x.note || '') + '</td></tr>';
    }).join('');
    root.querySelectorAll('.sd-subtable')[1].querySelector('tbody').innerHTML = depRows;

    // 常规指标
    root.querySelector('[data-sd-regular]').innerHTML = p.health.regular.map(function (x) {
      return '<div class="sd-reg"><span class="sd-reg-label">' + esc(x.name) +
        '</span><span class="sd-reg-value">' + esc(x.text) + '</span></div>';
    }).join('');

    root.querySelector('.sd-disclaimer').textContent = p.health.note + ' ' + (p.note || '');
  }

  function renderChart(key, code, option) {
    var el = root.querySelector('[data-sd-chart="' + key + '"]');
    if (!el) return;
    if (charts[key]) { try { charts[key].dispose(); } catch (e) {} }
    option.backgroundColor = 'transparent';
    var chart = window.echarts.init(el);
    chart.setOption(option);
    charts[key] = chart;
  }

  function loadCharts(code) {
    loadEngine(function () {
      var kl = prefixed(cfg.chartBase + 'stock-diagnosis-' + code + '-kline.json');
      var dv = prefixed(cfg.chartBase + 'stock-diagnosis-' + code + '-dividend.json');
      Promise.all([fetchJSON(kl), fetchJSON(dv)]).then(function (r) {
        renderChart('kline', code, r[0]);
        renderChart('dividend', code, r[1]);
        window.addEventListener('resize', function () {
          Object.keys(charts).forEach(function (k) { charts[k].resize(); });
        });
      }).catch(function (e) {
        setMsg('图表数据加载失败：' + e.message, 'err');
      });
    });
  }

  function show(code) {
    hideSuggest();
    if (cfg.available.indexOf(code) === -1) {
      var pool = (cfg.available || []).slice(0, 12).join('、');
      var more = (cfg.available || []).length > 12 ? ' 等 ' + cfg.available.length + ' 只' : '';
      setMsg('尚未覆盖 ' + code + '。当前预生成清单：' + pool + more +
        '；本地可运行 python scripts/update.py --stock ' + code + '.SZ/.SH 生成。', 'err');
      return;
    }
    setMsg('正在载入 ' + code + ' …');
    fetchJSON(cfg.dataBase + code + '.json').then(function (p) {
      renderCards(p);
      input.value = code + suffixOf(p);
      setMsg('已切换到 ' + p.name + '（' + code + '）', 'ok');
      loadCharts(code);
      try { history.replaceState(null, '', '?code=' + code); } catch (e) {}
    }).catch(function (e) {
      setMsg('数据加载失败：' + e.message, 'err');
    });
  }

  if (input) {
    input.addEventListener('input', function () { renderSuggest(input.value); });
    input.addEventListener('focus', function () { renderSuggest(input.value); });
    input.addEventListener('blur', function () { setTimeout(hideSuggest, 120); });
    input.addEventListener('keydown', function (e) {
      if (e.key === 'ArrowDown') { e.preventDefault(); moveSug(1); }
      else if (e.key === 'ArrowUp') { e.preventDefault(); moveSug(-1); }
      else if (e.key === 'Escape') { hideSuggest(); }
      else if (e.key === 'Enter' && sugIdx >= 0) { e.preventDefault(); pickSug(sugIdx); }
    });
  }

  if (form) {
    form.addEventListener('submit', function (e) {
      e.preventDefault();
      hideSuggest();
      var raw = input.value;
      var s = String(raw || '').trim().toUpperCase().replace(/\s+/g, '');
      var digits = s.replace(/\.(SH|SZ|SS|BJ)$/, '').replace(/^(SH|SZ|BJ)/, '');
      // 纯代码直接跳，不为输入 6 位数字去下载整份名单
      if (/^\d{6}$/.test(digits)) { show(digits); return; }
      loadStocks().then(function () {
        var code = resolveCode(raw);
        if (!code) {
          setMsg('无法识别该代码，请输入 6 位代码或选择列表中的简称', 'err');
          return;
        }
        show(code);
      }).catch(function (err) {
        setMsg('股票名单加载失败：' + err.message, 'err');
      });
    });
  }
  // URL 参数支持：?code=600519 直接打开对应股票
  var params = new URLSearchParams(window.location.search);
  var urlCode = params.get('code');
  if (urlCode && cfg.available.indexOf(urlCode) !== -1 && urlCode !== root.getAttribute('data-code')) {
    show(urlCode);
  } else {
    // 首屏默认图
    loadCharts(root.getAttribute('data-code') || cfg.defaultCode);
  }
})();
