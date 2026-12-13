/**
 * 构建自托管的定制 ECharts bundle。
 *
 * 站点用到 line / bar / scatter / heatmap / candlestick 五种图（candlestick 供
 * 个股诊断的 K 线），加上 markLine、markArea、dataZoom、tooltip、legend、grid、
 * title、visualMap 这些组件。完整 echarts.min.js 约 1 MB，按需注册后能砍掉一半以上，
 * 也不再依赖 jsdelivr CDN。
 *
 * 产物写到 static/js/vendor/，Hugo 会原样复制到 /js/vendor/；
 * 该文件被 .gitignore 忽略，由 npm run build:assets 在每次构建前生成。
 */
import { build } from 'esbuild';
import { mkdirSync, statSync } from 'node:fs';
import { dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

const root = resolve(dirname(fileURLToPath(import.meta.url)), '..');
const outfile = resolve(root, 'static/js/vendor/echarts.min.js');
mkdirSync(dirname(outfile), { recursive: true });

const entry = `
import * as echarts from 'echarts/core';
import { LineChart, BarChart, ScatterChart, HeatmapChart, CandlestickChart } from 'echarts/charts';
import {
  TitleComponent, TooltipComponent, LegendComponent, GridComponent,
  DataZoomComponent, DataZoomInsideComponent, DataZoomSliderComponent,
  MarkLineComponent, MarkAreaComponent, MarkPointComponent,
  VisualMapComponent, VisualMapContinuousComponent, VisualMapPiecewiseComponent,
  DatasetComponent, TransformComponent,
} from 'echarts/components';
import { CanvasRenderer } from 'echarts/renderers';

echarts.use([
  LineChart, BarChart, ScatterChart, HeatmapChart, CandlestickChart,
  TitleComponent, TooltipComponent, LegendComponent, GridComponent,
  DataZoomComponent, DataZoomInsideComponent, DataZoomSliderComponent,
  MarkLineComponent, MarkAreaComponent, MarkPointComponent,
  VisualMapComponent, VisualMapContinuousComponent, VisualMapPiecewiseComponent,
  DatasetComponent, TransformComponent,
  CanvasRenderer,
]);

// 页面代码（charts.js / hero-bar 轮播）都用全局 echarts
window.echarts = echarts;
`;

await build({
  stdin: {
    contents: entry,
    resolveDir: root,
    sourcefile: 'echarts-entry.js',
    loader: 'js',
  },
  bundle: true,
  minify: true,
  format: 'iife',
  target: ['es2018'],
  outfile,
  logLevel: 'warning',
});

const kb = (statSync(outfile).size / 1024).toFixed(1);
console.log(`ECharts 定制 bundle → static/js/vendor/echarts.min.js (${kb} KB)`);
