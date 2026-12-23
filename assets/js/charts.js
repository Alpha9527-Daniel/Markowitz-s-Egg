/**
 * charts.js — 全站图表加载的唯一入口
 *
 * 约定：所有图表都用 <div data-chart-url="/charts/...json"> 声明。
 * 没有图表容器的页面完全不加载 ECharts（约 628 KB）；有图表的页面才动态插入
 * 本地 bundle，加载完成后逐个 fetch option JSON 并初始化。
 *
 * 模板里的 /charts/... 是站点内根路径，站点挂在 baseURL 子路径下时不能直接 fetch；
 * head.html 注入的 <meta name="me-base"> 给出前缀，所有 URL 统一经 prefixed() 补全。
 *
 * 失败不再只写 console.error：ECharts 或 JSON 任一环节失败，容器里插入可见占位，
 * 读者能看出「这里本该有图」而不是面对一块空白。
 */
(function () {
  'use strict';

  var BASE = (function () {
    var m = document.querySelector('meta[name="me-base"]');
    var b = m ? (m.getAttribute('content') || '/') : '/';
    return b.charAt(b.length - 1) === '/' ? b : b + '/';
  }());

  // 只补同源根路径；外链、相对路径、已带前缀的原样放过，避免重复拼前缀
  function prefixed(url) {
    if (!url || url.charAt(0) !== '/' || /^(?:[a-z]+:)?\/\//i.test(url)) return url;
    if (BASE !== '/' && url.indexOf(BASE) === 0) return url;
    return BASE + url.slice(1);
  }

  var ECHARTS_URL = prefixed('/js/vendor/echarts.min.js');
  var instances = [];

  function version() {
    var meta = document.querySelector('meta[name="me-chart-v"]');
    return meta ? (meta.getAttribute('content') || '') : '';
  }

  // 只给同源相对路径的图表 JSON 追加版本指纹；外链和已带 query 的原样放过
  function withVersion(url) {
    var v = version();
    if (!v || /^(?:[a-z]+:)?\/\//i.test(url) || url.indexOf('?') !== -1) return url;
    var hash = url.indexOf('#');
    var stamp = '?v=' + encodeURIComponent(v);
    return hash === -1 ? url + stamp : url.slice(0, hash) + stamp + url.slice(hash);
  }

  function placeholder(el, message) {
    if (!el || el.querySelector('.chart-fallback')) return;
    var box = document.createElement('div');
    box.className = 'chart-fallback';
    box.setAttribute('role', 'status');
    box.textContent = message;
    el.appendChild(box);
  }

  // JSON 里存不了函数，而 ECharts 的 formatter 必须是函数。约定：formatter 写成字符串
  // "abs" 时换成取绝对值的函数。唯一用处是人口金字塔——男性用负值往左画，刻度和
  // 提示框不能把负号露出来。别的 formatter 字符串（"{value}%"）仍原样交给 ECharts 当模板。
  function absText(value) {
    var n = Number(value);
    return isNaN(n) ? String(value) : Math.abs(n).toLocaleString('zh-CN');
  }

  function absFormatter(p) {
    if (Array.isArray(p)) {                      // tooltip：params 数组
      var head = p.length ? (p[0].axisValueLabel || p[0].name || '') : '';
      return head + p.map(function (item) {
        return '<br/>' + item.marker + item.seriesName + '  ' + absText(item.value);
      }).join('');
    }
    return absText(p && typeof p === 'object' && 'value' in p ? p.value : p);
  }

  // 分时图的整点刻度：category 轴只有等距 interval，1 分钟数据跨午休时
  // 会落出 11:29 / 13:58 这种毛边。约定 "market-clock" 时只放行 A 股看盘常用的
  // 五个整点，其余返回空串（option 里配 interval: 0 让每根刻度都过一遍）。
  var CLOCK_LABELS = ['09:30', '10:30', '11:30', '14:00', '15:00'];

  function clockFormatter(value) {
    return CLOCK_LABELS.indexOf(String(value)) === -1 ? '' : String(value);
  }

  // 商品 COT 双轴图/持仓加速度的自定义 tooltip：带色点标记、名称左对齐、数值等宽右对齐。
  // 约定 formatter 写成 "cot-pos|<价格单位>" 或 "cot-osc"，由 revive 换成函数。
  function cotRow(item, text, unit, color) {
    return '<div style="display:flex;align-items:center;justify-content:space-between;gap:18px;line-height:1.85;">'
      + '<span style="display:inline-flex;align-items:center;">' + item.marker
      + '<span style="color:#d8d3c6;">' + item.seriesName + '</span></span>'
      + '<span style="font-family:Consolas,ui-monospace,monospace;font-variant-numeric:tabular-nums;color:' + color + ';">'
      + text
      + (unit ? '<span style="color:#a9a190;font-size:10px;margin-left:3px;">' + unit + '</span>' : '')
      + '</span></div>';
  }

  function cotValue(v, digits) {
    if (v === null || v === undefined || v === '-' || v === '') return '—';
    var n = Number(v);
    return isNaN(n) ? String(v) : n.toFixed(digits);
  }

  function cotPosFormatter(unit) {
    return function (params) {
      if (!params || !params.length) return '';
      var html = '<div style="font-size:10px;color:#a9a190;margin-bottom:5px;">' + params[0].axisValue + '</div>';
      params.forEach(function (item) {
        var isPrice = /价格$/.test(item.seriesName || '');
        html += cotRow(item, cotValue(item.value, 2), isPrice ? unit : '万手', isPrice ? '#8fb7dd' : '#f2eee4');
      });
      return html;
    };
  }

  function cotOscFormatter(params) {
    if (!params || !params.length) return '';
    var html = '<div style="font-size:10px;color:#a9a190;margin-bottom:5px;">' + params[0].axisValue + ' · RSI</div>';
    params.forEach(function (item) {
      html += cotRow(item, cotValue(item.value, 1), '', '#f2eee4');
    });
    return html;
  }

  // 美联储点阵图：悬停单个点显示年份、档位与该档人数（不弹系列名长条）
  function fedRate(v) {
    var n = Number(v);
    if (isNaN(n)) return String(v);
    return String(parseFloat(n.toFixed(3))) + '%';
  }

  function fedDotFormatter(p) {
    var d = (p && p.data) || {};
    var rate = d.rate;
    if (rate === undefined && p && p.value) rate = p.value[1];
    var year = String(d.year || '');
    var head = year === '长期'
      ? '更长周期 · 参与者预测'
      : (year ? year + ' 年末 · 参与者预测' : '参与者预测');
    var html = '<div style="font-size:10px;color:#a9a190;margin-bottom:4px;">' + head + '</div>';
    html += '<div style="display:flex;align-items:center;justify-content:space-between;gap:20px;line-height:1.8;">'
      + '<span style="display:inline-flex;align-items:center;">' + (p.marker || '')
      + '<span style="color:#d8d3c6;">目标区间中点</span></span>'
      + '<span style="font-family:Consolas,ui-monospace,monospace;font-variant-numeric:tabular-nums;color:#f2eee4;">'
      + fedRate(rate) + '</span></div>';
    if (d.count) {
      var text = '该档 ' + d.count + ' 人';
      if (d.total) text += ' / 共 ' + d.total + ' 人';
      if (d.median !== undefined && d.median !== null) text += ' · 年中位 ' + fedRate(d.median);
      html += '<div style="font-size:10px;color:#a9a190;margin-top:2px;">' + text + '</div>';
    }
    return html;
  }

  function revive(node) {
    if (!node || typeof node !== 'object') return;
    Object.keys(node).forEach(function (key) {
      var val = node[key];
      if (key === 'formatter' && val === 'abs') {
        node[key] = absFormatter;
        return;
      }
      if (key === 'formatter' && val === 'market-clock') {
        node[key] = clockFormatter;
        return;
      }
      if (key === 'formatter' && typeof val === 'string' && val.indexOf('cot-pos|') === 0) {
        node[key] = cotPosFormatter(val.slice(8));
        return;
      }
      if (key === 'formatter' && val === 'cot-osc') {
        node[key] = cotOscFormatter;
        return;
      }
      if (key === 'formatter' && val === 'fed-dot') {
        node[key] = fedDotFormatter;
        return;
      }
      revive(val);
    });
  }

  function fetchOption(url) {
    return fetch(withVersion(prefixed(url))).then(function (r) {
      if (!r.ok) throw new Error('HTTP ' + r.status);
      return r.json();
    });
  }

  // 切换维度（例如 RSI 1 周 / 1 月）时保留用户当前缩放的时间窗口
  function keepZoom(chart, option) {
    var current = chart.getOption().dataZoom || [];
    if (!Array.isArray(option.dataZoom) || !current.length) return option;
    option.dataZoom = option.dataZoom.map(function (z, i) {
      var c = current[i];
      return c ? Object.assign({}, z, { start: c.start, end: c.end }) : z;
    });
    return option;
  }

  function switchVariant(el, url) {
    if (!el) return Promise.resolve();
    if (!el._chart) { el._variantUrl = url; return Promise.resolve(); }
    if (el._optionUrl === url) return Promise.resolve();
    return fetchOption(url).then(function (option) {
      option.backgroundColor = 'transparent';
      revive(option);
      keepZoom(el._chart, option);
      el._chart.setOption(option, true);
      el._optionUrl = url;
    }).catch(function () { /* 切换失败保留当前图，不打断阅读 */ });
  }

  // 同一 data-chart-group 下的图（如 COT 净头寸与持仓加速度）用 echarts.connect
  // 联动十字线与缩放；同时支持 data-chart-switch 按钮组切换同一容器的另一份 option。
  function render(el) {
    var initial = el.getAttribute('data-chart-url');
    return fetchOption(initial)
      .then(function (option) {
        if (!window.echarts) throw new Error('图表引擎未就绪');
        option.backgroundColor = 'transparent';
        revive(option);
        var chart = window.echarts.init(el);
        var group = el.getAttribute('data-chart-group');
        if (group) chart.group = group;
        chart.setOption(option);
        el._chart = chart;
        el._optionUrl = initial;
        instances.push(chart);
        if (el._variantUrl && el._variantUrl !== initial) {
          var pending = el._variantUrl;
          el._variantUrl = null;
          return switchVariant(el, pending);
        }
      })
      .catch(function (err) {
        placeholder(el, '图表数据加载失败：' + (err && err.message ? err.message : String(err)));
      });
  }

  function initSwitchers() {
    var boxes = document.querySelectorAll('[data-chart-switch]');
    Array.prototype.forEach.call(boxes, function (box) {
      var target = document.getElementById(box.getAttribute('data-chart-switch'));
      if (!target) return;
      var tabs = Array.prototype.slice.call(box.querySelectorAll('[data-chart-variant]'));
      function select(btn) {
        if (btn.getAttribute('aria-selected') === 'true') return;
        tabs.forEach(function (b) {
          var on = b === btn;
          b.classList.toggle('is-active', on);
          b.setAttribute('aria-selected', on ? 'true' : 'false');
        });
        switchVariant(target, btn.getAttribute('data-chart-variant-url'));
      }
      tabs.forEach(function (btn) {
        btn.addEventListener('click', function () { select(btn); });
      });
      box.addEventListener('keydown', function (e) {
        if (e.key !== 'ArrowLeft' && e.key !== 'ArrowRight') return;
        var i = tabs.indexOf(document.activeElement);
        if (i < 0) return;
        e.preventDefault();
        var next = tabs[(i + (e.key === 'ArrowRight' ? 1 : tabs.length - 1)) % tabs.length];
        next.focus();
        select(next);
      });
    });
  }

  function loadEngine(nodes) {
    var script = document.createElement('script');
    script.src = ECHARTS_URL;
    script.async = true;
    script.onload = function () {
      if (!window.echarts) {
        nodes.forEach(function (el) { placeholder(el, '图表引擎加载失败'); });
        return;
      }
      Promise.all(nodes.map(render)).then(function () {
        var groups = {};
        instances.forEach(function (c) {
          if (!c.group) return;
          (groups[c.group] = groups[c.group] || []).push(c);
        });
        Object.keys(groups).forEach(function (g) {
          if (groups[g].length > 1) window.echarts.connect(g);
        });
        document.dispatchEvent(new CustomEvent('me:charts-ready'));
      });
      // 首屏轮播 / 窗口缩放后按真实尺寸重算
      window.addEventListener('resize', function () {
        instances.forEach(function (c) { c.resize(); });
      });
    };
    script.onerror = function () {
      nodes.forEach(function (el) {
        placeholder(el, '图表引擎加载失败，请检查 ' + ECHARTS_URL);
      });
    };
    document.head.appendChild(script);
  }

  function boot() {
    var nodes = Array.prototype.slice.call(
      document.querySelectorAll('[data-chart-url]')
    );
    if (!nodes.length) return; // 纯文章页：不加载 ECharts
    initSwitchers();
    loadEngine(nodes);
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', boot);
  } else {
    boot();
  }
})();
