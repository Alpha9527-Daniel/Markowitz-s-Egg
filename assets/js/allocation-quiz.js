/**
 * 配置测验：十题定风险档 → 大类权重 → 按目标缺口反推需要多少投入。
 * 纯前端、无后端；答案与目标写进 URL，可以分享同一个结果。
 * 收益三档是情景假设而非预测，文案里不出现"建议买入"一类措辞。
 */
(function () {
  'use strict';

  var QUESTIONS = [
    {
      q: '你今年多大？',
      hint: '年龄决定还有多少时间修复亏损',
      opts: [['30 岁以下', 3], ['31–40 岁', 2], ['41–50 岁', 2], ['51–60 岁', 1], ['60 岁以上', 0]]
    },
    {
      q: '家庭收入的稳定性？',
      hint: '收入越稳，越能承担组合波动',
      opts: [['双职工，都很稳定', 3], ['一方稳定、一方波动', 2], ['收入与业绩强相关', 1], ['收入不稳定或单点依赖', 0]]
    },
    {
      q: '每月能稳定结余多少？',
      hint: '结余率决定定投能不能持续',
      opts: [['一半以上', 3], ['30%–50%', 2], ['10%–30%', 1], ['10% 以下', 0]]
    },
    {
      q: '这笔钱大概多久不用？',
      hint: '期限是配置的第一约束',
      opts: [['10 年以上', 3], ['5–10 年', 2], ['2–5 年', 1], ['2 年内可能要用', 0]]
    },
    {
      q: '家庭负债（房贷、经营贷）大约是年收入的？',
      hint: '杠杆已经很高时，组合要更保守',
      opts: [['没有负债', 3], ['1 倍以内', 2], ['1–3 倍', 1], ['3 倍以上', 0]]
    },
    {
      q: '紧急备用金能覆盖几个月开支？',
      hint: '没有备用金，回撤时会被迫卖出',
      opts: [['12 个月以上', 3], ['6–12 个月', 2], ['3–6 个月', 1], ['不到 3 个月', 0]]
    },
    {
      q: '过去主要买过什么？',
      hint: '经历过的波动，才算真的承受过',
      opts: [['只有存款、货基', 0], ['债券基金、理财', 1], ['混合或指数基金', 2], ['个股、行业主题、杠杆品种', 3]]
    },
    {
      q: '如果组合一个月跌了 15%，你会？',
      hint: '这是最有效的一道题',
      opts: [['全部卖出', 0], ['卖出一部分', 1], ['什么都不做', 2], ['按计划加仓', 3]]
    },
    {
      q: '你的收入与股市或某个行业的景气相关吗？',
      hint: '收入本身高相关时，权益要打折',
      opts: [['完全无关', 3], ['有一点相关', 2], ['高度相关', 1], ['就是同一行业', 0]]
    },
    {
      q: '长期看，你更在意哪件事？',
      hint: '目标和手段要一致',
      opts: [['本金不能明显缩水', 0], ['稳中有升，跑赢通胀', 1], ['长期增值，接受阶段性回撤', 2], ['追求高弹性，能忍受大起大落', 3]]
    }
  ];

  var PROFILES = [
    {
      key: 'conservative', name: '保守', max: 6, tone: '把钱的安全放在第一位',
      w: { eq: 0.20, bond: 0.75, gold: 0.05 },
      ret: { low: 0.02, mid: 0.03, high: 0.04 },
      desc: '权益只做小幅参与，主要靠债券和存款类资产。适合临近用钱、收入波动大、或第一次接触净值型产品的家庭。'
    },
    {
      key: 'steady', name: '稳健', max: 12, tone: '先不亏，再谈赚',
      w: { eq: 0.35, bond: 0.60, gold: 0.05 },
      ret: { low: 0.03, mid: 0.045, high: 0.06 },
      desc: '固收仍是主体，权益用来对抗通胀。回撤大概在 8%–12% 这一档，需要能接受账户一年不涨。'
    },
    {
      key: 'balanced', name: '平衡', max: 18, tone: '股债各一半，靠再平衡吃饭',
      w: { eq: 0.50, bond: 0.42, gold: 0.08 },
      ret: { low: 0.04, mid: 0.06, high: 0.08 },
      desc: '经典的五五开。它的价值不在收益最高，而在股债不同步——跌的时候有东西能卖，涨的时候有东西能拿。'
    },
    {
      key: 'growth', name: '成长', max: 24, tone: '用时间换空间',
      w: { eq: 0.65, bond: 0.27, gold: 0.08 },
      ret: { low: 0.05, mid: 0.075, high: 0.10 },
      desc: '期限在 5 年以上、收入稳定、见过 20% 以上回撤还能拿住，才适合这一档。'
    },
    {
      key: 'aggressive', name: '进取', max: 30, tone: '高波动是成本，不是意外',
      w: { eq: 0.80, bond: 0.12, gold: 0.08 },
      ret: { low: 0.06, mid: 0.09, high: 0.12 },
      desc: '权益占八成，回撤可能超过 30%。只有长期不用、且现金流很稳的钱才放进来。'
    }
  ];

  var GOALS = {
    retire: { p: 50, m: 3000, n: 20, t: 200 },
    edu: { p: 30, m: 2500, n: 10, t: 100 },
    house: { p: 40, m: 6000, n: 5, t: 80 },
    fire: { p: 80, m: 8000, n: 25, t: 500 }
  };

  var answers = new Array(QUESTIONS.length).fill(-1);
  var els = {};

  function score() {
    return answers.reduce(function (acc, a, i) {
      return acc + (a >= 0 ? QUESTIONS[i].opts[a][1] : 0);
    }, 0);
  }

  function answeredCount() {
    return answers.filter(function (a) { return a >= 0; }).length;
  }

  function profileFor(s) {
    for (var i = 0; i < PROFILES.length; i++) if (s <= PROFILES[i].max) return PROFILES[i];
    return PROFILES[PROFILES.length - 1];
  }

  function wan(x) {
    if (Math.abs(x) >= 10000) return (x / 10000).toFixed(2) + ' 亿';
    return x.toFixed(1) + ' 万';
  }

  function fv(principalWan, monthlyYuan, years, rate) {
    var m = monthlyYuan / 10000;
    var n = Math.round(years * 12);
    var rm = Math.pow(1 + rate, 1 / 12) - 1;
    var growth = Math.pow(1 + rm, n);
    if (rm <= 1e-9) return principalWan + m * n;
    return principalWan * growth + m * (growth - 1) / rm;
  }

  function requiredMonthly(principalWan, targetWan, years, rate) {
    var n = Math.round(years * 12);
    var rm = Math.pow(1 + rate, 1 / 12) - 1;
    var growth = Math.pow(1 + rm, n);
    if (rm <= 1e-9) return Math.max(0, (targetWan - principalWan) / n) * 10000;
    var need = (targetWan - principalWan * growth) * rm / (growth - 1);
    return Math.max(0, need) * 10000;
  }

  function renderQuestions() {
    els.questions.innerHTML = QUESTIONS.map(function (item, qi) {
      var opts = item.opts.map(function (opt, oi) {
        var active = answers[qi] === oi ? ' is-on' : '';
        return '<button type="button" class="qz-opt' + active + '" data-q="' + qi + '" data-o="' + oi + '">' +
          '<span class="qz-opt-dot"></span>' + opt[0] + '</button>';
      }).join('');
      return '<div class="qz-q">' +
        '<div class="qz-q-head"><span class="qz-q-num">' + String(qi + 1).padStart(2, '0') + '</span>' +
        '<span class="qz-q-title">' + item.q + '</span>' +
        '<span class="qz-q-hint">' + item.hint + '</span></div>' +
        '<div class="qz-opts">' + opts + '</div>' +
        '</div>';
    }).join('');

    els.questions.querySelectorAll('.qz-opt').forEach(function (btn) {
      btn.addEventListener('click', function () {
        var qi = Number(btn.getAttribute('data-q'));
        var oi = Number(btn.getAttribute('data-o'));
        answers[qi] = answers[qi] === oi ? -1 : oi;
        renderQuestions();
        update();
      });
    });
  }

  function bars(w) {
    var rows = [
      ['权益', w.eq, 'var(--up)'],
      ['固收', w.bond, 'var(--gold)'],
      ['黄金', w.gold, 'var(--gold-2)']
    ];
    return rows.map(function (r) {
      return '<div class="qz-wrow">' +
        '<span class="qz-wname">' + r[0] + '</span>' +
        '<div class="qz-bar"><i style="width:' + (r[1] * 100).toFixed(1) + '%;background:' + r[2] + '"></i></div>' +
        '<span class="qz-wval">' + (r[1] * 100).toFixed(0) + '%</span></div>';
    }).join('');
  }

  function renderCard() {
    var done = answeredCount();
    els.progress.textContent = '已答 ' + done + ' / ' + QUESTIONS.length;
    if (done < QUESTIONS.length) {
      els.score.textContent = '还差 ' + (QUESTIONS.length - done) + ' 题';
      els.card.innerHTML = '<div class="qz-empty">答完上面的题，这里会给出风险档与对应的大类权重。</div>';
      return null;
    }
    var s = score();
    var p = profileFor(s);
    els.score.textContent = s + ' 分 / ' + PROFILES[PROFILES.length - 1].max + ' 分 · ' + p.name;

    var ret = p.ret;
    els.card.innerHTML =
      '<div class="qz-card">' +
      '<div class="qz-card-head">' +
      '<span class="qz-badge">' + p.name + '型</span>' +
      '<span class="qz-tone">' + p.tone + '</span>' +
      '<span class="qz-score-mini">' + s + ' / ' + PROFILES[PROFILES.length - 1].max + ' 分</span>' +
      '</div>' +
      '<div class="qz-grid">' +
      '<div class="qz-weights">' + bars(p.w) +
      '<div class="qz-wfoot">大类权重 · 现金与 2 年内要用的钱另放，不在此列</div></div>' +
      '<div class="qz-desc">' + p.desc +
      '<div class="qz-ret">长期情景假设：<b>' + (ret.low * 100).toFixed(0) + '% / ' + (ret.mid * 100).toFixed(1) +
      '% / ' + (ret.high * 100).toFixed(0) + '%</b>（低 / 中 / 高）</div>' +
      '<a class="qz-link" href="' + window.QZ_CONFIG.home + 'allocation/bl/">拿这个权重去 BL 配置器调结构 →</a>' +
      '</div></div></div>';
    return p;
  }

  function planInputs() {
    return {
      p: Math.max(0, Number(els.p.value) || 0),
      m: Math.max(0, Number(els.m.value) || 0),
      n: Math.min(40, Math.max(1, Number(els.n.value) || 1)),
      t: Math.max(1, Number(els.t.value) || 1)
    };
  }

  function renderPlan(profile) {
    var v = planInputs();
    if (!profile) {
      els.plan.innerHTML = '<div class="qz-empty">先把十道题答完，缺口才有一致的收益率假设可用。</div>';
      return;
    }
    var rows = [['低', profile.ret.low], ['中', profile.ret.mid], ['高', profile.ret.high]].map(function (r) {
      var end = fv(v.p, v.m, v.n, r[1]);
      var gap = v.t - end;
      var need = requiredMonthly(v.p, v.t, v.n, r[1]);
      var gapCls = gap > 0 ? 'down' : 'up';
      return '<tr><td>' + r[0] + ' · ' + (r[1] * 100).toFixed(1) + '%</td>' +
        '<td class="num">' + wan(end) + '</td>' +
        '<td class="num ' + gapCls + '">' + (gap > 0 ? '缺 ' + wan(gap) : '超 ' + wan(-gap)) + '</td>' +
        '<td class="num">' + Math.round(need).toLocaleString('zh-CN') + ' 元</td></tr>';
    }).join('');

    var midRow = fv(v.p, v.m, v.n, profile.ret.mid);
    var midGap = v.t - midRow;
    els.plan.innerHTML =
      '<div class="table-wrap"><table class="table qz-table">' +
      '<thead><tr><th>情景</th><th class="num">' + v.n + ' 年后</th><th class="num">目标 ' + v.t + ' 万</th><th class="num">需要的月投入</th></tr></thead>' +
      '<tbody>' + rows + '</tbody></table></div>' +
      '<p class="ov-call">中档情景下，' + v.p + ' 万本金加每月 ' + v.m.toLocaleString('zh-CN') + ' 元，' + v.n + ' 年后约 ' +
      wan(midRow) + '，' + (midGap > 0 ? '离目标还差 ' + wan(midGap) + '。把月投入提到 ' +
        Math.round(requiredMonthly(v.p, v.t, v.n, profile.ret.mid)).toLocaleString('zh-CN') + ' 元可以补齐，' :
        '已经超过目标 ' + wan(-midGap) + '，不必为了"跑赢"再加大风险。') +
      '差额由两个变量决定：投入和时间——调整它们比预测收益率靠谱得多。</p>';
  }

  function syncURL() {
    var a = answers.map(function (x) { return x < 0 ? '-' : String(x); }).join('');
    var v = planInputs();
    var q = [];
    if (a.indexOf('-') === -1) q.push('a=' + a);
    q.push('p=' + v.p, 'm=' + v.m, 'n=' + v.n, 't=' + v.t);
    window.history.replaceState(null, '', window.location.pathname + '?' + q.join('&'));
  }

  function readURL() {
    var params = new URLSearchParams(window.location.search);
    var a = params.get('a');
    if (a && a.length === QUESTIONS.length) {
      for (var i = 0; i < a.length; i++) {
        var d = a.charAt(i);
        if (d === '-') continue;
        var n = Number(d);
        if (n >= 0 && n < QUESTIONS[i].opts.length) answers[i] = n;
      }
    }
    ['p', 'm', 'n', 't'].forEach(function (k) {
      var val = params.get(k);
      if (val !== null && !isNaN(Number(val))) els[k].value = val;
    });
  }

  function update() {
    var profile = renderCard();
    renderPlan(profile);
    syncURL();
  }

  function init() {
    els = {
      questions: document.getElementById('qz-questions'),
      progress: document.getElementById('qz-progress'),
      score: document.getElementById('qz-score'),
      card: document.getElementById('qz-card'),
      plan: document.getElementById('qz-plan'),
      p: document.getElementById('qz-p'),
      m: document.getElementById('qz-m'),
      n: document.getElementById('qz-n'),
      t: document.getElementById('qz-t')
    };
    readURL();
    renderQuestions();
    ['p', 'm', 'n', 't'].forEach(function (k) {
      els[k].addEventListener('input', update);
    });
    document.querySelectorAll('[data-goal]').forEach(function (btn) {
      btn.addEventListener('click', function () {
        var g = GOALS[btn.getAttribute('data-goal')];
        els.p.value = g.p; els.m.value = g.m; els.n.value = g.n; els.t.value = g.t;
        update();
      });
    });
    update();
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
  } else {
    init();
  }
})();
