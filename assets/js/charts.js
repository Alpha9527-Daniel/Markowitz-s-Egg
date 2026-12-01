/**
 * charts.js — ECharts 初始化封装
 * 用于渲染 data-update 类型文章中的 chart_data JSON
 */
(function () {
  // 黑金红（与 assets/css/main.css 的 token 同源）
  window.MECharts = {
    // 红涨绿跌配色
    colors: {
      up: '#f06057',
      down: '#46bf88',
      accent: '#ddba4e',
    },
    // 初始化一个指定 id 的图表
    init: function (el, option) {
      if (!el || !window.echarts) return null;
      const chart = echarts.init(el);
      option.backgroundColor = 'transparent';
      chart.setOption(option);
      window.addEventListener('resize', () => chart.resize());
      return chart;
    },
    // 加载 JSON 数据并渲染
    load: function (el, url) {
      fetch(url)
        .then((r) => r.json())
        .then((option) => window.MECharts.init(el, option))
        .catch((e) => console.error('Chart load failed:', e));
    },
  };
})();
