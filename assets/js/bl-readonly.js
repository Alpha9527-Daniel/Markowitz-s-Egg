/**
 * BL 只读页：展示已提交的目标权重与 CI 生成的调仓清单。
 * 不含任何滑块、不写 localStorage、不改 URL——调参只在 tools/bl-studio 本地进行。
 */
(function () {
  'use strict';
  var $ = function (id) { return document.getElementById(id); };
  function pct(x, d) { return (x * 100).toFixed(d === undefined ? 1 : d); }
  function signed(x) { return (x >= 0 ? '+' : '−') + Math.abs(x).toFixed(2); }
  // 观点强度对访客只显示三档中文，不暴露标准差（σ）术语
  function strengthText(t, label) {
    var a = Math.abs(t);
    if (a < 1e-9) return '中性 · 无观点';
    var isPair = label && label.indexOf('vs') >= 0;
    var side = t > 0 ? (isPair ? '偏多沪深300' : '超配') : (isPair ? '偏多科创50' : '低配');
    if (a < 0.25) return '略微' + side;
    if (a < 0.65) return '明确' + side;
    return '强烈' + side;
  }

  function render(cfg, d) {
    $('bl-asof').textContent = '设定 ' + d.set_at + ' · 数据截至 ' + d.as_of;

    $('bl-prior').innerHTML = cfg.assets.map(function (a) {
      return '<div class="tile"><div class="tile-label">' + a.name +
        '<span class="tile-sub">' + a.code + '</span></div>' +
        '<div class="tile-value">' + pct(a.weight_rp) + '<span class="tile-unit">%</span></div>' +
        '<div class="tile-note">风险平价先验 · 年化波动 ' + pct(a.vol) + '%</div></div>';
    }).join('');

    $('bl-views').innerHTML = d.views.map(function (v) {
      var t = v.tilt, cls = Math.abs(t) < 1e-9 ? '' : (t > 0 ? ' is-up' : ' is-down');
      var txt = strengthText(t, v.label);
      return '<div class="bl-view"><div class="bl-view-head">' +
        '<span class="bl-view-label">' + v.label + '</span>' +
        '<span class="bl-view-badge' + cls + '">' + txt + '</span></div></div>';
    }).join('');

    $('bl-bars').innerHTML = cfg.assets.map(function (a, i) {
      var w0 = a.weight_rp, w1 = d.target.weights[i], delta = w1 - w0;
      var cls = delta > 0.0005 ? 'up' : delta < -0.0005 ? 'down' : '';
      return '<div class="bl-row"><div class="bl-row-head">' +
        '<span class="bl-name">' + a.name + '</span>' +
        '<span class="bl-class">' + a.asset_class + '</span>' +
        '<span class="bl-delta ' + cls + '">' +
        (Math.abs(delta) < 0.0005 ? '＝先验' : signed(delta * 100) + 'pp') + '</span></div>' +
        '<div class="bl-track"><i style="width:' + pct(w1) + '%;background:' + a.color + '"></i>' +
        '<b style="left:' + pct(w0) + '%"></b></div>' +
        '<div class="bl-nums"><span>先验 ' + pct(w0) + '%</span><span>目标 ' + pct(w1) + '%</span></div></div>';
    }).join('');

    var eq = d.target.weights[0] + d.target.weights[1];
    $('bl-stats').innerHTML =
      '<div class="tile"><div class="tile-label">目标单边换手</div><div class="tile-value">' +
      d.turnover_pp.toFixed(2) + '<span class="tile-unit">pp</span></div>' +
      '<div class="tile-note">相对' + (d.baseline === 'prior' ? '风险平价先验' : '上一期目标') + '</div></div>' +
      '<div class="tile"><div class="tile-label">权益合计</div><div class="tile-value">' +
      pct(eq) + '<span class="tile-unit">%</span></div><div class="tile-note">沪深300 + 科创50</div></div>' +
      '<div class="tile"><div class="tile-label">观点行数</div><div class="tile-value">' +
      d.views.filter(function (v) { return Math.abs(v.tilt) >= 1e-9; }).length +
      '<span class="tile-unit">/ ' + d.views.length + '</span></div>' +
      '<div class="tile-note">其余回到先验</div></div>' +
      '<div class="tile"><div class="tile-label">设定日期</div><div class="tile-value" style="font-size:16px">' +
      d.set_at + '</div><div class="tile-note">下一次提交时更新</div></div>';

    $('bl-rebalance-tbody').innerHTML = d.actions.map(function (r) {
      var cls = r.side, txt = r.side === 'buy' ? '买入' : r.side === 'sell' ? '卖出' : '维持';
      return '<tr><td>' + r.name + '<span class="tbl-sub">' + r.code + '</span></td>' +
        '<td class="num">' + pct(r['from']) + '%</td>' +
        '<td class="num">' + pct(r.to) + '%</td>' +
        '<td class="num ' + cls + '">' + (Math.abs(r.delta_pp) < 0.05 ? '—' : signed(r.delta_pp)) + '</td>' +
        '<td class="' + cls + '">' + txt + '</td></tr>';
    }).join('');
    $('bl-turnover').textContent = '单边换手 ' + d.turnover_pp.toFixed(2) +
      'pp · 基准：' + (d.baseline === 'prior' ? '风险平价先验（首次）' : '上一期目标 ' + d.previous.set_at);

    $('bl-call').textContent = d.note;
    $('bl-basis').textContent = '口径：先验 Π = δ·Σ·w_rp，观点 Q = P·Π + tilt·σ_view（tilt 为标准化强度，页面按略微 / 明确 / 强烈三档展示），' +
      'Ω = τ·diag(PΣPᵀ)，后验 μ = Π + ΣPᵀ(PΣPᵀ+Ω)⁻¹(Q−PΠ)，' +
      '权重解带上下界的均值-方差问题并对偏离先验加惩罚 κ。' +
      '调参只在本地进行，提交 data/bl-target.json 后由流水线重算，目标未变时清单不重置。';
  }

  function init() {
    Promise.all([
      fetch(window.BL_CONFIG_URL).then(function (r) { if (!r.ok) throw new Error('参数 HTTP ' + r.status); return r.json(); }),
      fetch(window.BL_REBALANCE_URL).then(function (r) { if (!r.ok) throw new Error('清单 HTTP ' + r.status); return r.json(); })
    ])
      .then(function (a) { render(a[0], a[1]); })
      .catch(function (err) {
        if ($('bl-error')) $('bl-error').hidden = false;
        if (window.console) console.warn('[BL] 只读页加载失败：', err);
      });
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init);
  else init();
})();
