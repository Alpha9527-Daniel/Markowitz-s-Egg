<p align="center">
  <img src="static/brand/markowitz-egg.png" alt="Markowitz's Egg" width="140" />
</p>

<h1 align="center">马科维兹的鸡蛋 · Markowitz's Egg</h1>

<p align="center">
  <b>以资产配置为核心的数据驱动投研博客</b> —— 用公开数据看宏观周期与大类资产，再落到组合构建、再平衡与风控。
</p>

<p align="center">
  <a href="https://alpha9527-daniel.github.io/Markowitz-s-Egg/"><img src="https://img.shields.io/badge/站点-在线预览-46bf88" alt="site"></a>
  <a href="https://github.com/Alpha9527-Daniel/Markowitz-s-Egg/actions"><img src="https://img.shields.io/github/actions/workflow/status/Alpha9527-Daniel/Markowitz-s-Egg/deploy.yml?label=build" alt="build"></a>
  <img src="https://img.shields.io/badge/Hugo-0.170-ff4088" alt="hugo">
  <img src="https://img.shields.io/badge/Python-3.11-3776ab" alt="python">
  <img src="https://img.shields.io/badge/data-公开数据自动刷新-3776ab" alt="data">
</p>

---

> ⚠️ **免责声明**：本站内容仅供个人学习与研究，**不构成任何投资建议**。市场有风险，投资需谨慎。

---

## 这是什么

一个**自用优先**的投研工作台，不是面向读者的财经自媒体。它把「读宏观 → 定周期 → 选资产 → 配权重 → 压风险」这条链，用公开数据做成**每天自动刷新**的看板，让判断有数据可查、有口径可溯、有证伪条件可复盘。

名字来自马科维茨（Harry Markowitz）的均值-方差模型与「鸡蛋不要放在一个篮子里」的朴素智慧。

## 六个栏目

| 栏目 | 英文 | 定位 |
|------|------|------|
| 📊 宏观 | Macro Vision | 周期、流动性、政策、利率环境——所有资产的定价底座 |
| 📈 权益 | Equity Research | 行业景气与拥挤、个股财务诊断、解禁、事件、产业链、科技信用 |
| 📉 固收 | Fixed Income | 利率债与信用债：底仓资产与收益确定性 |
| 🏭 商品 | Commodity | 能源与金属：通胀对冲与周期反转 |
| ⚖️ 配置 | Portfolio Strategy | 组合构建、再平衡与风控：BL 配置器、风险平价、真实 ETF 回测 |
| 💭 随想 | Investment Thoughts | 投资认知、交易心态、经验复盘与读书笔记 |

## 数据管线

数据侧是 **Python**（AKShare 等公开数据源），**GitHub Actions 每个工作日自动跑数、构建并发布**到 GitHub Pages。前端是 **Hugo + Tailwind CSS + ECharts**。

```
公开数据源 ──▶ scripts/update.py（唯一入口）
                 │  30+ 生成器，各自有缓存与降级兜底
                 ▼
             data/*.json ──▶ Hugo 模板 ──▶ 静态站点
```

**数据源**（节选）：国家统计局、中国人民银行、中国外汇交易中心、海关总署、中债估值、FRED、CFTC COT、EIA/NOAA、DTCC SDR、世界银行 WDI 等。

**设计原则**：

- 每个读数都标注数据边界与口径，**不拿价格走势硬凑结论**；
- 数据新鲜度自动巡检，超过容忍窗口只提示核验、不自动隐藏；
- 观点先写**证伪条件**，再写方向；过期未复核的自动降级为「观察」。

## 本地复现

```bash
# 1. 依赖
pip install -r requirements.txt
npm ci

# 2. 跑数据（离线读缓存，避免打网络）
python scripts/update.py --all --skip-network

# 3. 构建并预览
npm run build:assets
hugo serve
```

单模块更新用 `python scripts/update.py --bl` / `--bond` / `--cma` 等；完整参数见 `python scripts/update.py --help`。

## 提交历史说明

仓库提交遵循 Conventional Commits，但**两类提交要分开看**：

- `feat:` / `fix:` / `refactor:` —— **人工**的功能与修复，代表实质研究进展；
- `ci:` —— **机器人每日自动跑数**刷新数据（`ci: refresh market data`），不代表内容变化。

看到大量 `ci:` 刷屏是正常现象，它们只是「今天的数据又刷新了一遍」。

## License

本项目内容（文字、图表、数据口径）采用 [CC BY-NC-SA 4.0](https://creativecommons.org/licenses/by-nc-sa/4.0/) 许可：可署名转载、禁止商用、相同方式共享。代码部分见 [LICENSE](./LICENSE)。
