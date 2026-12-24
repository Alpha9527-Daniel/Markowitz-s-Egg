/**
 * BL 在线试算（仅页面内演示，不保存、不回写已发布目标）。
 * 算法是 scripts/generators/bl_config.py 的浏览器镜像：
 *   Q = P·Π + tilt·σ_view，Ω = τ·diag(PΣPᵀ)
 *   μ = Π + ΣPᵀ(PΣPᵀ+Ω)⁻¹(Q−PΠ)
 *   max wᵀμ − δ/2·wᵀΣw − κ/2·‖w−w_rp‖²，s.t. Σw=1, lo≤w≤hi
 */
(function () {
  'use strict';

  function matVec(A, v) {
    return A.map(function (row) {
      var s = 0;
      for (var j = 0; j < v.length; j++) s += row[j] * v[j];
      return s;
    });
  }
  function matMul(A, B) {
    var m = A.length, k = B.length, n = B[0].length;
    var out = [];
    for (var i = 0; i < m; i++) {
      out.push([]);
      for (var j = 0; j < n; j++) {
        var s = 0;
        for (var t = 0; t < k; t++) s += A[i][t] * B[t][j];
        out[i].push(s);
      }
    }
    return out;
  }
  function transpose(A) {
    return A[0].map(function (_, j) { return A.map(function (row) { return row[j]; }); });
  }
  function solve(A, b) {
    var n = b.length;
    var M = A.map(function (row, i) { return row.slice().concat([b[i]]); });
    for (var col = 0; col < n; col++) {
      var pivot = col;
      for (var r = col + 1; r < n; r++) {
        if (Math.abs(M[r][col]) > Math.abs(M[pivot][col])) pivot = r;
      }
      var tmp = M[col]; M[col] = M[pivot]; M[pivot] = tmp;
      var pv = M[col][col] || 1e-18;
      for (var j = col; j <= n; j++) M[col][j] /= pv;
      for (var r2 = 0; r2 < n; r2++) {
        if (r2 === col) continue;
        var f = M[r2][col];
        for (var j2 = col; j2 <= n; j2++) M[r2][j2] -= f * M[col][j2];
      }
    }
    return M.map(function (row) { return row[n]; });
  }
  function dot(a, b) {
    var s = 0;
    for (var i = 0; i < a.length; i++) s += a[i] * b[i];
    return s;
  }
  function clip(x, lo, hi) { return Math.min(hi, Math.max(lo, x)); }
  // 观点强度对访客只显示三档中文，不暴露标准差（σ）术语
  function strengthText(t, label) {
    var a = Math.abs(t);
    if (a < 1e-9) return '中性';
    var isPair = label && label.indexOf('vs') >= 0;
    var side = t > 0 ? (isPair ? '偏多沪深300' : '超配') : (isPair ? '偏多科创50' : '低配');
    if (a < 0.25) return '略微' + side;
    if (a < 0.65) return '明确' + side;
    return '强烈' + side;
  }
  function project(v, lo, hi) {
    var a = Math.min.apply(null, v) - 2, b = Math.max.apply(null, v) + 2;
    for (var it = 0; it < 100; it++) {
      var c = 0.5 * (a + b);
      var s = 0;
      for (var i = 0; i < v.length; i++) s += clip(v[i] - c, lo, hi);
      if (s > 1) a = c; else b = c;
    }
    var c0 = 0.5 * (a + b);
    var x = v.map(function (val) { return clip(val - c0, lo, hi); });
    var sum = x.reduce(function (p, q) { return p + q; }, 0) || 1;
    return x.map(function (val) { return val / sum; });
  }
  function optimize(mu, cov, delta, lo, hi, prior, kappa) {
    var n = mu.length;
    var w = prior.slice();
    var trace = 0;
    for (var i = 0; i < n; i++) trace += cov[i][i];
    var step = 1 / (delta * Math.max(trace, 1e-12) + kappa);
    for (var it = 0; it < 2500; it++) {
      var grad = mu.slice();
      var cw = matVec(cov, w);
      for (var j = 0; j < n; j++) grad[j] -= delta * cw[j] + kappa * (w[j] - prior[j]);
      var nxt = project(w.map(function (x, idx) { return x + step * grad[idx]; }), lo, hi);
      var diff = 0;
      for (var k = 0; k < n; k++) diff = Math.max(diff, Math.abs(nxt[k] - w[k]));
      w = nxt;
      if (diff < 1e-12) break;
    }
    return w;
  }

  function solveViews(cfg, tilts) {
    var cov = cfg.cov, pi = cfg.pi, P = cfg.P, wRp = cfg.weight_rp;
    var c = cfg.constraints || {};
    var allZero = tilts.every(function (t) { return Math.abs(t) < 1e-12; });
    var S = matMul(matMul(P, cov), transpose(P));
    var sigmaView = S.map(function (row, i) { return Math.sqrt(Math.max(row[i], 0)); });
    if (allZero) {
      return {
        weights: wRp.slice(),
        mu: pi.slice(),
        ret: dot(wRp, pi),
        vol: Math.sqrt(Math.max(dot(wRp, matVec(cov, wRp)), 0)),
        sigmaView: sigmaView
      };
    }
    var Q = matVec(P, pi).map(function (q, i) { return q + tilts[i] * sigmaView[i]; });
    var tau = c.tau == null ? 0.05 : c.tau;
    var A = S.map(function (row, i) {
      return row.map(function (v, j) { return v + (i === j ? tau * S[i][i] : 0); });
    });
    var rhs = Q.map(function (q, i) { return q - matVec(P, pi)[i]; });
    var x = solve(A, rhs);
    var adj = matVec(matMul(cov, transpose(P)), x);
    var mu = pi.map(function (p, i) { return p + adj[i]; });
    var w = optimize(mu, cov, c.delta == null ? 2.5 : c.delta,
      c.lo == null ? 0.05 : c.lo, c.hi == null ? 0.70 : c.hi, wRp,
      c.kappa == null ? 1.5 : c.kappa);
    return {
      weights: w,
      mu: mu,
      ret: dot(w, mu),
      vol: Math.sqrt(Math.max(dot(w, matVec(cov, w)), 0)),
      sigmaView: sigmaView
    };
  }

  function boot(cfg) {
    var root = document.getElementById('bl-lab');
    if (!root) return;
    var views = cfg.views || [];
    var assets = cfg.order.map(function (k) {
      return cfg.assets.filter(function (a) { return a.key === k; })[0];
    });
    var tilts = views.map(function () { return 0; });

    root.innerHTML =
      '<div class="bl-lab-head">' +
      '<span class="bl-lab-note">拖动滑块：向左低配、向右超配，越靠两端代表越确信（略微 / 明确 / 强烈三档）。0 = 中性，回到风险平价先验；试算只在浏览器内完成，不保存、不改变上方已发布目标。</span>' +
      '<button type="button" class="bl-reset" id="bl-lab-reset">归零</button>' +
      '</div>' +
      '<div class="bl-views" id="bl-lab-views"></div>' +
      '<div class="bl-bars" id="bl-lab-bars"></div>' +
      '<div class="tile-grid tile-grid--4 bl-stats" id="bl-lab-stats"></div>';

    var viewsBox = document.getElementById('bl-lab-views');
    viewsBox.innerHTML = views.map(function (v, i) {
      return '<div class="bl-view"><div class="bl-view-head">' +
        '<span class="bl-view-label">' + v.label + '</span>' +
        '<span class="bl-view-badge" id="bl-lab-val-' + i + '">中性</span></div>' +
        '<input class="bl-slider bl-lab-range" type="range" min="-2" max="2" step="0.25" value="0" ' +
        'data-idx="' + i + '" aria-label="' + v.label + ' 观点方向与强度">' +
        '</div>';
    }).join('');

    function render() {
      var res = solveViews(cfg, tilts);
      views.forEach(function (v, i) {
        var el = document.getElementById('bl-lab-val-' + i);
        if (!el) return;
        var t = tilts[i];
        el.textContent = strengthText(t, v.label);
        el.className = 'bl-view-badge' + (Math.abs(t) < 1e-9 ? '' : (t > 0 ? ' is-up' : ' is-down'));
      });
      document.getElementById('bl-lab-bars').innerHTML = assets.map(function (a, i) {
        var w0 = cfg.weight_rp[i], w1 = res.weights[i], delta = w1 - w0;
        var cls = delta > 0.0005 ? 'up' : delta < -0.0005 ? 'down' : '';
        return '<div class="bl-row"><div class="bl-row-head">' +
          '<span class="bl-name">' + a.name + '</span>' +
          '<span class="bl-class">' + a.asset_class + '</span>' +
          '<span class="bl-delta ' + cls + '">' +
          (Math.abs(delta) < 0.0005 ? '＝先验' : (delta > 0 ? '+' : '−') + Math.abs(delta * 100).toFixed(2) + 'pp') +
          '</span></div><div class="bl-track"><i style="width:' + (w1 * 100).toFixed(1) + '%;background:' + a.color + '"></i>' +
          '<b style="left:' + (w0 * 100).toFixed(1) + '%"></b></div>' +
          '<div class="bl-nums"><span>先验 ' + (w0 * 100).toFixed(1) + '%</span><span>试算 ' + (w1 * 100).toFixed(1) + '%</span></div></div>';
      }).join('');
      document.getElementById('bl-lab-stats').innerHTML =
        '<div class="tile"><div class="tile-label">组合预期超额</div><div class="tile-value">' +
        (res.ret * 100).toFixed(2) + '<span class="tile-unit">%</span></div><div class="tile-note">wᵀμ，μ 为后验超额收益</div></div>' +
        '<div class="tile"><div class="tile-label">组合波动</div><div class="tile-value">' +
        (res.vol * 100).toFixed(1) + '<span class="tile-unit">%</span></div><div class="tile-note">wᵀΣw 年化</div></div>' +
        '<div class="tile"><div class="tile-label">观点行数</div><div class="tile-value">' +
        tilts.filter(function (t) { return Math.abs(t) >= 1e-9; }).length +
        '<span class="tile-unit">/ ' + views.length + '</span></div><div class="tile-note">其余回到先验</div></div>' +
        '<div class="tile"><div class="tile-label">约束</div><div class="tile-value tile-value--text">5%–70%</div>' +
        '<div class="tile-note">单资产上下限 · 不加杠杆不做空</div></div>';
    }

    viewsBox.addEventListener('input', function (e) {
      var t = e.target;
      if (!t.classList || !t.classList.contains('bl-lab-range')) return;
      var idx = Number(t.getAttribute('data-idx'));
      tilts[idx] = Number(t.value);
      render();
    });
    document.getElementById('bl-lab-reset').addEventListener('click', function () {
      tilts = views.map(function () { return 0; });
      var ranges = viewsBox.querySelectorAll('.bl-lab-range');
      for (var i = 0; i < ranges.length; i++) ranges[i].value = '0';
      render();
    });
    render();
  }

  function init() {
    if (!window.BL_CONFIG_URL) return;
    fetch(window.BL_CONFIG_URL).then(function (r) {
      if (!r.ok) throw new Error('HTTP ' + r.status);
      return r.json();
    }).then(boot).catch(function (err) {
      var root = document.getElementById('bl-lab');
      if (root) root.innerHTML = '<div class="notice">试算参数未加载：' + err.message + '</div>';
    });
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init);
  else init();
})();
