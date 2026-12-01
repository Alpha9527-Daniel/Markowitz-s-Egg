/**
 * charts.js — 全站图表加载的唯一入口
 *
 * 约定：所有图表都用 <div data-chart-url="/charts/...json"> 声明。
 * 没有图表容器的页面完全不加载 ECharts（约 617 KB）；有图表的页面才动态插入
 * 本地 bundle，加载完成后逐个 fetch option JSON 并初始化。
 *
 * 失败不再只写 console.error：ECharts 或 JSON 任一环节失败，容器里插入可见占位，
 * 读者能看出「这里本该有图」而不是面对一块空白。
 */
(function () {
  'use strict';

  var ECHARTS_URL = '/js/vendor/echarts.min.js';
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

  function render(el) {
    var url = withVersion(el.getAttribute('data-chart-url'));
    fetch(url)
      .then(function (r) {
        if (!r.ok) throw new Error('HTTP ' + r.status);
        return r.json();
      })
      .then(function (option) {
        if (!window.echarts) throw new Error('图表引擎未就绪');
        option.backgroundColor = 'transparent';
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
