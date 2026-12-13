# 马科维兹的鸡蛋 · Markowitz's Egg

以**资产配置**为核心的数据驱动投研博客。技术栈：Hugo + Tailwind CSS + ECharts + Decap CMS，托管于 GitHub Pages。

> 免责声明：本站内容仅供学习研究，不构成任何投资建议。市场有风险，投资需谨慎。

---

## 目录结构

```
blog/
├── archetypes/            # 内容模板（default / data-update / thought）
├── assets/
│   ├── css/main.css       # Tailwind 入口 + 自定义样式（颜色 token 唯一来源）
│   └── js/charts.js       # 图表加载唯一入口：按需载入 ECharts + fetch option JSON
├── content/               # 内容（六个一级栏目）
│   ├── macro/             # 宏观（周期/利率/流动性/贸易/汇率/人口）
│   ├── equity/            # 权益研究（指数速览/行业洞察/个股诊断/解禁速览/事件驱动/产业链拆解）
│   ├── bond/              # 固收（利率研判/信用观察）
│   ├── commodity/         # 商品（能源/金属/另类资产）
│   ├── allocation/        # 配置（配置框架/组合回测/配置测验/BL 配置器）
│   ├── thoughts/          # 随想（手动深度文章）
│   ├── write/             # 本地写作台（线上只读降级）
│   └── about.md           # 关于
├── data/                  # 站点读数：market-snapshot（首页 KPI）、cycle-matrix、money-credit、
│                          #   industrial、macro-indicators、liquidity、money-flow（货币/社融/存款）、
│                          #   real-rates、bond、commodity、
│                          #   commodity-axis、allocation、sample-portfolios（首页样本组合）、
│                          #   trade、trade-detail（进出口细项）、fx、population、policy-rates、
│                          #   unlock、industry（行业总览快照）、
│                          #   stock-diagnosis（-index/-list 配套）、events（事件日历）、
│                          #   chain-spec（产业链人工清单）、chain（环节快照）、
│                          #   bl-config（BL 参数）、bl-target（本机提交的目标，流水线只读）、
│                          #   bl-rebalance（CI 生成的调仓清单）、freshness
├── layouts/               # 主题模板
│   ├── _default/          # baseof / list / single
│   ├── bond/              # 固收概览 + rate/credit 子页
│   ├── commodity/         # 商品概览 + energy/metal/alternatives 子页
│   ├── allocation/        # 配置概览 + framework/backtest/quiz/bl 子页
│   ├── thoughts/          # 随想列表 + essay/book 子页（带标签云、空状态）
│   ├── macro/             # 宏观看板与六个专题页
│   ├── equity/            # 权益看板与五个专题页
│   ├── indices/           # 指数详情页（不上导航，只从权益顶部四张卡进）
│   ├── write/             # 本地写作台
│   └── partials/          # head/nav/hero-bar/freshness-banner/tile/board-cell/model-cards/
│                          #   equity-index-cards/timeline-item/trail-strip/section-tabs/
│                          #   signal-tag/thought-card/footer/chart-embed/stage-matrix/industry-cell
├── scripts/               # Python 数据管线
│   ├── update.py          # 主入口（--all / 分模块如 --chain --bl --portfolios / --skip-network / --allow-stale）
│   ├── launch_blog.pyw    # 桌面启动器（--tool bl / --tool write，复用已运行服务）
│   ├── bl_studio.py       # BL 本机调参台（127.0.0.1:8765，滑块 → 写 bl-target.json）
│   ├── write_server.py    # 随想写作与发布服务（127.0.0.1:1777）
│   ├── fetchers/          # 采集层（统一 cached_table / tag_meta 降级登记）
│   ├── generators/        # 派生层（图表 option、周期矩阵、回测、新鲜度、BL 目标/清单）
│   ├── utils/             # config / pipeline（缓存与执行报告）/ json_io（压缩原子写）
│   ├── build-echarts.mjs  # 定制 ECharts bundle（esbuild 按需注册）
│   └── audit.mjs          # 桌面两档宽度的页面巡检（Puppeteer）
├── tools/
│   └── bl-studio/         # BL 本机调参台页面（Hugo 不构建，只在本地打开）
├── tests/                 # 纯函数单测（115 项，python -m unittest discover -s tests -v）
├── static/
│   ├── admin/             # Decap CMS 后台（仅本地，构建后从 public 移除）
│   ├── allocation/        # BL 参数与清单副本（data/ 不发布，前端 fetch 这份）
│   ├── brand/             # 站点图标（svg / png / ico）
│   ├── charts/            # 自动生成的图表 JSON（紧凑格式）
│   ├── equity/            # 行业看板与个股诊断的前端数据（data/ 的 web 副本）
│   └── js/vendor/         # build:assets 生成的 echarts.min.js（gitignore，不入库）
├── hugo.toml              # 站点配置（栏目/作者/品牌）
├── tailwind.config.js     # 只留字体与插件；颜色 token 不在此重复定义
├── package.json           # build:css / build:assets
└── .github/workflows/
    ├── deploy.yml         # 工作日定时跑数 + 测试 + 构建 + 发布
    └── ci.yml             # PR / 非 main 分支的测试 + 构建校验
```

---

## 一、本地预览

前置：安装 [Hugo](https://gohugo.io/installation/)（extended 版）、[Node.js](https://nodejs.org/)、[Python 3.11+](https://www.python.org/)。

```bash
cd blog
npm install                 # 安装 Tailwind / ECharts / esbuild / Puppeteer
npm run build:assets        # 编译 Tailwind CSS + 生成定制 ECharts bundle
hugo server -D              # 启动本地预览，打开 http://localhost:1313
```

> 每次修改 `assets/css/main.css`、模板里的 Tailwind 类，或 `scripts/build-echarts.mjs`
> 的组件清单后，需重新 `npm run build:assets`。`static/js/vendor/echarts.min.js`
> 不入库，靠这条命令生成；缺了它，页面上的图表会显示可见的失败占位而不是空白。
> 没有图表容器的页面不加载 ECharts（约 628 KB），图表 JSON 带按构建日期翻版的 `?v=` 指纹。

### 工程校验

```bash
python -m unittest discover -s tests -v              # 115 项纯函数测试
npm run build:assets                                  # CSS + 定制 ECharts
hugo --minify                                         # 生产构建
node scripts/audit.mjs                                # 需先起 hugo server；自动定位 Chrome，1280/1920 两档
python scripts/update.py --skip-network --all --allow-stale   # 离线全量跑数
```

`.github/workflows/ci.yml` 在 PR 上跑前三条；`deploy.yml` 在 main / 工作日定时跑数后
执行完整链（`python scripts/update.py --all --allow-stale`）。线上带 `--allow-stale`：
接口临时失败但命中旧缓存时只在日志记一条降级、不中断部署；完全没有数据（`missing`）
或步骤崩溃（`error`）仍会非 0 退出，拦住「带着半套空数据上线」。要改回严格模式，
去掉该参数即可（任何降级都会失败）。

---

## 二、部署到 GitHub Pages

仓库：`Alpha9527-Daniel/Markowitz-s-Egg`（不是 `username.github.io` 的特殊仓库，所以站点带仓库路径）。

- **站点地址**：`https://alpha9527-daniel.github.io/Markowitz-s-Egg/`，`hugo.toml` 的 `baseURL` 已同步带 `/Markowitz-s-Egg/` 后缀；换仓库名或自定义域名必须同步改，否则全站链接会错。
- **推送**：`git remote add origin github-alpha:Alpha9527-Daniel/Markowitz-s-Egg.git` → `git push origin main`。本机 `~/.ssh/config` 的 `github-alpha` 别名指向 `id_ed25519_alpha`（账号 Alpha9527-Daniel）；全局 `url.https://github.com/.insteadof git@github.com:` 会把普通 SSH 形式重写成 HTTPS，所以必须用这个别名。
- **提交身份**：仓库本地配置 `AlphaDaniel <322848325+Alpha9527-Daniel@users.noreply.github.com>`（GitHub noreply 私密邮箱，不暴露真实地址）。
- **Pages**：仓库 Settings → Pages → Source 选 `gh-pages` 分支 → Save。`deploy.yml` 用 `peaceiris/actions-gh-pages@v4` 把 `public/` 推到 `gh-pages`。
- **自动跑数**：`deploy.yml` 在 push main、每个工作日北京时间 18:00（UTC 10:00）和手动触发时运行：`npm run build:assets` → 单测 → `python scripts/update.py --all --allow-stale` → 回写 `data/`、`static/charts/`、`static/equity/diagnosis/data/`、`static/allocation/` → `hugo --minify` → 移除 `public/admin` → 发布。事件日历的自动抓取也在这个流程里，失败时降级缓存。
- **本机自动推送**：BL 调参台保存目标、随想写作台点「发布」，都只提交各自文件并 push 到 `origin/main`；没有远端时明确提示「尚未上线」，不会假装发布成功。
---

## 三、后台发文（Decap CMS，仅本地）

**后台不再公开部署。** `/admin/` 已从公开产物中移除（`deploy.yml` 构建后执行 `rm -rf public/admin`），访客打不到后台，也不存在「别人在你的博客发随想」的入口。发文一律走本地写作台（下一节方式 A）或命令行，写完 `git commit` + `git push` 由流水线发布。

`static/admin/` 与 `static/admin/config.yml` 保留，只在本地 `hugo server` 下可用，是备选的本地编辑方式：

```bash
npx decap-server                 # 本地 OAuth 代理，终端保持开着
hugo server                      # 另开一个终端
# 浏览器打开 http://127.0.0.1:1313/admin/
```

配置里 `local_backend: true` + `backend.name: github`，本地编辑经 decap-server 落到仓库；`publish_mode: editorial_workflow` 保留。因为后台不进公开产物，`backend.base_url` 那个占位符无需再配 OAuth 网关——线上没有登录入口，本地也不需要。

后台左侧集合列表与栏目目录一一对应，例如「宏观 · 周期矩阵」对应 `content/macro/cycle/`。随想文章对应「随想文章」集合。

---

## 四、日常发文

### 方式 A：写作台（本地，推荐）

双击桌面「随想撰写发布」，浏览器自动打开 <http://127.0.0.1:1313/write/>（写作服务 1777 与 Hugo 1313 按需拉起）。原来的「启动马科维兹的鸡蛋」仍只打开首页，三条入口互不影响。

- 左边是清单（按日期倒序，可搜标题和标签），右边是编辑器：标题、日期、文件名、标签、摘要各一格，正文用 Markdown。
- 工具栏：`H2` / `H3` 打小标题，粗体、斜体、引用、列表、链接、分隔线；「预览」看渲染结果，「大纲」看全文结构。
- `⌘/Ctrl + S` 保存，文件写到 `content/thoughts/YYYY-MM-DD-slug.md`，Hugo 热更新，标签自动成链。
- 保存走本地服务 `scripts/write_server.py`（只监听 `127.0.0.1:1777`，桌面启动器会自动拉起）。服务没开也能写：正文暂存在浏览器里，可复制或下载成 `.md` 再放进 `content/thoughts/`。
- 写完点底部「发布到博客」：**先保存、再确认发布**。服务端只 `git add` 这一篇的 Markdown，提交说明取 `随想：<标题>`；工作区里其他改动（例如 `data/bl-target.json`）不会被顺带提交。仓库配了 `origin` 就 push 上线，没配则只提交本地并明确提示「尚未上线」——公开站更新要等 push 后流水线构建。`GET /api/publish/status` 返回远端、分支、未提交数与上次发布结果。

> **线上只读**：GitHub Pages 只发静态文件，跑不了这个写服务。所以别人打开线上的 `/write/` 时，页面会显示「本地写作台，线上只读」的提示条；他们在里面他们看不到「发布」按钮和「BL 观点调参」互链，敲的字只落在自己浏览器的草稿里，不会进仓库。

### 方式 B：命令行

```bash
python scripts/new_thought.py --title "为什么我不预测点位" --tags 认知,风险
```

### 方式 C：本地 Decap CMS

见上一节：`npx decap-server` + `hugo server` 后访问 `http://127.0.0.1:1313/admin/`。线上没有这个入口。

---

## 五、换色与主题

- 页面配色集中在 `assets/css/main.css` 顶部的 `:root`：黑（`--void` / `--surface`）、骨白文字（`--ink`）、金（`--gold`）、红（`--red`），涨跌色 `--up` / `--down`。
- **线与字分两档**：`--gold` / `--red` 是深底色，只做描边、填充、按钮底；正文和数字用 `--gold-ink`（`#ebcd7c`，12.9:1）和 `--red-ink`（`#f06057`，6.2:1）。想再调对比度，改这两个 `*-ink`，别动 `--gold` / `--red`，否则面积色会跟着一起发白。
- 图表配色：新图由 `scripts/generators/chart_gen.py` 的常量给；历史 JSON 用 `python scripts/theme_charts.py` 一次性迁移（幂等）。
- **资产相关性**：`scripts/generators/correlation.py` 读本地 ETF 缓存算 60 日收益相关矩阵，输出 `static/charts/allocation/correlation.json` 与 `data/allocation.json` 的 `correlation` 段；已挂进 `update.py --allocation`，不联网。色阶是手写的（ECharts 的 visualMap 在 heatmap 上按维度索引着色，同值不同格会串色）。
- **库存（基钦）周期**：两轴定义收在 `scripts/generators/inventory.py`，图和文字共用一套，避免各写一遍后漂移。需求轴是营业收入**单月**同比的 3 个月均值——累计同比自带年内衰减（年初高、年末低），散点会被一条季节性斜带盖住；单月口径由累计值相减得到，先用 3 倍 MAD 缩尾压掉基数修订造成的尖峰。四象限按两轴的历史中位数分割，不用 0：存货同比长期为正，以 0 分割等于永远站在「高库存」一侧。阶段看方向（3 个月变动），位置看水平（相对中位数），两者不一致时以方向为准，页面会把错位写出来。
- **全球利率层**：美债 10Y 实际利率（FRED `DFII10`）与 10Y 盈亏平衡通胀（`T10YIE`）走 FRED 的 CSV 直出，免 key；中美利差用 akshare 的中美国债收益率配对表，同一张表同一天同一个收盘时点。两个坑：① 这台机器上 `requests` 走系统代理会稳定 ReadTimeout，而 `curl` 走同一条隧道 1 秒返回，所以抓取走子进程 curl；② 带自定义 `-A` UA 的 curl 会被 FRED 限流卡满超时（rc=28，0 字节），必须不带 UA。实际利差要求名义与实际落在**同一个交易日**（inner join，不 ffill），否则读者拿 `名义 = 实际 + 通胀差` 会算不平。中国没有 TIPS，中国实际利率用 10Y − CPI 近似，CPI 按次月中旬生效，避免用当月未公布的数据。
- **行业观测看板（Industry-Insight）**：整页搬进站点，不再 iframe 嵌别人。页面是 `layouts/equity/industry/list.html`——一个**不带站点外壳的完整 HTML**（没有 `{{ define "main" }}`，所以 `baseof` 不参与），路由在 `/equity/industry/`，侧栏底部有回权益的入口。前端与数据在 `static/equity/industry/`：`app.js`、`style.css`、`local.css`、`data/{latest,dates,etf,news}.json` + `data/daily/YYYYMMDD.json`（89 天）+ `data/history/<code>.json`（31 个行业）。**本站的改动只写 `local.css`**（窄屏折叠侧栏、顶栏折行、回链），不写进 `style.css`——`--ii-code` 会用上游文件整份覆盖 `style.css`，写在里面的补丁会被静默冲掉，手机上立刻横向溢出而且不报错。覆盖后 `_patch_css()` 还会把 Google Fonts 的 `@import` 和字体栈重打一遍。
  `app.js` 里写死了 `var DATA = 'data/'`，页面在 `/equity/industry/` 时正好解析到 `/equity/industry/data/`——**所以前端代码一行没改**，只动了三处：① 删掉 `@import` 的 Google Fonts（取不到会拖住整份样式表，且本站一直不发外部字体请求），等宽字体补了 Cascadia/Consolas 系统栈；② 窄屏补丁（`@media (max-width: 900px)`：侧栏收起、顶栏折行、表格自己横向滚）写在 `local.css` 里，不碰上游 `style.css`——上游按桌面设计，390px 下整页会横向溢出；③ 侧栏底部加 `← 权益` 回链。桌面端观感与上游一致。
  数据由 `python scripts/update.py --industry-insight` 同步（读上游 Pages，**daily 只增不改、history 每次覆盖**，`--ii-code` 连前端一起覆盖、`--ii-prune` 清掉归档窗口外的快照）。已挂进 `--all`，拉不到只告警不中断。上游自己的 Actions 每天 06:00 更新，这边跟着搬。
  **旧的自动报告链路已停**（2026-11-29）：`update.py` 不再生成 `content/equity/industry/YYYY-MM-DD.md` 与那三张图，`--industry` 只留作提示入口：打印停用说明后退出（老脚本跑过来能看到该换成什么，而不是一句 `unrecognized arguments`）。看板自带 89 天日期切换，按日归档的旧文章没有增量价值。历史文章 `/equity/industry/2026-11-22/` 与 `static/charts/equity/` 下三张图已于 2026-11-29 一并下架；旧的抓取脚本 `scripts/fetchers/industry_data.py` 与其缓存 `.cache/data/industry_cache/` 同批删除。权益页那条"历史报告"链接是 `.RegularPages` 动态遍历，没有页面时整段不渲染，将来若再挂文章会自动出现。**`update.py` 现在对 `content/` 只读**：`update_macro` 不再写 `content/macro/dashboard/YYYY-MM-DD.md`（该目录连同两篇旧快照已于 2026-11-29 下架，`/macro/` 自己就是看板），`generators/markdown_gen.py` 已删除。脚本落盘的只有 `data/*.json`（站点读数）与 `static/charts/*.json`（图表 option），文章一律手写——自动产出的按日快照没有增量价值，还会把栏目列表冲成一串同标题的日期。
- **首页（`layouts/index.html`）**：四块，从上到下——首屏、栏目、概览、随想。首屏（`partials/hero-bar.html`）分左右两栏：左边约 2/3 是一个窗口，按 7 秒轮播四张图——「普林格六阶段」（表）、`/charts/macro/quadrant.json`（增长 × 通胀）、`/charts/macro/money-credit-compact.json`（货币 × 信用）、`/charts/macro/inventory-quadrant-compact.json`（库存周期：营收 × 产成品存货）；日期旁一排气泡指示当前位置，页签和气泡都能点。**结论跟着当前视图走**：轮播到哪张，下面那句就只说那张的结论（六阶段的阶段名 + 逻辑 / 象限的落点 + 占优资产 / 货币-信用两轴读数 + 象限含义 / 库存的点位与方向），四句叠在同一个 grid 格里，高度恒等于最长那句，切换时不跳。右边 1/3 是样本组合同区间回测表（上证综指全收益 / 国债 10Y / 黄金 / 风险平价 / 60-40 / Black-Litterman 占位）。所有视图都叠在同一个 grid 格子里只淡出不隐藏（`visibility` 而非 `display:none`），这样 ECharts 初始化时量得到真实尺寸；四个 pane 的「图 + 图注」高度配平在同一档（341px），轮播时窗口不抖。首屏不再摆四个模型的并列读数——需要分歧细节的去 `/macro/cycle/`。「概览」是四行四栏，`layouts/partials/board-cell.html` 渲染单格：宏观（CPI / PPI / PMI / 信用脉冲）、股权（ERP、ERP 5 年分位、风险平价权重、风险贡献）、债券（10Y、期限利差 10Y−2Y、信用利差 AA、中美 10Y）、商品（金 / 油 / 铜、商品价格指数 6 个月）。数字全部取自现成 JSON 字段，模板里不做派生计算，口径跟着各数据文件走。页面面向专业读者，不放"怎么看这个站"的导览文案。
- **固收 / 商品 / 配置 / 随想（2026-12-13）**：四个板块概览统一成宏观看板的骨架——`page-head`（标题 + 英文副题 + 导语）→ `section-tabs` → `section-head` + `tile-grid` 读数 → `sheet` 图表（标题只放 sheet 头，图内不重复画）→ `ov-call` 结论。子栏目也各自有 list 布局，不再因为找不到 `layouts/<section>/<sub>/list.html` 而回落到父级概览：固收拆「利率研判 / 信用观察」，商品拆「能源 / 金属 / 另类资产」，配置拆「配置框架 / 组合回测 / 配置测验 / BL 配置器」，随想拆「认知随笔 / 读书笔记」。没有可靠日频数据的另类资产（REITs、商品 CTA）明确写研究边界，不画假净值。
- **配置测验（`/allocation/quiz/`，2026-12 新增）**：十道题（年龄/收入稳定性/结余率/期限/负债/备用金/经历/亏损反应/收入相关性/偏好）→ 0–30 分 → 五档风险等级 → 大类权重（权益/固收/黄金），再接目标缺口测算：本金 + 月投入 + 年限 + 目标 → 低/中/高三档情景下的期末金额、缺口与「需要的月投入」。**收益率三档是情景假设而非预测**，页面用「情景」而非「预期」措辞；金额用月复利、按风险档给区间。答案与目标参数写进 URL（`?a=...&p=...&m=...&n=...&t=...`），可分享同一个结果。全部前端计算，无后端。
- **BL 配置器（2026-12 重构：本机调参 + 公开只读）**：双击桌面「BL 观点调参」直达本机调参台（8765）；风险平价做先验，观点只负责调整。四个滑块 = 权益 / 固收 / 商品 / 「沪深300 − 科创50」，单位是 σ：0 表示没有观点，后验权重必须与先验逐位相同（这是算法自检）；±1 表示认为该判断能兑现约 1σ。算式：Π = δ·Σ·w_rp → Q = P·Π + tilt·σ_view → Ω = τ·diag(PΣPᵀ) → μ = Π + ΣPᵀ(PΣPᵀ+Ω)⁻¹(Q−PΠ) → 带上下界的均值-方差求解。**调参只在本地**：`python scripts/bl_studio.py` 起一个只监听 `127.0.0.1:8765` 的服务，打开 `tools/bl-studio/index.html`，滑块调完点「保存为目标」写 `data/bl-target.json`（权重由服务端 `solve_views` 算，前端不传权重）；`--check` 只自检零观点还原先验。公开页 `/allocation/bl/` 只读，只 fetch `bl-config.json`（先验）与 `bl-rebalance.json`（清单），不含交互代码。提交目标后 CI 的 `--bl` 产出调仓清单：对比上一次提交的目标（首次用风险平价先验）算每项买卖百分点与单边换手，`data/bl-target.json` 流水线只读不写；目标未变时沿用上一期清单，不因每日行情刷新而把差额清零。数据侧 `fetchers/allocation_data.py::fetch_bl_panel`（四资产 ETF，三年）与 `generators/bl_config.py` / `generators/bl_target.py`，`python scripts/update.py --bl`（`--all` 已覆盖），产物 `data/bl-config.json` + `static/allocation/bl-config.json`、`data/bl-rebalance.json` + `static/allocation/bl-rebalance.json`（Hugo 不发布 `data/`，前端 fetch 静态副本）。三个口径坑：① 债券年化波动只有 0.8%，纯均值-方差会把任何一点收益差放大成角点解，求解时对偏离先验加二次惩罚 κ=1.5；② 588000 在 2026-11-27 有 +17.4% 的跳空（超出 ETF 10% 涨跌幅限制，属复权口径异常），日收益按 ±10.5% 截尾并把截尾数量写进 payload；③ 零观点不能靠求解器"收敛到"先验，要直接返回先验，否则浮点误差在平坦方向上能放大出半个百分点。
- 改完 CSS 要重编译 Tailwind：`npx tailwindcss -i ./assets/css/main.css -o ./assets/css/main.built.css --minify`。

---

## 六、接入自动数据管线

当前 `scripts/` 下是**骨架**，已预留 `update.py` 主入口与 `utils/config.py` 配置。你可复用已有的数据脚本：

- **行业洞察**：整页搬进站点，见上文「行业观测看板」；数据用 `python scripts/update.py --industry-insight` 从上游 Pages 同步（`--all` 也会顺带跑一次）。本站不再自己抓行业数据、不再生成按日归档的报告。
- **个股诊断**（`/equity/diagnosis/`，2026-12 新增）：输入 6 位代码 / 简称搜索，首屏默认 `000001.SH`。首屏三张图——近十年蜡烛图（前复权日K，左轴）+ PE_TTM（右轴）、股息率走势；下方是财报健康度（陈杰森排雷框架的可量化部分）。数据管线 `fetchers/stock_diagnosis.py` + `generators/stock_diagnosis.py`，`python scripts/update.py --stock 000001.SH 600519.SH ...`（不带代码默认 000001）。**静态站无法实时抓任意代码**：搜索只在已生成股票间切换，未生成的会提示运行该命令；`data/stock-list.json`（5583 只代码-名称表）供前端 datalist 联想，`static/equity/diagnosis/data/<code>.json` 是 `data/` 数据的 web 副本（Hugo 不发布 `data/`，前端 fetch 不到，必须另存一份）。数据源五个坑：
  - 日线走新浪 `stock_zh_a_hist_sina`（带 sh/sz 前缀），**东财 push2 的 `stock_zh_a_hist_em` 常限流**；百度股市通 `stock_zh_valuation_baidu` 给 PE_TTM（近十年）。
  - **个股股息率历史接口已下线**（乐咕 `stock_a_indicator_lg` 移除）：用分红明细「每 10 股派息 ÷ 10」滚动 12 个月，除以当日**不复权**收盘价自算；`stock_a_gxl_lg` 是全 A 股息率，不是个股的，别混。
  - 财报三表用新浪 `stock_financial_report_sina(symbol="sz000001", indicator="资产负债表")`（注意参数是 symbol 不是 stock）；财务摘要 `stock_financial_abstract` 给 ROE/现金流/扣非等现成指标。季度数据是年初至今累计，同比必须同年同期比。
  - 质押率用东财 `stock_gpzy_pledge_ratio_em(date=)` 全市场快照按代码筛，**接口间歇性返回 None**：按交易日往前找、单日失败继续，最多 8 天；失败就留 None 让前端显示「暂缺」。
  - 健康度五项核心：应收/营收>50%、经营现金流/净利<30%、扣非/净利<50%、商誉/净资产>30%、质押率>80%。审计意见、四季度调节、保理出表等定性项拿不到，只写进 note，不假装能算。银行天生高应收/低现金流，note 里明确行业差异。
  - **行业标注**：申万一级行业，`data/stock-industry.json`（4901 只 code→行业固化表）随仓库提交，CI 直接读表，不联网。`python scripts/update.py --rebuild-industry` 用 `index_first_info_sw` + `index_stock_cons` 抓 31 个行业成分反查重建（约 20 秒，不依赖东财 push2），手工维护、季度更新一次即可。
  - **CI 固化**：所有 AKShare 调用统一走 `fetchers/stock_diagnosis.py::_call_with_retry`（指数退避重试 3 次，质押 2 次），接口清单/参数/口径固定在模块级 `SOURCES` 契约里，升级 akshare 后按表逐项回归。`deploy.yml` 的 `--all` 已覆盖个股诊断，`persist` 步骤额外 `git add static/equity/diagnosis/data`（前端 fetch 的 payload 副本不在 `data/` 下，漏 add 会导致线上切换股票读旧数据）。
  - **结论措辞合规**：健康度结论只描述触线项数（`summary.score` 为「单项触线/多项触线/接近阈值/未见触线」），`summary.level`（ok/warn/danger）单独给前端判色，与文案解耦；「回避/警惕/稳健」等带行动建议的词已移除。测试 `tests/test_equity_new.py::WordingTest` 把推荐词列为禁词防回归。
- **事件驱动**（`/equity/events/`）：未来 180 天大事件时间轴（宏观政策/科技产业/消费假日/财报窗口/行业主题五类，可按类别与影响度筛选），呼应「珠海航展→航空股拉升」式的主题催化。数据分两层。人工层：日期来自官方公告与主办方（2026-12-08 核实）：节假日依国务院 2027 放假安排、FOMC 依美联储 2027 日程、CES/MWC/GTC/COMPUTEX 依主办方。自动层由 `fetchers/event_feed.py` 抓华尔街见闻财经日历（接口同源 AKShare `macro_calendar_ws`，底层是 Unix 秒范围查询，约 0.3 秒/日），只留 3 星以上、4 星不限地区、3 星限中美欧，落 `.cache/event_feed.json`；`generators.event_calendar.fuse_feed` 按标题指纹与人工清单及彼此去重（跨日只留最早），4 星→高、3 星→中，关键词归类到五类并给宽口径板块，卡片标「抓取」、逻辑用接口 foresight 原文——不冒充人工核实的板块判断。抓取失败或 `--skip-network` 时降级用缓存，连缓存都没有就只出人工清单，绝不把空结果当成功。`python scripts/update.py --events`（`--all` 已覆盖，CI 每日自动跑）。「确定/惯例/待定」三级确定性显式标注，不预测涨跌。人工日历改生成器顶部 `_RAW` 列表。

- **指数速览**（权益概览顶部 + `/equity/indices/<key>/`，2026-12 新增）：概览页最上方四张卡（上证 / 沪深300 / 创业板指 / 科创50），显示最新交易日点位、涨跌与 1 分钟分时缩略图；点卡片进各自详情页（当日分时＋成交量、近 60 个交易日、1/5/20/60 日区间表现），页首与页尾都有「返回权益概览」。**这类详情页不加入导航或二级页签**，只从卡片进入。数据管线 `fetchers/index_quote.py` + `generators/index_quote.py`，`python scripts/update.py --indices`（`--all` 已覆盖）。数据源是新浪 `stock_zh_a_hist_min_sina`（1 分钟，取最后一天）与 `index_zh_daily_sina`（近 90 日），**不用东财 push2**——指数分钟线是高频接口，一旦限流就是四张卡同时空掉。三个口径坑：① 缩略图 path 在 Python 里按 viewBox 200×56 算好坐标，模板只摆位置，`preserveAspectRatio="none"` + `non-scaling-stroke` 保证拉伸后线宽不变；② 分时时间轴用 `formatter: "market-clock"`（`charts.js` 约定，只放 09:30 / 10:30 / 11:30 / 14:00 / 15:00），category 轴等距 interval 跨午休会落出 11:29 / 13:58 这种毛边；③ 成交量 y 轴按 97 分位封顶，否则 15:00 收盘集合竞价那一根会把其余 238 根压成一条线。昨收取日线里严格早于分时交易日的最后一根收盘，不能取「分时前一天」。
- **宏观**：`/macro/` 是概览页（周期矩阵 / 利率走廊 / 流动性图谱 / 进出口贸易 / 全球汇率 / 人口趋势 六节），
  每节一组居中数据方块（`partials/tile.html` + `.tile-grid`）加一句点评，明细在六个专题页：
  `layouts/macro/{cycle,rate,liquidity,trade,fx,demographic}/list.html`。概览页只放读数不画图，图表都在专题页。
- **没有独立的 `宏观看板`**：`/macro/` 本身就是看板，方块化的那套样式只定义一次（`.tile` 在 `assets/css/main.css`），
  专题页的读数区复用同一套。原 `/macro/dashboard/` 已于 2026-11-29 下架，`hugo.toml` 的 `macro.subs` 里也不再保留。
- **二级页签**：`partials/section-tabs.html` 把栏目根 + `hugo.toml` 里该栏目的 `subs` 渲染成一条横向页签，
  在 `/macro/` 与全部专题页都出现。加子栏目只改 `hugo.toml`，模板不用动。
- **定时**：`.github/workflows/deploy.yml` 已配置每个工作日 UTC 10:00（北京时间 18:00）自动跑数 + 构建 + 部署。

### 商品 / 固收 / 周期 / 配置 四个更新器的口径

2026-11-29 重建过（原实现丢失，`--all` 会直接 `NameError`）。几个容易踩的点：

- **商品月涨跌用 21 个交易日**，不用 30 个自然日：商品有周末和假期，自然日口径会把「一个月」算成 1.4 个月，读数系统性偏高。COMEX 铜的单位是**美分/磅**（新浪 HG 原始报价就是美分），别抄成美元。
- **10Y 分位从 2002 起算**：再往前的序列是中债早期口径，混进来会把现在的历史低位算成「历史中段」，看着像还有下行空间。图仍画全历史。
- **周期阶段用 M1 作先行指标**（`judge_pringle(pmi, ppi, m1)`）：用 M2 或不给先行指标会得到另一套阶段带。当前配置与页面历史色带一致。
- **周期矩阵页已撤下美林时钟**（2026-12-01）：它的增长轴（工业增加值）与库存模型的营收轴重复，CPI / PPI 双口径还会给出两个象限。模型矩阵第四格改由宏观因子模型（分位数口径）承担，`industrial.json` 不再写 `clock`，`clock_state` / `CLOCK_PHASES` / `_inflation_series` 一并删除，工业增加值同比那张图同时下线（读数仍留在 `value_added` 作数据源凭证）。
- **四个模型各带一张逐月列示**（`partials/trail-strip.html`，12 列 × 3 行）：象限图的金线只给方向，读者看不出哪个点对应哪个月，列示把「哪个月落在哪一格」按日历排开。数据侧同源产出——`cycle-matrix.recent_stages`（24→36 个月）、`macro-indicators.quadrant_history`、`money-credit.quadrant_history`、`industrial.kitchin.zone_history`；三张象限图的轨迹点改成带 `name` 的对象，悬停能看到月份。库存那张会缺 1 月：统计局不发布 1 月的工业企业效益数据，图注里写明。
- **配置回测的夏普是倍数不是百分比**：其它指标（收益、波动、回撤）要 ×100 转成百分数，`sharpe` 不能跟着乘——乘过头会变成 112.57 这种荒谬值。
- **利率走廊图归 `--policy`，不归 `--liquidity`**（2026-12-01 重做）：政策利率走阶跃线（`generators/policy_path.py` 手写 15 档，2015-10-27 2.25% → 2025-05-08 1.40%），不能画成折线——台阶之间是「没变」，不是「渐变」。2026-11-01 公开市场操作改隔夜品种，用 `markLine` 竖线单独标注并切到隔夜利率，否则整条线掉下去会被读成降息。DR007 / DR001 是市场利率，日频，与政策利率同图才看得出「走廊」是宽是窄。
- **DR 定盘的长历史要按年回补**：`interest_rate_repo_query_cm` 只回最近一年，十年窗口得走 `interest_rate_repo_hist_cm(start_date, end_date)` 按年拉，存 `repo_fixing_hist.csv`，往年命中缓存即跳过。FDR001 / FDR007 自 2017-05-31 才有，2016 年只有全市场 FR 定盘——合并时**不能按数值过滤空行**，那些行要留着当坐标轴起点。
- **利率页两段标题同级**（2026-12-06）：上半「核心利率和利率走廊」与下半「美国实际利率与中美利差」都用 `.section` + `.section-title`（19px + 12px 金色短横 + 粗分隔线）。下半原先套的是 `.panel`（`text-base`、无短横），视觉上像上半段的一个子块，读者会以为层次不同。容器改 `section` 后，正文注释也要跟着从 `panel-foot` / `panel-note` 换成 `section-note`，否则字号与行高对不上。
- **十年日频图一律不配 dataZoom**：中美国债那张原来带 `inside` + `slider` 两档，同页其余三张都没有，单独一张带滑条显得跳出来；而且 `showDataShadow: False` 关掉缩略波形后滑条只剩一条细线，看不出可以拖。删掉后 `grid.bottom` 从 58 收到 44。要做区间缩放就全页统一加，不要只加一张。
- **利率页一次下了三张图**（2026-12-01）：LPR 阶梯、SHIBOR 期限结构、中国国债收益率曲线。LPR 阶梯与走廊图信息重复（都是政策利率台阶），后两张曲线上游时常断档。`fetch_shibor` 与 `shibor` 抓取项一并删除，别再从 `macro_data.py` 找它。现在这页是上二下三：中国核心利率 + 走廊图，下面美债实际利率、中美国债 10Y 与利差、中美利差 bp。
- **十年日频序列必须用时间轴**：`xAxis.type: "time"` + `[[日期字符串, 值], ...]`，用 `category` 轴配 `%y-%m` 标签会在同一格叠出十几个点、tooltip 分不清是哪天。`dataZoom` 要加 `showDataShadow: False`，否则长序列的缩略波形会把整条填成密集灰带，看着像脏数据（三处 slider 已统一）。
- 四个更新器都是「产物即契约」：字段名与 `layouts/{commodity,bond,allocation}/list.html`、`layouts/macro/*/list.html` 的读法一一对应，改字段名等于改模板。
- **产业链拆解**（`/equity/chain/`，2026-12 新增）：两屏。屏一＝双链分层全景（AI 链 / 集成电路链各占一行，上游—中游—下游三列**上下对齐**，共用的环节落在同一列）；屏二＝国产化率 × 价值捕获四象限（阈值 40%，纵向分高/低价值），点环节跳转到屏三的明细行。屏三给每个环节的口径、年份、代表公司与观察指标，屏四写清四条边界。**结构与行情分两层**：`data/chain-spec.json` 是人工维护的清单（16 环节 / 52 家公司 / 国产化率 / 价值捕获 / 观察指标），`data/chain.json` 由 `generators/chain.py` 把清单与当日快照合成，`python scripts/update.py --chain`（`--all` 已覆盖）。四个口径要点：① 行情走新浪全市场快照 `stock_zh_a_spot_sina`（一次 70 页约 8 秒），**不用东财 push2**——本项目已被限过一次；② 环节规模用「清单内合计成交额」而不是市值，快照不返回股本，逐只取要打 52 次接口，且清单不是全口径、市值合计会系统性低估；③ 国产化率一律带口径与年份，设备有 21%（新购额）/ 35%（保有量）/ 55%（招标额）三套口径，混用会直接把象限摆错；④ 「存储与接口芯片」是两条链共用的环节（`chain: "both"`），屏一两行都显示但矩阵只计一次，所以两行相加比 16 多一个。40% 阈值是本站约定、不是行业标准，页面上写明了。代表公司是精选 2–4 家、不是行业全成分，成交额与涨跌只代表这份清单。
- **ECharts 定制 bundle 必须注册图类型**（2026-12-08 修）：`build-echarts.mjs` 的 `echarts.use([...])` 原先只有 Line/Bar/Scatter/Heatmap，个股诊断加蜡烛图时必须在 `echarts/charts` 里 import `CandlestickChart` 并 use，否则 `setOption` 直接不画。同时把依赖从 `echarts@5.5.1` 升到 **5.6.0**——5.5.1 有 `candlestick + line` 共存时 `restorePipelines → getProgressive` 的 bug（任何蜡烛图叠第二条线都崩，与数据量/dataZoom 无关），5.6.0 修复；改完 `npm install && npm run build:assets` 重出 bundle。别直接拿 CDN 的完整 `echarts.min.js` 覆盖 static——`build:assets` 会把它换回定制版，改动不持久。
- **ECharts 的 `tooltip.valueFormatter` 必须是函数，JSON 里存不了**（2026-12-06 修）：进出口图原写成字符串 `"{value}%"`，悬停时 ECharts 抛 `f is not a function`，表现是**只有准线、没有提示框**——控制台不报页面可见的错，很容易当成「本来就不显示」。要带单位就改用模板 `formatter: "{b}<br/>{a0}  {c0}%"`，或者干脆不写。同理 `label.formatter` / `axisLabel.formatter` 用字符串模板是合法的，只有 valueFormatter 这类回调不行。
- **汇率页（2026-12 改版）**：上半是中间价 × 离岸的十年走势，下面是「其他汇率」——日元、欧元各一张双轴图
  （兑人民币用中间价、兑美元用市场日线）。原来那节「中美 10Y 利差 · 名义与实际」整块撤掉，
  它在利率页已经有了，且用的是同一批 `cn-us-spread` / `cn-us-yield` 图。数据源三个坑：
  - **东财 `fx_hist_em` 用不了**：它走 push2 行情接口，本机 IP 常被限流
    （`Push2RateLimitError`，一限几分钟到四十分钟），不适合放进自动更新。
  - **中间价走外管局**：`ak.fx_central_parity_safe()` 一次给 1994 年以来的全历史（8101 行，约 5 秒），
    美元 / 欧元列单位是**分**（670.79 = 6.7079），日元列是**元/100 日元**。原先的
    `ak.fx_boc_rate_sina`（中行牌价）页面改版后会抛 `NoneType.find_all`，且只能覆盖三年。
  - **离岸与交叉盘走新浪日线**：`vip.stock.finance.sina.com.cn/forex/api/jsonp.php/.../NewForexService.getDayKLine?symbol=fx_susdcnh`，
    返回 `日期,开,低,高,收` 五段，**第 5 段才是收盘价**（容易误取第 2 段）。品种：`fx_susdcnh` 离岸、
    `fx_susdjpy`、`fx_seurusd`。
- **Hugo 的 JSON 数字全是 float64**：`data/*.json` 里存的整数（例如 pips `-400`）在模板里
  `printf "%d"` 会打出 `%!d(float64=-400)`，要用 `printf "%.0f"`。这个坑只在构建后肉眼看页面才能发现，单测抓不到。

### 首页样本组合（`--portfolios`）

`python scripts/update.py --portfolios` → `data/sample-portfolios.json`。三条腿是**上证综合全收益指数**（`sh000888`，新浪指数日线，2020-07-22 发布、含股息）、**十年国债ETF**（`511260`）、**黄金ETF**（`518880`），取共同交易日，近 6 年抓数、近 5 年出指标。

- **和 `/allocation/` 不是一套口径**，别拿两边的风险平价净值互比：那里权益腿是沪深300ETF、债券腿是 5 年国债ETF；这里要的是「拿指数当基准」的名字，所以权益用上证综指全收益、债券用 10 年期。
- 2026-12 起权益腿从 `sh000001` 价格指数换成 `sh000888` 全收益指数，与两条 ETF 前复权净值同为全收益口径，年化收益不再系统性低估股息率。换代码后需联网跑一次 `--portfolios` 补齐 `.cache/data/sample_cache/sh000888.csv`，否则 `--skip-network` 下这一腿缺失。
- 六个组合共用同一段交易日（策略从 **120 日** lookback 之后第一天起算），单资产也走 `performance_metrics`，否则同区间对比是假的。风险平价走 EWMA 协方差（λ=0.94）、月度再平衡、单次换手上限 15%、5bp 成本；60-40 同成本口径，夏普无风险利率取 0。零波动序列的样本标准差按近零归零，夏普返回 `None` 而不是 1e16 量级的假值。
- 首页那个窗口只有 632×292，货币-信用与库存周期两张图各另出一版紧凑 JSON（`chart_option(ax, compact=True)` / `inventory_quadrant(df, compact=True)`）：收窄 grid、字号降一档、藏掉中位线文字与纵轴标题（单位与两个中位数交给图下 caption，数字仍从 `data/*.json` 取，不写死）。库存那张的当月标签还加了 `backgroundColor`——轨迹最后一段几乎水平穿过标签位置，不加底会被读成删除线。改坐标轴口径时两版要一起看。
- **文案口径**：页面上所有点评句（`*.json` 的 `judge` / `asset` / `note`，模板里的 `ov-call` / `section-note`）统一用研究口径，不用口语：说「资质下沉、信用风险重定价」不说「低等级在出事」，说「口径分歧本身即含信息」不说「它们打架」，「以方向为准」不说「先信方向」。这些句子由生成器拼装，改文案要改 `scripts/generators/*.py` 后重跑对应 `--flag`，直接改 `data/*.json` 会在下次更新时被覆盖。
- 库存图的点位与结论可能不同向：点位落在中位线切出的象限（如「主动补库」），方向由两轴近月变动决定（如「被动补库」）。首页那句结论两个都写出来——「点位仍在 X 区，方向已落到 Y」——只报一个会与图上点位矛盾。
- Black-Litterman 组合**还没做出来**：`generators/sample_portfolio.py` 里先追加一行 `pending: true` 占位，模板据此显示「待模型上线」和破折号，不编数字。模型做出来后把这一行换成真实回测即可。

### 指标层（P0 五个指标 → 四象限）

`python scripts/update.py --indicators` 会更新 `data/macro-indicators.json` 和 `static/charts/macro/quadrant.json`：

| 指标 | 口径 | 方向 |
|---|---|---|
| 信用脉冲 | 新增人民币贷款 12 个月滚动和的同比变化 | 增长 |
| M1−M2 剪刀差 | M1 同比 − M2 同比 | 增长 |
| PMI 动能 | 制造业 PMI 三个月变化 | 增长 |
| PPI−CPI 剪刀差 | 两个同比相减 | 风格（利润分配），不判好坏 |
| 股权风险溢价 | 1/PE_TTM(沪深300) − 10Y 国债 | 估值 |

增长分 = 40% 信用脉冲 + 30% M1−M2 + 30% PMI 动能；通胀分 = 50% CPI + 50% PPI，全部取近 60 个月滚动分位。
PPI−CPI **不进**通胀分，否则同一份 PPI 会被计两遍。

三个已知局限写在 `macro-indicators.json` 的 `limitations` 里，别当没看见：
PMI 分项（新订单/产成品库存）没有月度公开接口；社融存量同比接口已失效（`data.mofcom.gov.cn` SSL 握手失败），
信用脉冲只能用新增贷款口径；分位是近 5 年滚动，跨越了不同货币环境。

> 口径冲突的教训：`market-snapshot.json` 曾经也存一份 `macro.cycle`，因为快照先写、周期矩阵后算，
> 两份读数永远差一轮。现在周期判断的唯一可信源是 `data/cycle-matrix.json`。

### 政策利率层（OMO 隔夜 / 7 天逆回购）

`python scripts/update.py --policy` → `data/policy-rates.json`

- 源是**人民银行公开市场业务交易公告原文**：抓 `公开市场业务 > 公开市场业务交易公告` 列表页，
  取最近若干条详情页，正则提「期限 / 操作利率 / 中标量」。akshare 没有 OMO 接口，
  chinamoney 那个接口要逆向参数，公告反而是最稳的（格式十几年没变）。
- **隔夜逆回购**（2024-07 上线）现在比 7 天更常用，利率通常低 15–20bp，是事实上的短端下限；
  7 天逆回购仍是名义政策利率。看资金面松紧，隔夜比 7 天灵敏。
- 不画图：OMO 是操作制不是连续行情，画成线会把「没操作」和「利率没变」混成一条直线。
- 缓存 6 小时（`.cache/data/policy_cache/omo.json`）；抓失败退缓存，缓存也没有就留空，
  `--all` 不会因为央行改版整条挂掉。

### 流动性层（月度货币 + 社融存款 + 日频信用利差）

`python scripts/update.py --liquidity` → `data/liquidity.json`、`data/money-flow.json`
+ `static/charts/macro/{money-supply,social-deposit,credit-spread}.json`

**页面结构（2026-12-06 重排）**：两块主体 + 页尾一块日频。

1. **货币供应**：M0 / M1 / M2 同比（近十年三条线）+ 剪刀差 M1−M2（副轴面积，红正绿负）。
2. **社融与存款**：社融 12 个月滚动新增（万亿元，左轴）+ 人民币存款余额同比（%，右轴）。
3. **信用利差**（日频）：AA 中票 5Y − 国债 5Y + AA−AAA 等级溢价。

DR001 / DR007 的卡片与 CPI / PPI 两图已从本页撤掉：DR 的十年走势在「核心利率和利率走廊」，
物价在 `/macro/` 概览有读数，本页不再重复画。`liquidity.json` 仍产出 DR 读数（利率页的 tile 读它），
口径说明拆到 `dr_limitations`，`limitations` 只留信用端。

**社融这块有个硬约束，别改回去**：只拿得到**增量**，拿不到存量。
央行「社会融资规模存量统计表」的 Excel 附件点开是增量表（116225 与 116319 下都这样），
akshare 的社融接口（商务部 `shrzgmQuery`）**2026-04 后停更**。所以画的是 12 个月滚动新增：

- 滚动和消掉春节与季末的季节性，代价是拐点滞后约半年，判断方向要配合当月增量与政府债券节奏。
- 两个来源合并：2026 年起取央行年度表（每年目录 `{YYYY}ntjsj/shrzgm/` 下第一个 xlsx，
  第 0 列 `2026.01`、第 1 列当月增量亿元，11/12 月是空行），此前取商务部口径。
  两源同月偏差约 0.1%（2026-04：6238 vs 6245 亿元），合并时央行优先。
- 央行旧年份目录（2019 及以前）是另一套模板，抓不到 `shrzgm` 子页，所以十年窗口靠商务部补 2015–2025。
  缓存 `.cache/data/finance_cache/social_financing.csv`，`FINANCE_CACHE` 在 `utils/config.py`。

**存款余额同比要自算**：`macro_china_deposit()` 的「累计」列才是月末余额（亿元），
接口给的「同比增长」是**当月增量**的同比，不是余额同比。余额同比按 12 个月自己算，
用错列会把 7.8% 显示成 70%+。

**剪刀差是差值不是比值**：M1 − M2 为负表示企业活期扩张慢于总货币（资金沉淀），
图上正值为红面积、负值为绿面积。月度柱在 120 个点上太吵，所以用两条 line + `areaStyle.origin=0`
拆正负——JSON 存不了回调函数，颜色只能靠拆 series。

指标层是月频，最快也要等到次月中旬；信用利差是日频，用来填这一个月的真空期。

| 指标 | 口径 | 作用 |
|---|---|---|
| M0 / M1 / M2 | 月末同比（M1 企业活期、M2 总量、M0 现金） | M1 领先 M2 三到六个月；剪刀差看资金活化 |
| 社融 12M 滚动 | 央行年度表 + 商务部增量，亿元 → 万亿元 | 实体拿到的钱，信用扩张节奏 |
| 人民币存款 | 月末余额，同比自算 12 个月 | 留在银行体系的钱，对照社融看「宽货币 / 紧信用」 |
| 信用利差 | 中债 AA 中票 5Y − 国债 5Y | 信用收缩信号，20 日变化为主 |
| AA−AAA 溢价 | 两条中票曲线之差 | 区分「流动性冲击」和「资质恶化」 |

合读：资金紧 + 利差阔 = 最差；资金松 + 利差阔要再看 AA−AAA 溢价，溢价不动多为赎回/跨月，
溢价同步走阔才是低等级真在出事。社融滚动转负而存款增速仍为正，是「宽货币、紧信用」。

两个硬限制（也写进了 `data/liquidity.json` 的 `limitations`）：

- 信用利差**只有近 3 个月历史**。chinamoney 收盘曲线只开放最近 3 个月；`bond_china_yield` 能给一年，
  但连续调用几次就返回空表（限流），不能做主源。所以利差分位回答的是「最近是否在恶化」，
  **不是**「处于历史什么位置」——页面文案也按这个写，不要改成「历史高位」。
- 信用利差取 AA 而不是 AAA：AAA 主体几乎不违约，利差主要反映流动性溢价，对「信用收缩」不敏感。

FDR007 是定盘利率、不是 DR007 加权平均——这条已随 DR 一起挪到 `dr_limitations`，
不再出现在本页，见上文「利率走廊图」。

> 图表白屏的坑：`json.dumps` 默认会把 `NaN` 写成 `NaN` 字面量，而浏览器 `JSON.parse` 不认，
> 整张图会安静地不渲染（控制台甚至不一定报错）。滚动均线的前 19 个点必然是 NaN。
> 现在写盘前统一走 `liquidity.py` 的 `_clean()` 并加 `allow_nan=False`，出问题当场报错。

### 货币-信用周期（M2 × 信用脉冲）

`python scripts/update.py --money-credit` → `data/money-credit.json` + `static/charts/macro/money-credit.json`

- 货币轴用 M2 同比的 3 个月均，信用轴用新增人民币贷款 12 个月滚动和的同比变化（信用脉冲）——前者是「央行给了多少水」，后者是「水有没有流到实体」。
- 两轴都取水平值，十字线用 2019 年以来各自中位数：M2 同比长期在 8% 上下、信用脉冲长期为正，拿 0 分割等于永远站在同一侧。
- 象限对应占优资产：宽货币宽信用→权益，宽货币紧信用→债券，紧货币宽信用→商品，紧货币紧信用→现金。这是框架，不是买卖信号。
- 「紧」指低于自身中位，不是绝对收缩；方向看 3 个月变动。位置与方向不一致时（例如仍在宽区间但 M2 连月回落），页面标「以方向为准」。
- 局限：社融存量同比接口失效，信用脉冲只有新增贷款口径，比社融窄一档——和指标层是同一个约束。

### 进出口 / 汇率 / 人口

| 命令 | 产物 | 口径 |
|---|---|---|
| `--trade` | `data/trade.json` + `charts/macro/trade.json` + `data/trade-detail.json` | 海关总署月度；金额从千美元换算成亿美元，同比直接用海关公布值（自算会差 0.1–0.3pt）。同比图取近十年（`build(months=120)`，缓存自 2008 年起，够用） |
| `--macro` | `data/fx.json` + `charts/macro/{usd-cny,jpy-cny,eur-cny}.json` | 中间价取外管局全历史（每天 9:15 定价），离岸 CNH 与日元 / 欧元交叉盘取新浪日线；含 20/60 日与年内变动、近一年高低、离岸价差 |
| `--population` | `data/population.json` + `charts/macro/{population,population-births,population-pyramid}.json` | 世界银行 WDI 年度：总人口、65+ 占比、出生率、人口增速、总和生育率；另抓 34 个「5 岁组 × 性别」序列与 0-14 / 15-64 / 65+ 三段人数 |

**进出口细项表**（2026-12-06 新增）：页尾「商品细项」一张表，选摘出口 21 项 / 进口 16 项，
每项给当月金额、同比、环比、累计同比、占比。三个坑记在这里：

- **数据只能走英文站**。中文站 `www.customs.gov.cn` 全站瑞数反爬，curl / requests 带全套浏览器头
  都只回 412（body 里是 `$_ts` 混淆脚本）。同一张表在 `english.customs.gov.cn` 月报
  （`/statics/report/monthly.html`，往年是 `monthly{YYYY}.html`）直连可下，表 13/14 就是
  主要出口 / 进口商品，单位 US$1,000，除 1e5 得亿美元。
- **同比环比都得自算**。海关表里只有「累计同比」，没有当月同比；当月同比是「当月 ÷ 去年同月 − 1」，
  环比是「当月 ÷ 上月 − 1」。为此缓存 14 个月（当月 + 上月 + 去年同月），
  `customs_detail_keys.json` 记住抓过的「月份|方向」，平时每月只多两次请求。
  1、2 月在英文站是**分月**发布的（不是合并数），环比不用特殊处理。
- **项名是英文，靠归一化匹配**。全角括号、多余空格、尾星号（`Hi-tech products*`）都要先抹平；
  映射表写在 `generators/trade_detail.py` 的 `EXPORT_ITEMS` / `IMPORT_ITEMS`，缺项直接跳过、不编数。
  海关改名时这几项会静默消失，`build()` 里没有兜底文案——少了一项先查表里的名字。

口径上还有两处别读错：**机电产品与高新技术产品重叠**（后者含计算机与通信、电子技术），两行不能相加；
**占比是占该方向当月总额**，选摘项之和本来就不等于总额，占比合计不到 100%。

人口用世界银行而不是统计局：统计局人口没有稳定的 open API，WDI 可复现、口径统一；
代价是与官方数字差几十万人（2025 年 14.07 亿 vs 14.08 亿），趋势一致，页面注明来源、不做校准。

**年龄结构**（2026-12-06 新增）：`SP.POP.{年龄组}.{MA/FE}` 一个指标一组人，17 组 × 2 性别 = 34 次请求，
另有 `SP.POP.0014/1564/65UP.TO` 三段人数。全部 34 组合计等于当年总人口（2025 年 14.07 亿），
可以当校验位用。两个坑：

- **接口会偶发回 HTML 错误页**，`json.loads` 抛错即当成该序列失败；单序列挂了不影响其它组，
  但 `pyramid` 只保留「所有组都有值」的年份，缺一年就整年不出图。
- **出生人口与生育率做成一张双轴图**：左轴出生人口柱（万人，min 0），右轴生育率金线
  （个/妇女，min 0 / max 2.5）。柱用 0.6 透明度、线加投影，金线压在柱上才看得清。
  之前把生育率配三段人数（8~10 亿）试过，线正好横穿 15–64 那条把它压没；配出生人口
  不会出现这种巧合，反而能读出「生育率领先出生人口几年」。出生人口是 WDI 粗出生率
  × 当年总人口折算，不是直接给的字段。
- **镜像金字塔要靠 charts.js 的一个小约定**。男性用负值往左画，但 axisLabel 与 tooltip 不能露负号，
  而 ECharts 的 formatter 必须是函数、JSON 存不了。约定：`formatter` 写成字符串 `"abs"` 时，
  `assets/js/charts.js` 的 `revive()` 会把它换成取绝对值的函数（tooltip 传 params 数组时逐行输出）。
  只认这个字符串，别的 `"{value}%"` 仍原样交给 ECharts 当模板，不影响其它图。
  同理 `interval`、`min`/`max` 这类 JSON 能表达的配置可以直接写，回调类的都要走约定。

---

## 七、常见配置修改

| 要改什么 | 改哪里 |
|---|---|
| 博客名 / 作者 | `hugo.toml` 的 `title`、`[params] author/brandCN/brandEN` |
| 增删栏目 | `hugo.toml` 的 `[[params.sections]]`，同时加对应 `content/<slug>/` 目录；需要后台发文再加 `static/admin/config.yml` 集合（纯看板页不必加） |
| 换域名 | `hugo.toml` 的 `baseURL`，自定义域名再加 `static/CNAME` 文件 |
| 后台仓库地址 | `static/admin/config.yml` 的 `backend.repo` |
| 定时时间 | `.github/workflows/deploy.yml` 的 `schedule.cron` |
| 图表引擎加载哪些组件 | `scripts/build-echarts.mjs` 的 `echarts.use([...])`，改完重跑 `npm run build:assets` |
| 图表 JSON 缓存翻版 | `layouts/partials/head.html` 的 `me-chart-v`（按构建日期） |
| 数据新鲜度容忍窗口 | `scripts/generators/freshness.py` 的 `SPECS`，改完重跑 `--freshness` |
| 图表加载失败占位 | `assets/js/charts.js` 的 `placeholder()` + `.chart-fallback` 样式 |

---

## 八、路线图

- [x] Hugo 骨架 + 六个栏目 + 深色主题
- [x] Decap CMS 后台
- [x] GitHub Actions 自动部署
- [x] 行业观测看板整页搬进站点（Industry-Insight，前端 + 数据同步）
- [x] 停掉旧的自动行业报告（`update.py --industry` 及本地三张图）
- [x] 接入宏观数据管线（CPI/PPI/PMI/杠杆率）
- [x] 债券、商品、配置板块数据管线
- [x] 图表自动生成（ECharts option JSON）
- [x] 数据管线执行报告 / 离线降级 / 跨模块新鲜度提示
- [x] 纯函数单测 + CI + 桌面两档页面巡检
- [x] 自托管定制 ECharts（按需加载）、OG/Twitter 元信息、首屏 tab 键盘可访问性
- [ ] 搜索功能（Pagefind）
- [ ] 暗黑/浅色切换
- [x] Black-Litterman 配置器（本机调参台 + 公开只读目标页 + CI 调仓清单）
- [ ] 样本组合表里的 Black-Litterman 回测行（仍是占位，未接净值）
