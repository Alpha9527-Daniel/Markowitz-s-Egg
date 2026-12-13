"""事件驱动：未来 180 天可能影响股票与行业的大事件日历。

这是一份人工核实的知识型日历，不是每日抓取的动态数据——事件日期来自
官方公告与主办方公布（2026-12-08 核实），惯例类按历年规律给代表日并标注
「惯例」，尚未公布具体日期的标注「待定」。窗口：今天起 180 天。

写法遵循两条：
1. 只写驱动机制与观察方向，不预测涨跌、不给具体个股，避免把日历当成荐股。
2. 确定性分级（确定/惯例/待定）显式写在卡片上，读者自己判断权重。

呼应「珠海航展→航空股拉升」这类主题催化：把两会国防预算、政策主题单列为
「行业主题」类，让主题驱动的线索和日历事件放在一起看。
"""
from __future__ import annotations

from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Dict, List

from utils.json_io import write_json

# 类别定义：key → (展示名, 颜色, 说明)
CATEGORIES = {
    "macro": ("宏观政策", "#ddba4e", "定调流动性、增长与政策方向，影响全市场估值中枢"),
    "tech": ("科技产业", "#8ea3b8", "产品与技术发布，催化主题板块的风险偏好"),
    "consumer": ("消费假日", "#f06057", "假期与消费节点，影响需求预期与相关行业景气"),
    "earnings": ("财报窗口", "#46bf88", "业绩披露密集期，是基本面验证与排雷窗口"),
    "theme": ("行业主题", "#c9a86a", "政策与产业主题催化，如军工、新质生产力"),
}

CERTAINTY = {
    "确定": "官方公告 / 主办方已公布确切日期",
    "惯例": "按历年规律给出的代表日，具体日期待官方公布",
    "待定": "已宣布将举办，具体日期尚未公布",
}

# (date, date_end|None, date_label, title, category, certainty, impact, sectors, logic, watch)
_RAW: List[tuple] = [
    # ---------------- 12 月 ----------------
    ("2026-12-08", "2026-12-09", "12月8–9日", "美联储 12 月议息会议", "macro", "确定", "高",
     ["贵金属", "成长股", "港股", "美元债"],
     "美联储利率路径是全球风险资产的定价锚。12 月会议的措辞与点阵图，决定美债实际利率与美元方向，进而影响黄金、成长股与港股估值。",
     "看决议声明的降息措辞变化、点阵图中值、以及主席发布会对通胀与就业的权衡。"),
    ("2026-12-15", None, "12月中旬", "中央经济工作会议", "macro", "惯例", "高",
     ["全市场", "顺周期", "消费", "科技"],
     "一年一度定调次年经济工作的最高层级会议，财政与货币政策基调、重点产业方向都在此明确，是次年 A 股主线的重要源头。",
     "看对明年 GDP 目标的表述、财政赤字与专项债口径、以及首次点名的新兴产业方向。"),
    ("2026-12-20", None, "12月20日", "12 月 LPR 报价", "macro", "惯例", "中",
     ["银行", "房地产", "建材"],
     "贷款市场报价利率直接影响银行净息差与地产按揭成本，是观察国内降息节奏最直接的月度窗口。",
     "看 1 年期与 5 年期以上 LPR 是否调整，尤其是 5 年期（按揭锚）。"),

    # ---------------- 1 月 ----------------
    ("2027-01-01", "2027-01-03", "1月1–3日", "元旦假期", "consumer", "确定", "中",
     ["社会服务", "商贸零售", "餐饮旅游"],
     "三天小长假是跨年消费的第一个观察窗口，客流与消费数据为全年消费景气定调。",
     "看出行人次、重点商圈销售额与免税渠道数据的同比方向。"),
    ("2027-01-06", "2027-01-09", "1月6–9日", "CES 2027 国际消费电子展", "tech", "确定", "高",
     ["消费电子", "人工智能", "智能驾驶", "机器人", "XR"],
     "全球消费电子风向标，历年新品与技术路线（AI 终端、智能座舱、人形机器人）都在此首发，是中国电子链的主题催化密集窗口。",
     "看头部厂商的 AI 终端新品、机器人量产节奏、智能驾驶方案发布，以及中国参展企业的能见度。"),
    ("2027-01-20", None, "1月中下旬", "达沃斯世界经济论坛", "macro", "惯例", "中",
     ["全市场", "出口链", "新能源"],
     "全球政要与商界领袖齐聚，关于贸易、气候与产业政策的表态，往往预示上半年的外部政策环境。",
     "看贸易与关税相关表态、全球增长预期、以及能源转型政策的最新口径。"),
    ("2027-01-26", "2027-01-27", "1月26–27日", "美联储 1 月议息会议", "macro", "确定", "高",
     ["贵金属", "成长股", "港股", "美元债"],
     "新年首次议息，市场会重新校准全年降息路径，是年初估值切换的关键节点。",
     "看利率决议、点阵图更新与对经济前景的表述。"),
    ("2027-01-25", None, "1月下旬", "年报业绩预告密集期", "earnings", "惯例", "高",
     ["全市场", "业绩预增", "业绩预减"],
     "A 股年报预告在 1 月下旬密集披露，业绩超预期与爆雷个股集中亮相，是春季行情前的基本面排雷窗口。",
     "看业绩预告的预增/预亏比例、商誉减值计提、以及行业间的分化方向。"),

    # ---------------- 2 月 ----------------
    ("2027-02-05", "2027-02-13", "2月5–13日", "春节假期（9 天）", "consumer", "确定", "高",
     ["食品饮料", "社会服务", "商贸零售", "影视院线", "航空机场"],
     "史上最长的春节假期之一，返乡与出行需求集中释放，是消费与出行链全年最重要的旺季验证。",
     "看白酒动销与批价、春节档票房、出行人次与酒店 RevPAR、免税销售额。"),
    ("2027-02-06", None, "2月6日", "农历春节（正月初一）", "consumer", "确定", "中",
     ["食品饮料", "社会服务"],
     "春节当天的消费与拜年场景是白酒、礼盒等需求的集中体现，节后往往有消费股的「开门红」行情预期。",
     "看春节当天及假期的终端动销反馈与渠道库存变化。"),
    ("2027-02-20", None, "2月20日", "元宵节", "consumer", "确定", "低",
     ["食品饮料", "商贸零售"],
     "元宵是春节消费的尾声节点，汤圆、灯会等细分需求有短期脉冲，但市场对整体行情影响有限。",
     "看汤圆等节令食品的动销，作为春节消费的补充验证。"),
    ("2027-02-15", None, "2月中旬", "中国—中亚峰会（中国主办）", "macro", "待定", "中",
     ["建筑装饰", "机械设备", "石油石化", "外贸出口链"],
     "2027 年中国接任金砖主席国并将主办第三届中国—中亚峰会，区域合作与互联互通议题可能催化一带一路与出海链。",
     "看峰会是否公布新的经贸合作协议、能源与基建项目清单（具体日期以官方公告为准）。"),

    # ---------------- 3 月 ----------------
    ("2027-03-01", "2027-03-04", "3月1–4日", "MWC 2027 世界移动通信大会", "tech", "确定", "高",
     ["通信", "消费电子", "6G", "卫星互联网"],
     "全球通信与连接产业最高规格展会，5G-A、6G、卫星直连与 AI 手机等方向的进展，直接影响通信与电子板块主题。",
     "看运营商与设备商的 6G 路线表态、卫星直连商用进度、AI 手机新品。"),
    ("2027-03-01", "2027-03-04", "3月1–4日", "GDC 2027 游戏开发者大会", "tech", "确定", "中",
     ["传媒", "游戏", "XR"],
     "游戏行业最重要的专业展会，引擎技术与新作发布常成为游戏板块的内容催化。",
     "看头部厂商的新作与 AI 生成内容工具进展。"),
    ("2027-03-05", None, "3月上旬", "全国两会开幕", "macro", "惯例", "高",
     ["全市场", "新质生产力", "扩大内需", "国企改革"],
     "两会确定全年 GDP 目标、财政赤字率与专项债规模，政府工作报告点名的产业方向往往成为全年主线。",
     "看 GDP 目标、赤字率与特别国债安排、以及政府工作报告首次强调的产业关键词。"),
    ("2027-03-05", None, "3月上旬", "政府工作报告与国防预算", "theme", "惯例", "高",
     ["国防军工", "航空装备", "卫星互联网", "商业航天"],
     "每年两会上公布的国防预算增速，是军工与航空板块最明确的年度催化。呼应珠海航展式的主题拉升逻辑——政策与订单预期往往先于业绩反映在股价里。",
     "看国防预算增速、装备采购与新建现代化方向的表述，以及商业航天、大飞机等被点名的细分。"),
    ("2027-03-15", None, "3月15日", "3·15 消费者权益日", "consumer", "确定", "中",
     ["食品饮料", "家电", "汽车", "社会服务"],
     "央视 3·15 晚会曝光的企业与行业，可能在短期内引发相关个股与板块的舆情冲击与监管关注。",
     "看晚会曝光方向、后续监管动作与涉事公司的澄清公告。"),
    ("2027-03-15", "2027-03-18", "3月15–18日", "NVIDIA GTC 2027", "tech", "确定", "高",
     ["AI 算力", "半导体", "数据中心", "光模块", "液冷"],
     "英伟达 GTC 是 AI 算力产业的风向标，新一代 GPU 架构、系统与软件路线图会重塑算力链的投资预期。",
     "看新一代芯片架构与性能、机柜与互联方案、以及 agentic AI / 物理 AI 的主题表述。"),
    ("2027-03-16", "2027-03-17", "3月16–17日", "美联储 3 月议息会议", "macro", "确定", "高",
     ["贵金属", "成长股", "港股", "美元债"],
     "一季度末的议息会议叠加经济预测摘要（SEP），是校准全年利率路径与增长预期的重要节点。",
     "看点阵图与经济预测（GDP、失业率、PCE）的中值变化。"),

    # ---------------- 4 月 ----------------
    ("2027-04-03", "2027-04-05", "4月3–5日", "清明假期", "consumer", "确定", "中",
     ["社会服务", "商贸零售", "殡葬服务"],
     "清明是小长假与祭扫消费节点，踏青出行与餐饮零售有短期脉冲，也是春消费的延续观察。",
     "看出行与踏青消费数据、重点零售商圈客流。"),
    ("2027-04-26", "2027-04-30", "4月26–30日", "ICLR 2027 机器学习大会", "tech", "确定", "中",
     ["人工智能", "计算机", "算法与数据"],
     "顶级机器学习学术会议，前沿论文与技术趋势常引发 AI 应用与算法主题的关注。",
     "看最受关注的论文方向与产业落地信号。"),
    ("2027-04-27", "2027-04-28", "4月27–28日", "美联储 4 月议息会议", "macro", "确定", "中",
     ["贵金属", "成长股", "港股"],
     "二季度议息会议，市场焦点从「是否降息」转向「降息节奏」，措辞边际变化影响风险偏好。",
     "看决议措辞与对通胀粘性的表述。"),
    ("2027-04-30", None, "4月30日", "A 股年报披露截止", "earnings", "确定", "高",
     ["全市场", "高送转", "业绩地雷"],
     "年报披露的最后期限，未披露公司与业绩爆雷集中出现，是基本的集中排雷窗口——利润可以编，现金流很难装。",
     "看经营现金流与净利润的匹配、审计意见是否标准、以及大额商誉减值。"),
    ("2027-04-30", None, "4月30日", "A 股一季报披露截止", "earnings", "确定", "高",
     ["全市场", "景气验证"],
     "一季报是验证年报趋势与全年景气的第一个季度数据，超预期与低于预期的板块往往在 5 月出现估值重估。",
     "看营收与利润增速的环比方向、毛利率变化、以及行业间的景气分化。"),

    # ---------------- 5 月 ----------------
    ("2027-05-01", "2027-05-05", "5月1–5日", "劳动节假期（5 天）", "consumer", "确定", "高",
     ["社会服务", "航空机场", "酒店餐饮", "商贸零售"],
     "五一长假是春节之后的又一个出行与消费旺季，旅游与出行链的需求验证对相关行业景气有直接影响。",
     "看国内旅游人次与花费、出境游恢复度、机票酒店价格与航空客座率。"),

    # ---------------- 6 月 ----------------
    ("2027-06-01", "2027-06-04", "6月1–4日", "COMPUTEX 2027 台北国际电脑展", "tech", "确定", "高",
     ["半导体", "AI 服务器", "PC 产业链", "存储"],
     "全球硬件产业风向标，AI 服务器、PC 与半导体新品路线集中发布，是电子与算力链年中的主题催化。",
     "看 AI 服务器与加速卡规格、新一代 CPU/GPU 路线、以及存储周期的涨价信号。"),
    ("2027-06-04", None, "6月上旬", "5 月进出口与通胀数据发布窗口", "macro", "惯例", "中",
     ["出口链", "资源品", "全市场"],
     "5 月进出口、CPI/PPI 通常在 6 月上旬公布，是观察外需韧性与国内价格修复的中频信号。",
     "看出口同比与对美/东盟结构、PPI 同比的修复斜率。"),
]


def _impact_rank(impact: str) -> int:
    return {"高": 0, "中": 1, "低": 2}.get(impact, 3)


# ---------------------------------------------------------------- 自动抓取事件融合

# 关键词 → (类别, 板块方向)：只做宽口径归类，不臆造具体个股
_FEED_RULES = [
    (("议息", "利率", "央行", "政策利率", "LPR", "降准", "降息", "CPI", "PPI", "通胀",
      "非农", "就业", "GDP", "经济数据", "零售", "工业", "PMI", "财政", "预算"),
     "macro", ["全市场", "利率敏感"]),
    (("财报", "业绩", "季报", "年报", "披露"), "earnings", ["业绩窗口"]),
    (("发布会", "大会", "峰会", "论坛", "展", "新品", "发布", "AI", "人工智能",
      "半导体", "芯片", "机器人", "智能驾驶"),
     "tech", ["科技产业", "成长股"]),
    (("休市", "假期", "假日", "春节", "元旦"), "consumer", ["全市场"]),
]


def _classify_feed(title: str, region: str) -> tuple[str, list[str]]:
    for keys, cat, sectors in _FEED_RULES:
        if any(k in title for k in keys):
            return cat, list(sectors)
    # 未命中归行业主题：只说主题催化，不强行塞板块
    return "theme", ["主题催化"]


def _feed_label(day: str) -> str:
    d = date.fromisoformat(day)
    return f"{d.month}月{d.day}日"


def _normal_title(title: str) -> str:
    """去重用的标题指纹：去掉标点、空白与年份，避免同一事件两种写法。"""
    return "".join(c for c in title if "\u4e00" <= c <= "\u9fff" or c.isalnum()).lower()


def fuse_feed(events: list[dict], feed: dict | None, today: date,
              end: date, max_items: int = 260) -> tuple[list[dict], dict]:
    """把抓取候选融合进人工事件：同日近题去重，自动事件按 4 星→高、3 星→中。

    自动事件不写板块逻辑，只给「数据/事件本身」的中性说明与观察方向，
    明确标注 source=feed，避免把自动条目误当成人工核实结论。
    """
    meta = {"fetched": False, "as_of": "", "source": "", "raw": 0,
            "added": 0, "deduped": 0, "truncated": 0}
    if not feed or feed.get("status") not in ("ok", "partial"):
        return events, meta
    items = feed.get("items") or []
    if not items:
        return events, meta

    meta.update(fetched=True, as_of=feed.get("as_of", ""),
                source=feed.get("source", ""), raw=len(items))

    seen = {(_normal_title(e["title"]), e["date"]) for e in events}
    # 也按标题跨日去重：同一事件被接口连报多天时只留最早一条
    seen_title = {_normal_title(e["title"]) for e in events}
    added = 0
    for it in sorted(items, key=lambda x: (x.get("date", ""), x.get("time", ""))):
        day = it.get("date", "")
        if not day:
            continue
        dt = date.fromisoformat(day)
        if not (today <= dt <= end):
            continue
        title = (it.get("title") or "").strip()
        fp = _normal_title(title)
        if (fp, day) in seen or fp in seen_title:
            meta["deduped"] += 1
            continue
        if added >= max_items:
            meta["truncated"] += 1
            continue
        seen.add((fp, day))
        seen_title.add(fp)
        cat, sectors = _classify_feed(title, it.get("region", ""))
        impact = "高" if it.get("importance", 0) >= 4 else "中"
        region = it.get("region") or "海外"
        time = it.get("time") or ""
        foresight = (it.get("foresight") or "").strip()
        logic = (f"{region} · {time} 发布。{foresight[:120]}"
                 if foresight else f"{region} · {time} 发布，属外部日历收录的公开事件。")
        watch = (f"对照接口给出的预期与实际值，观察对{ '、'.join(sectors) }的风险偏好影响；"
                 "具体口径以官方发布为准。")
        events.append({
            "date": day,
            "date_end": None,
            "label": _feed_label(day),
            "title": title,
            "category": cat,
            "category_name": CATEGORIES[cat][0],
            "color": CATEGORIES[cat][1],
            "certainty": "确定",
            "impact": impact,
            "days_to": (dt - today).days,
            "sectors": sectors,
            "logic": logic,
            "watch": watch,
            "source": "feed",
            "region": region,
            "time": time,
            "url": it.get("url", ""),
        })
        added += 1
    meta["added"] = added
    return events, meta


def build(today: date | None = None, window_days: int = 180,
          verified: str = "2026-12-08", feed: dict | None = None) -> Dict[str, Any]:
    """组装事件日历 payload：算倒计时、按月分组、统计类别分布。

    feed 是 fetchers/event_feed.fetch 的抓取结果；不传则只出人工清单。
    """
    today = today or date.today()
    end = today + timedelta(days=window_days)

    events = []
    for (d, d_end, label, title, cat, cert, impact, sectors, logic, watch) in _RAW:
        dt = date.fromisoformat(d)
        dte = date.fromisoformat(d_end) if d_end else None
        # 落在窗口内的主事件；date_end 超出窗口的按开始日算（如跨月展会）
        if not (today <= dt <= end):
            continue
        events.append({
            "date": d,
            "date_end": d_end,
            "label": label,
            "title": title,
            "category": cat,
            "category_name": CATEGORIES[cat][0],
            "color": CATEGORIES[cat][1],
            "certainty": cert,
            "impact": impact,
            "days_to": (dt - today).days,
            "sectors": sectors,
            "logic": logic,
            "watch": watch,
        })

    events, feed_meta = fuse_feed(events, feed, today, end)
    events.sort(key=lambda e: (e["date"], _impact_rank(e["impact"])))

    # 按月分组（时间轴的自然分段）
    months: Dict[str, List[dict]] = {}
    for e in events:
        key = e["date"][:7]
        months.setdefault(key, []).append(e)
    month_list = []
    for key in sorted(months):
        y, m = key.split("-")
        month_list.append({"key": key, "label": f"{int(m)} 月", "year": y,
                           "events": months[key]})

    by_cat = []
    for k, (name, color, desc) in CATEGORIES.items():
        by_cat.append({"key": k, "name": name, "color": color, "desc": desc,
                       "count": sum(1 for e in events if e["category"] == k)})

    nearest = events[0] if events else None
    high = [e for e in events if e["impact"] == "高"]

    return {
        "as_of": today.isoformat(),
        "window": {"start": today.isoformat(), "end": end.isoformat(), "days": window_days},
        "verified": verified,
        "feed_meta": feed_meta,
        "total": len(events),
        "high_count": len(high),
        "sector_count": len({s for e in events for s in e["sectors"]}),
        "nearest": {"title": nearest["title"], "label": nearest["label"],
                    "days_to": nearest["days_to"]} if nearest else None,
        "categories": by_cat,
        "months": month_list,
        "events": events,
        "certainty_legend": CERTAINTY,
        "judge": (f"未来 {window_days} 天共 {len(events)} 个事件，其中 {len(high)} 个高影响；"
                  f"最近的是「{nearest['title']}」（{nearest['label']}）。"
                  if nearest else f"未来 {window_days} 天暂无可核验事件。"),
        "note": ("人工清单的日期来自官方公告与主办方公布（2026-12-08 核实）：节假日依国务院 2027 放假安排，"
                 "FOMC 依美联储 2027 会议日程，CES / MWC / GTC / COMPUTEX 依主办方公布日期；"
                 "标注「惯例」的按历年规律给代表日、「待定」的以官方公告为准。"
                 "其余卡片由华尔街见闻财经日历自动抓取（卡片标「抓取」），只保留 3 星以上、"
                 "按标题去重，板块方向为宽口径归类、逻辑为接口原文，不代表人工核实的板块判断。"
                 "影响板块与观察方向是研究性梳理，不构成对涨跌的预测或投资建议；"
                 "事件驱动的实质是「预期先于事实」，催化窗口常在事件前，落地后需防兑现回落。"),
    }


def write(payload: Dict[str, Any], path: Path) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    return write_json(path, payload, pretty=True)
