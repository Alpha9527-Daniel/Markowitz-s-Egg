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
      revive(val);
    });
  }

  function render(el) {
    var url = withVersion(prefixed(el.getAttribute('data-chart-url')));
    fetch(url)
      .then(function (r) {
        if (!r.ok) throw new Error('HTTP ' + r.status);
        return r.json();
      })
      .then(function (option) {
        if (!window.echarts) throw new Error('图表引擎未就绪');
        option.backgroundColor = 'transparent';
        revive(option);
        var chart = window.echarts.init(el);
        chart.setOption(option);
        instances.push(chart);
      })
      .catch(function (err) {
        placeholder(el, '图表数据加载失败：' + (err && err.message ? err.message : String(err)));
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
      nodes.forEach(render);
      // 首屏轮播 / 窗口缩放后按真实尺寸重算
      window.addEventListener('resize', function () {
        instances.forEach(function (c) { c.resize(); });
      });
      document.dispatchEvent(new CustomEvent('me:charts-ready'));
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
    loadEngine(nodes);
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', boot);
  } else {
    boot();
  }
})();
