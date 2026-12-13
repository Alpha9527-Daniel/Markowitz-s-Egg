/**
 * Black-Litterman 配置器：与 scripts/generators/bl_config.py 同一套算式的前端镜像。
 * 零观点 → 后验权重必须等于风险平价先验；这条不变量在两侧都有测试/断言。
 */
(function () {
  'use strict';

  var cfg = null;
  var tilts = [];
  var els = {};

  // ---------- 线性代数（4×4、观点 ≤ 4 行，够用即可） ----------
  function dot(a, b) {
    var s = 0;
    for (var i = 0; i < a.length; i++) s += a[i] * b[i];
    return s;
  }

  function matVec(m, v) {
    return m.map(function (row) { return dot(row, v); });
  }

  function matMul(a, b) {
    var n = a.length, m = b[0].length, out = [];
    for (var i = 0; i < n; i++) {
      out.push([]);
      for (var j = 0; j < m; j++) {
        var s = 0;
        for (var k = 0; k < b.length; k++) s += a[i][k] * b[k][j];
        out[i].push(s);
      }
    }
    return out;
  }

  function transpose(a) {
    return a[0].map(function (_, j) { return a.map(function (row) { return row[j]; }); });
  }

  function solveLinear(a, b) {
    var n = b.length;
    var m = a.map(function (row, i) { return row.slice().concat([b[i]]); });
    for (var c = 0; c < n; c++) {
      var p = c;
      for (var r = c + 1; r < n; r++) if (Math.abs(m[r][c]) > Math.abs(m[p][c])) p = r;
      var t = m[c]; m[c] = m[p]; m[p] = t;
      var piv = m[c][c] || 1e-18;
      for (var j = c; j <= n; j++) m[c][j] /= piv;
      for (var r2 = 0; r2 < n; r2++) {
        if (r2 === c) continue;
        var f = m[r2][c];
        if (!f) continue;
        for (var j2 = c; j2 <= n; j2++) m[r2][j2] -= f * m[c][j2];
      }
    }
    return m.map(function (row) { return row[n]; });
  }

  function maxEig(cov) {
    var n = cov.length, v = new Array(n).fill(1 / n), lam = 0;
    for (var it = 0; it < 200; it++) {
      var w = matVec(cov, v);
      var norm = Math.sqrt(dot(w, w)) || 1e-18;
      v = w.map(function (x) { return x / norm; });
      lam = dot(v, matVec(cov, v));
    }
    return lam;
  }

  // 投影到 {Σx=1, lo≤x≤hi}
  function project(v, lo, hi) {
    var a = Math.min.apply(null, v) - 2, b = Math.max.apply(null, v) + 2;
    for (var it = 0; it < 100; it++) {
      var c = 0.5 * (a + b);
      var s = v.reduce(function (acc, x) { return acc + Math.min(hi, Math.max(lo, x - c)); }, 0);
      if (s > 1) a = c; else b = c;
    }
    var c2 = 0.5 * (a + b);
    var x = v.map(function (val) { return Math.min(hi, Math.max(lo, val - c2)); });
    var sum = x.reduce(function (acc, val) { return acc + val; }, 0) || 1;
    return x.map(function (val) { return val / sum; });
  }

  function solve(tiltsIn) {
    var cov = cfg.cov, pi = cfg.pi, prior = cfg.weight_rp, P = cfg.P;
    var c = cfg.constraints;
    var zero = tiltsIn.every(function (t) { return Math.abs(t) < 1e-12; });
    if (zero) {
      return summarise(prior.slice(), pi.slice(), P, cov, c);
    }
    var Pc = matMul(P, cov);
    var PSPt = matMul(Pc, transpose(P));
    var sigma = PSPt.map(function (row, i) { return Math.sqrt(Math.max(row[i], 0)); });
    var base = matVec(P, pi);
    var Q = base.map(function (q, i) { return q + tiltsIn[i] * sigma[i]; });
    var A = PSPt.map(function (row, i) {
      return row.map(function (x, j) { return i === j ? x * (1 + c.tau) : x; });
    });
    var diff = Q.map(function (q, i) { return q - base[i]; });
    var adj = matVec(matMul(cov, transpose(P)), solveLinear(A, diff));
    var mu = pi.map(function (x, i) { return x + adj[i]; });

    var w = prior.slice();
    var step = 1 / Math.max(c.delta * maxEig(cov) + c.kappa, 1e-12);
    for (var it = 0; it < 6000; it++) {
      var sw = matVec(cov, w);
      var next = w.map(function (x, i) {
        var g = mu[i] - c.delta * sw[i] - c.kappa * (x - prior[i]);
        return x + step * g;
      });
      next = project(next, c.lo, c.hi);
      var delta = 0;
      for (var i = 0; i < w.length; i++) delta = Math.max(delta, Math.abs(next[i] - w[i]));
      w = next;
      if (delta < 1e-12) break;
    }
    return summarise(w, mu, P, cov, c);
  }

  function summarise(w, mu, P, cov, c) {
    var sw = matVec(cov, w);
    var vol = Math.sqrt(Math.max(dot(w, sw), 0));
    var rc = w.map(function (x, i) { return x * sw[i]; });
    var totalRc = rc.reduce(function (a, b) { return a + b; }, 0) || 1;
    return {
      w: w,
      mu: mu,
      ret: dot(w, mu),
      vol: vol,
      rc: rc.map(function (x) { return x / totalRc; })
    };
  }

  // ---------- 渲染 ----------
  function pct(x, digits) { return (x * 100).toFixed(digits === undefined ? 1 : digits); }
  function signed(x, digits) {
    var v = x * 100, s = v >= 0 ? '+' : '−';
    return s + Math.abs(v).toFixed(digits === undefined ? 1 : digits);
  }

  function renderPrior() {
    els.asof.textContent = '截至 ' + cfg.as_of + ' · ' + cfg.window.basis;
    els.prior.innerHTML = cfg.assets.map(function (a) {
      return '<div class="tile">' +
        '<div class="tile-label">' + a.name + '<span class="tile-sub">' + a.code + '</span></div>' +
        '<div class="tile-value">' + pct(a.weight_rp) + '<span class="tile-unit">%</span></div>' +
        '<div class="tile-note">年化波动 ' + pct(a.vol) + '% · 隐含 Π ' + pct(a.pi, 2) + '%</div>' +
        '</div>';
    }).join('');
    els.priorNote.innerHTML = '年化波动从 ' + pct(Math.min.apply(null, cfg.assets.map(function (a) { return a.vol; }))) +
      '% 到 ' + pct(Math.max.apply(null, cfg.assets.map(function (a) { return a.vol; }))) +
      '%，差 ' + (Math.max.apply(null, cfg.assets.map(function (a) { return a.vol; })) /
        Math.min.apply(null, cfg.assets.map(function (a) { return a.vol; }))).toFixed(0) +
      ' 倍——风险平价正是靠压住高波动资产，才让每项风险贡献一样大。' +
      '协方差用' + cfg.window.basis + '，' + cfg.hygiene.note;
  }

  function describe(key) {
    var map = {
      equity: '股票整体：沪深300 + 科创50',
      bond: '国债：组合的减震器',
      commodity: '黄金：与股债都不同步的那条腿',
      pair: '权益内部：谁更值得拿'
    };
    return map[key] || '';
  }

  function buildViews() {
    els.views.innerHTML = cfg.views.map(function (v, i) {
      return '<div class="bl-view" data-i="' + i + '">' +
        '<div class="bl-view-head">' +
        '<span class="bl-view-label">' + v.label + '</span>' +
        '<span class="bl-view-desc">' + describe(v.key) + '</span>' +
        '<span class="bl-view-badge" data-badge="' + i + '">无观点</span>' +
        '</div>' +
        '<input class="bl-slider" type="range" min="-100" max="100" step="5" value="0" data-slider="' + i + '" ' +
        'aria-label="' + v.label + '观点强度">' +
        '<div class="bl-view-scale"><span>−1σ 低配</span><span>0</span><span>超配 +1σ</span></div>' +
        '</div>';
    }).join('');

    els.views.querySelectorAll('[data-slider]').forEach(function (input) {
      input.addEventListener('input', function () {
        var i = Number(input.getAttribute('data-slider'));
        tilts[i] = Number(input.value) / 100;
        update();
      });
    });
  }

  function renderBars(res) {
    els.bars.innerHTML = cfg.assets.map(function (a, i) {
      var w0 = a.weight_rp, w1 = res.w[i], d = w1 - w0;
      var cls = d > 0.0005 ? 'up' : (d < -0.0005 ? 'down' : '');
      return '<div class="bl-row">' +
        '<div class="bl-row-head">' +
        '<span class="bl-name">' + a.name + '</span>' +
        '<span class="bl-class">' + a.asset_class + '</span>' +
        '<span class="bl-delta ' + cls + '">' + (Math.abs(d) < 0.0005 ? '＝先验' : signed(d) + 'pp') + '</span>' +
        '</div>' +
        '<div class="bl-track"><i style="width:' + pct(w1) + '%;background:' + a.color + '"></i>' +
        '<b style="left:' + pct(w0) + '%"></b></div>' +
        '<div class="bl-nums"><span>先验 ' + pct(w0) + '%</span><span>你的组合 ' + pct(w1) + '%</span></div>' +
        '</div>';
    }).join('');
  }

  function renderStats(res) {
    var eq = res.w[0] + res.w[1];
    var eqRc = res.rc[0] + res.rc[1];
    els.stats.innerHTML =
      tile('后验预期收益', pct(res.ret, 2) + '<span class="tile-unit">%</span>', '年化 · 先验 Π 加权') +
      tile('组合波动', pct(res.vol, 2) + '<span class="tile-unit">%</span>', '年化 · Σ 现算') +
      tile('权益合计', pct(eq) + '<span class="tile-unit">%</span>', '沪深300 + 科创50') +
      tile('权益风险占比', pct(eqRc, 0) + '<span class="tile-unit">%</span>', '资金占比 ≠ 风险占比');
  }

  function tile(label, value, note) {
    return '<div class="tile"><div class="tile-label">' + label + '</div>' +
      '<div class="tile-value">' + value + '</div>' +
      '<div class="tile-note">' + note + '</div></div>';
  }

  function renderTable(res) {
    els.tbody.innerHTML = cfg.assets.map(function (a, i) {
      var d = res.mu[i] - a.pi;
      return '<tr><td>' + a.name + '<span class="tbl-sub">' + a.asset_class + '</span></td>' +
        '<td class="num">' + pct(a.pi, 2) + '%</td>' +
        '<td class="num">' + pct(res.mu[i], 2) + '%</td>' +
        '<td class="num ' + (d > 0.00005 ? 'up' : d < -0.00005 ? 'down' : '') + '">' + signed(d, 2) + 'pp</td>' +
        '<td class="num">' + pct(Math.sqrt(cfg.cov[i][i])) + '%</td></tr>';
    }).join('');
  }

  function renderCall(res) {
    var maxI = 0;
    for (var i = 1; i < res.w.length; i++) {
      if (Math.abs(res.w[i] - cfg.weight_rp[i]) > Math.abs(res.w[maxI] - cfg.weight_rp[maxI])) maxI = i;
    }
    var d = res.w[maxI] - cfg.weight_rp[maxI];
    if (Math.abs(d) < 0.0005) {
      els.call.textContent = '四行观点都是 0：后验权重与先验逐位相同——这就是这套算法的自检。' +
        '往任意一行推一格，变化只会来自那一条观点，别的资产不会自己乱动。';
      return;
    }
    var name = cfg.assets[maxI].name;
    els.call.textContent = '当前最大变化是 ' + name + '：' + signed(d) + 'pp（' + pct(cfg.weight_rp[maxI]) +
      '% → ' + pct(res.w[maxI]) + '%）。组合波动从 ' + pct(Math.sqrt(dot(cfg.weight_rp, matVec(cfg.cov, cfg.weight_rp)))) +
      '% 变成 ' + pct(res.vol) + '%，权益风险占比 ' + pct(res.rc[0] + res.rc[1], 0) +
      '%。观点是「相对先验的超额」，不是收益预测。';
  }

  function syncURL() {
    var q = tilts.map(function (t) { return Math.round(t * 100); }).join(',');
    var url = window.location.pathname + (tilts.some(function (t) { return t; }) ? '?v=' + q : '');
    window.history.replaceState(null, '', url);
  }

  function update() {
    var res = solve(tilts);
    cfg.views.forEach(function (v, i) {
      var badge = els.views.querySelector('[data-badge="' + i + '"]');
      var t = tilts[i];
      badge.textContent = Math.abs(t) < 1e-9 ? '无观点'
        : (t > 0 ? '超配 +' : '低配 −') + Math.abs(t).toFixed(2) + 'σ';
      badge.className = 'bl-view-badge' + (Math.abs(t) < 1e-9 ? '' : (t > 0 ? ' is-up' : ' is-down'));
    });
    renderBars(res);
    renderStats(res);
    renderTable(res);
    renderCall(res);
    syncURL();
  }

  function readURL() {
    var m = /[?&]v=([^&]+)/.exec(window.location.search);
    if (!m) return null;
    var parts = decodeURIComponent(m[1]).split(',').map(function (x) { return Number(x) / 100; });
    if (parts.length !== cfg.views.length || parts.some(function (x) { return isNaN(x); })) return null;
    return parts.map(function (x) { return Math.max(-1, Math.min(1, x)); });
  }

  function init() {
    els = {
      asof: document.getElementById('bl-asof'),
      prior: document.getElementById('bl-prior'),
      priorNote: document.getElementById('bl-prior-note'),
      views: document.getElementById('bl-views'),
      bars: document.getElementById('bl-bars'),
      stats: document.getElementById('bl-stats'),
      tbody: document.getElementById('bl-table-body'),
      call: document.getElementById('bl-call'),
      basis: document.getElementById('bl-basis'),
      error: document.getElementById('bl-error'),
      reset: document.getElementById('bl-reset')
    };
    fetch(window.BL_CONFIG_URL)
      .then(function (r) { if (!r.ok) throw new Error('HTTP ' + r.status); return r.json(); })
      .then(function (data) {
        cfg = data;
        tilts = readURL() || cfg.views.map(function () { return 0; });
        renderPrior();
        buildViews();
        tilts.forEach(function (t, i) {
          var s = els.views.querySelector('[data-slider="' + i + '"]');
          if (s) s.value = String(Math.round(t * 100));
        });
        update();
        els.basis.innerHTML += ' 数据 ' + cfg.as_of + '，' + cfg.window.days + ' 个交易日样本；' +
          '单资产 ' + pct(cfg.constraints.lo, 0) + '%–' + pct(cfg.constraints.hi, 0) +
          '%，δ=' + cfg.constraints.delta + '，τ=' + cfg.constraints.tau +
          '，偏离惩罚 κ=' + cfg.constraints.kappa + '。';
        els.reset.addEventListener('click', function () {
          tilts = cfg.views.map(function () { return 0; });
          els.views.querySelectorAll('[data-slider]').forEach(function (s) { s.value = '0'; });
          update();
        });
      })
      .catch(function (err) {
        if (els.error) els.error.hidden = false;
        if (window.console) console.warn('[BL] 配置读取失败：', err);
      });
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
  } else {
    init();
  }
})();
