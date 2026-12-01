/**
 * dashboard.js — 看板页（宏观/固收/商品/配置）交互逻辑
 * - tab 页签切换
 * - KPI 卡片 + 图表网格渲染
 * 依赖：ECharts（CDN 引入）、charts.js 的 MECharts
 */
(function () {
  'use strict';

  // 黑金红：网格用 hairline，文字用骨白，金只给主序列
  const INK = '#f2eee4';
  const MUTED = '#9c9484';
  const AXIS = {
    axisLine: { lineStyle: { color: '#2a3038' } },
    axisLabel: { color: MUTED, fontSize: 11 },
    splitLine: { lineStyle: { color: '#1c222a', width: 1, type: 'solid' } },
  };
  const TOOLTIP = {
    trigger: 'axis',
    backgroundColor: '#141a21',
    borderColor: '#414a55',
    borderWidth: 1,
    textStyle: { color: '#d8d3c6', fontSize: 12 },
  };
  const LEGEND = {
    textStyle: { color: MUTED, fontSize: 11 },
    icon: 'roundRect',
    itemWidth: 10,
    itemHeight: 10,
  };
  const UP = '#f06057';
  const DOWN = '#46bf88';
  const ACCENT = '#ddba4e';

  function initChart(el, option) {
    if (!el || !window.echarts) return null;
    const chart = echarts.init(el);
    option.backgroundColor = 'transparent';
    chart.setOption(option);
    window.addEventListener('resize', () => chart.resize());
    return chart;
  }

  // ============ 图表类型生成器 ============

  // 阶梯线图（政策利率）
  function stepLineChart(cfg) {
    return {
      tooltip: TOOLTIP,
      legend: LEGEND,
      grid: { left: 50, right: 20, top: 40, bottom: 30 },
      xAxis: { type: 'category', data: cfg.x, ...AXIS, boundaryGap: false },
      yAxis: { type: 'value', name: cfg.yName || '%', ...AXIS, scale: true },
      series: cfg.series.map((s) => ({
        name: s.name,
        type: 'line',
        step: 'end',
        data: s.data,
        symbol: 'none',
        lineStyle: { width: 2 },
        itemStyle: { color: s.color },
        emphasis: { focus: 'series' },
      })),
    };
  }

  // 带状图（利率走廊 / 目标区间）
  function bandChart(cfg) {
    return {
      tooltip: TOOLTIP,
      legend: LEGEND,
      grid: { left: 50, right: 20, top: 40, bottom: 30 },
      xAxis: { type: 'category', data: cfg.x, ...AXIS, boundaryGap: false },
      yAxis: { type: 'value', name: cfg.yName || '%', ...AXIS, scale: true },
      series: cfg.series,
    };
  }

  // 折线图
  function lineChart(cfg) {
    return {
      tooltip: TOOLTIP,
      legend: LEGEND,
      grid: { left: 50, right: 20, top: 40, bottom: 30 },
      xAxis: { type: 'category', data: cfg.x, ...AXIS, boundaryGap: false },
      yAxis: { type: 'value', name: cfg.yName || '', ...AXIS, scale: true },
      series: cfg.series.map((s) => ({
        name: s.name,
        type: 'line',
        data: s.data,
        symbol: 'none',
        smooth: cfg.smooth !== false,
        lineStyle: { width: 2 },
        itemStyle: { color: s.color },
        areaStyle: s.area ? { opacity: 0.15 } : undefined,
        emphasis: { focus: 'series' },
      })),
    };
  }

  // 饼图 / 环形图
  function pieChart(cfg) {
    return {
      tooltip: { trigger: 'item', backgroundColor: 'rgba(15,23,42,0.95)', borderColor: '#334155', textStyle: { color: '#e2e8f0' } },
      legend: { bottom: 0, textStyle: { color: '#94a3b8' } },
      series: [{
        type: 'pie',
        radius: cfg.radius || ['40%', '70%'],
        itemStyle: { borderRadius: 6, borderColor: '#0f172a', borderWidth: 2 },
        label: { color: '#94a3b8' },
        data: cfg.data,
      }],
    };
  }

  // 周期矩阵（横轴时间，标注周期区间，各资产区间累计收益）
  function cycleMatrixChart(cfg) {
    return {
      tooltip: { ...TOOLTIP, trigger: 'axis' },
      legend: LEGEND,
      grid: { left: 50, right: 30, top: 40, bottom: 40 },
      xAxis: { type: 'category', data: cfg.x, ...AXIS },
      yAxis: { type: 'value', name: '累计收益(%)', ...AXIS },
      series: cfg.series.map((s) => ({
        name: s.name,
        type: 'line',
        data: s.data,
        symbol: 'none',
        smooth: true,
        lineStyle: { width: 2 },
        itemStyle: { color: s.color },
      })),
      // markArea 标注周期区间（两根竖线切割）
      ...(cfg.periods ? {
        series: cfg.series.map((s) => ({
          name: s.name,
          type: 'line',
          data: s.data,
          symbol: 'none',
          smooth: true,
          lineStyle: { width: 2 },
          itemStyle: { color: s.color },
        })),
      } : {}),
    };
  }

  // ============ tab 切换 ============
  function initTabs() {
    document.querySelectorAll('[data-dash-tabs]').forEach((container) => {
      const tabs = Array.from(container.querySelectorAll('.dash-tab'));
      // 面板是 tab 栏的兄弟节点，不能只在 tab 容器内部查找
      const scope = container.parentElement || document;
      const panels = Array.from(scope.querySelectorAll('[data-dash-panel]'));

      function activate(target, updateHash) {
        if (!target) return;
        tabs.forEach((t) => t.classList.toggle('dash-tab-active', t.dataset.tab === target));
        panels.forEach((p) => {
          p.style.display = p.dataset.dashPanel === target ? '' : 'none';
        });
        // 先让浏览器完成布局，再让容器内图表按真实尺寸重算
        requestAnimationFrame(() => {
          if (!window.echarts) return;
          const panel = panels.find((p) => p.dataset.dashPanel === target);
          if (!panel) return;
          panel.querySelectorAll('[data-chart-url], [data-chart]').forEach((el) => {
            const inst = window.echarts.getInstanceByDom(el);
            if (inst) inst.resize();
          });
        });
        if (updateHash && window.history.replaceState) {
          window.history.replaceState(null, '', '#' + target);
        }
      }

      tabs.forEach((tab) => {
        tab.addEventListener('click', () => activate(tab.dataset.tab, true));
      });

      // 支持 ?tab=cycle 与 #cycle 两种深链，刷新后仍停留在同一页签
      const queryTab = new URLSearchParams(window.location.search).get('tab');
      const fromHash = (window.location.hash || '').replace('#', '');
      const initial = queryTab || fromHash;
      if (initial && tabs.some((t) => t.dataset.tab === initial)) {
        activate(initial, false);
      }
      window.addEventListener('hashchange', () => {
        const next = (window.location.hash || '').replace('#', '');
        if (next && tabs.some((t) => t.dataset.tab === next)) activate(next, false);
      });
    });
  }

  // ============ 图表自动初始化 ============
  // 约定：凡是有 data-chart 属性的元素，根据 data-chart 类型用内嵌 JSON 初始化
  function initInlineCharts() {
    document.querySelectorAll('[data-chart]').forEach((el) => {
      try {
        const type = el.dataset.chart;
        const json = el.dataset.chartData || el.textContent;
        if (!json) return;
        const cfg = JSON.parse(json);
        let option;
        switch (type) {
          case 'step':
            option = stepLineChart(cfg);
            break;
          case 'band':
            option = bandChart(cfg);
            break;
          case 'line':
            option = lineChart(cfg);
            break;
          case 'cycle':
            option = cycleMatrixChart(cfg);
            break;
          default:
            option = cfg;
        }
        initChart(el, option);
      } catch (e) {
        console.error('Inline chart init failed:', e);
      }
    });
  }

  // ============ 从 JSON 文件加载图表 ============
  function initJsonCharts() {
    document.querySelectorAll('[data-chart-url]').forEach((el) => {
      const url = el.dataset.chartUrl;
      fetch(url)
        .then((r) => r.json())
        .then((option) => initChart(el, option))
        .catch((e) => console.error('Chart load failed:', url, e));
    });
  }

  document.addEventListener('DOMContentLoaded', function () {
    initTabs();
    initInlineCharts();
    initJsonCharts();
  });

  // 暴露给外部
  window.MEDashboard = {
    initChart,
    stepLineChart,
    bandChart,
    lineChart,
    pieChart,
    cycleMatrixChart,
    UP,
    DOWN,
    ACCENT,
  };
})();
