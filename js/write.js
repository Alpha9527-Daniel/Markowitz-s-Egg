/**
 * write.js — 写作台
 * 左边清单、右边编辑器；保存走本地写服务（scripts/write_server.py）。
 * 服务不在线时降级：正文暂存 localStorage，可复制或下载 .md。
 */
(function () {
  'use strict';

  var API = 'http://127.0.0.1:1777';
  var DRAFT_KEY = 'egg:thought:draft';
  var app = document.querySelector('[data-write]');
  if (!app) return;

  var el = {
    list: app.querySelector('[data-list]'),
    count: app.querySelector('[data-count]'),
    search: app.querySelector('[data-search]'),
    sync: app.querySelector('[data-sync]'),
    syncText: app.querySelector('[data-sync-text]'),
    title: app.querySelector('[data-title]'),
    date: app.querySelector('[data-date]'),
    slug: app.querySelector('[data-slug]'),
    tags: app.querySelector('[data-tags]'),
    summary: app.querySelector('[data-summary]'),
    draft: app.querySelector('[data-draft]'),
    body: app.querySelector('[data-body]'),
    preview: app.querySelector('[data-preview]'),
    status: app.querySelector('[data-status]'),
    outline: app.querySelector('[data-outline]'),
    save: app.querySelector('[data-save]'),
    newBtn: app.querySelector('[data-new]'),
    copy: app.querySelector('[data-copy]'),
    download: app.querySelector('[data-download]'),
    remove: app.querySelector('[data-remove]'),
    publish: app.querySelector('[data-publish]'),
    localLink: document.querySelector('[data-local-link]'),
    notice: document.querySelector('[data-offline]')
  };

  var state = {
    slug: null,
    online: false,
    pub: null,
    autoSlug: true,
    mode: 'write',
    items: [],
    saved: '',
    timer: null
  };

  // ------------------------------------------------------------ 小工具

  function pad(n) { return String(n).padStart(2, '0'); }

  function today() {
    var d = new Date();
    return d.getFullYear() + '-' + pad(d.getMonth() + 1) + '-' + pad(d.getDate());
  }

  function stamp() {
    var d = new Date();
    return '' + d.getFullYear() + pad(d.getMonth() + 1) + pad(d.getDate()) + '-' + pad(d.getHours()) + pad(d.getMinutes());
  }

  function esc(s) {
    return String(s).replace(/[&<>"]/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c];
    });
  }

  function fields() {
    return {
      title: el.title.value.trim(),
      date: el.date.value || today(),
      slug: el.slug.value.trim(),
      tags: el.tags.value.trim(),
      summary: el.summary.value.trim(),
      draft: el.draft.checked,
      body: el.body.value
    };
  }

  function snapshot() { return JSON.stringify(fields()); }

  function setStatus(text, tone) {
    el.status.textContent = text;
    el.status.dataset.tone = tone || '';
  }

  // Hugo 保存后会热重载整页，所以把“当前这篇”写进地址栏，重载后能自动回到这一篇
  function setUrl(slug) {
    try {
      history.replaceState(null, '', location.pathname + (slug ? '?slug=' + encodeURIComponent(slug) : ''));
    } catch (e) { /* file:// 之类不支持就算了 */ }
  }

  // Hugo 保存后会整页重载。把光标和滚动位置存进 sessionStorage，回来时还原，
  // 否则每存一次光标就跳回标题，写着写着像被打断。
  var CARET_KEY = 'egg:thought:caret';

  function keepCaret(slug) {
    try {
      sessionStorage.setItem(CARET_KEY, JSON.stringify({
        slug: slug, pos: el.body.selectionStart, scroll: window.scrollY
      }));
    } catch (e) { /* ignore */ }
  }

  function restoreCaret() {
    var raw;
    try { raw = sessionStorage.getItem(CARET_KEY); } catch (e) { return false; }
    if (!raw) return false;
    try { sessionStorage.removeItem(CARET_KEY); } catch (e) { /* ignore */ }
    var c;
    try { c = JSON.parse(raw); } catch (e) { return false; }
    if (!c || c.slug !== state.slug) return false;
    el.body.focus();
    var pos = Math.min(c.pos || 0, el.body.value.length);
    el.body.setSelectionRange(pos, pos);
    window.scrollTo(0, c.scroll || 0);
    return true;
  }

  function setSync(on) {
    state.online = on;
    el.sync.dataset.state = on ? 'on' : 'off';
    el.syncText.textContent = on ? '已连接本地写作服务' : '线上只读 · 草稿只在本机浏览器';
    if (el.notice) el.notice.hidden = on;
    // 发布按钮只在本机写作服务在线时出现：访客看到的是只读页
    if (el.publish) el.publish.hidden = !on;
    if (el.localLink) el.localLink.hidden = !on;
  }

  function slugify(title) {
    var words = (title.match(/[a-zA-Z0-9]+/g) || []).map(function (w) { return w.toLowerCase(); });
    var slug = words.join('-').slice(0, 60).replace(/^-+|-+$/g, '');
    // 太短或纯数字的英文片段做不出好链接，退回到日期编号
    return slug.length >= 4 && /[a-z]/.test(slug) ? slug : 'note-' + stamp();
  }

  function markdown() {
    var f = fields();
    var tags = f.tags.split(/[,，]/).map(function (t) { return t.trim(); }).filter(Boolean);
    var out = ['---', 'title: ' + JSON.stringify(f.title || '无标题'), 'date: ' + f.date + 'T00:00:00+08:00'];
    out.push('draft: ' + (f.draft ? 'true' : 'false'));
    out.push('type: "thought"');
    if (tags.length) {
      out.push('tags:');
      tags.forEach(function (t) { out.push('  - ' + JSON.stringify(t)); });
    } else {
      out.push('tags: []');
    }
    out.push('summary: ' + JSON.stringify(f.summary));
    out.push('---', '');
    out.push(f.body.replace(/^\n+/, '').replace(/\s+$/, ''));
    return out.join('\n') + '\n';
  }

  // ------------------------------------------------------------ Markdown → HTML

  function inline(s) {
    s = esc(s);
    s = s.replace(/`([^`]+)`/g, '<code>$1</code>');
    s = s.replace(/!\[([^\]]*)\]\(([^)\s]+)\)/g, '<img alt="$1" src="$2">');
    s = s.replace(/\[([^\]]+)\]\(([^)\s]+)\)/g, '<a href="$2">$1</a>');
    s = s.replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>');
    s = s.replace(/(^|[^*])\*([^*\s][^*]*)\*/g, '$1<em>$2</em>');
    return s;
  }

  function mdToHtml(md) {
    var lines = md.replace(/\r\n/g, '\n').split('\n');
    var html = '', list = null, para = [], code = null;

    function flushPara() {
      if (para.length) { html += '<p>' + para.map(inline).join('<br>') + '</p>'; para = []; }
    }
    function closeList() {
      if (list) { html += '</' + list + '>'; list = null; }
    }

    lines.forEach(function (line) {
      var m;
      if (code !== null) {
        if (/^```/.test(line)) { html += '<pre><code>' + esc(code.join('\n')) + '</code></pre>'; code = null; }
        else code.push(line);
        return;
      }
      if (/^```/.test(line)) { flushPara(); closeList(); code = []; return; }

      if (!line.trim()) { flushPara(); closeList(); return; }

      if ((m = line.match(/^(#{1,4})\s+(.*)$/))) {
        flushPara(); closeList();
        var n = m[1].length;
        html += '<h' + n + '>' + inline(m[2]) + '</h' + n + '>';
        return;
      }
      if (/^([-*_]\s*){3,}$/.test(line.trim())) { flushPara(); closeList(); html += '<hr>'; return; }
      if ((m = line.match(/^>\s?(.*)$/))) {
        flushPara(); closeList();
        html += '<blockquote><p>' + inline(m[1]) + '</p></blockquote>';
        return;
      }
      if ((m = line.match(/^\s*[-*+]\s+(.*)$/))) {
        flushPara();
        if (list !== 'ul') { closeList(); html += '<ul>'; list = 'ul'; }
        html += '<li>' + inline(m[1]) + '</li>';
        return;
      }
      if ((m = line.match(/^\s*\d+[.)]\s+(.*)$/))) {
        flushPara();
        if (list !== 'ol') { closeList(); html += '<ol>'; list = 'ol'; }
        html += '<li>' + inline(m[1]) + '</li>';
        return;
      }
      para.push(line);
    });

    if (code !== null) html += '<pre><code>' + esc(code.join('\n')) + '</code></pre>';
    flushPara(); closeList();
    return html;
  }

  // ------------------------------------------------------------ 编辑器行为

  function autoGrow() {
    el.body.style.height = 'auto';
    el.body.style.height = Math.max(el.body.scrollHeight, 240) + 'px';
  }

  function updateCount() {
    var text = el.body.value;
    var cjk = (text.match(/[\u4e00-\u9fa5]/g) || []).length;
    var words = (text.replace(/[\u4e00-\u9fa5]/g, ' ').match(/[A-Za-z0-9]+/g) || []).length;
    var heads = (text.match(/^#{1,4}\s+/gm) || []).length;
    var dirty = snapshot() !== state.saved;
    if (dirty) {
      setStatus('未保存 · ' + (cjk + words) + ' 字' + (heads ? ' · ' + heads + ' 个小标题' : ''), 'warn');
    }
  }

  function renderPreview() {
    var md = el.body.value.trim();
    el.preview.innerHTML = md ? mdToHtml(md) : '<p class="flat">还没有正文。</p>';
  }

  function setMode(mode) {
    state.mode = mode;
    app.querySelectorAll('[data-mode]').forEach(function (b) {
      b.dataset.on = String(b.dataset.mode === mode);
    });
    var isPreview = mode === 'preview';
    el.body.hidden = isPreview;
    el.preview.hidden = !isPreview;
    if (isPreview) renderPreview(); else { el.body.focus(); autoGrow(); }
  }

  function renderOutline() {
    var heads = [];
    el.body.value.split('\n').forEach(function (line, i) {
      var m = line.match(/^(#{1,4})\s+(.*)$/);
      if (m) heads.push({ level: m[1].length, text: m[2], line: i });
    });
    if (!heads.length) {
      el.outline.innerHTML = '<div class="write-empty">正文里用 H2 / H3 打小标题，这里会列出结构。</div>';
      return;
    }
    el.outline.innerHTML = heads.map(function (h, i) {
      return '<button type="button" data-jump="' + h.line + '" data-level="' + h.level + '">' +
        esc(h.text || '（空标题）') + '</button>';
    }).join('');
  }

  function jumpTo(line) {
    var lines = el.body.value.split('\n');
    var pos = 0;
    for (var i = 0; i < line; i++) pos += lines[i].length + 1;
    el.body.focus();
    el.body.setSelectionRange(pos, pos + (lines[line] || '').length);
    var ratio = pos / Math.max(el.body.value.length, 1);
    el.body.scrollTop = ratio * el.body.scrollHeight;
    el.outline.hidden = true;
  }

  function insert(prefix, suffix, placeholder) {
    var start = el.body.selectionStart, end = el.body.selectionEnd;
    var value = el.body.value;
    var picked = value.slice(start, end) || placeholder || '';
    var next = value.slice(0, start) + prefix + picked + (suffix || '') + value.slice(end);
    el.body.value = next;
    el.body.focus();
    el.body.setSelectionRange(start + prefix.length, start + prefix.length + picked.length);
    onEdit();
  }

  function prefixLines(prefix) {
    var start = el.body.selectionStart, end = el.body.selectionEnd;
    var value = el.body.value;
    var lineStart = value.lastIndexOf('\n', start - 1) + 1;
    var lineEnd = value.indexOf('\n', end);
    if (lineEnd === -1) lineEnd = value.length;
    var block = value.slice(lineStart, lineEnd) || '一段话';
    var next = value.slice(0, lineStart) +
      block.split('\n').map(function (l) { return prefix + l; }).join('\n') +
      value.slice(lineEnd);
    el.body.value = next;
    el.body.focus();
    el.body.setSelectionRange(lineStart, lineStart + block.split('\n').map(function (l) { return prefix + l; }).join('\n').length);
    onEdit();
  }

  function applyAction(action) {
    if (state.mode === 'preview') setMode('write');
    switch (action) {
      case 'h2': prefixLines('## '); break;
      case 'h3': prefixLines('### '); break;
      case 'bold': insert('**', '**', '加粗的话'); break;
      case 'italic': insert('*', '*', '强调'); break;
      case 'quote': prefixLines('> '); break;
      case 'list': prefixLines('- '); break;
      case 'link': insert('[', '](https://)', '链接文字'); break;
      case 'hr': insert('\n\n---\n\n', '', ''); break;
    }
  }

  function onEdit() {
    autoGrow();
    updateCount();
    if (state.mode === 'preview') renderPreview();
    if (!el.outline.hidden) renderOutline();
    saveDraft();
    // 标题联动文件名，仅在没有历史文件名时
    if (state.autoSlug && !state.slug) {
      el.slug.value = slugify(el.title.value);
    }
  }

  function saveDraft() {
    try {
      localStorage.setItem(DRAFT_KEY, JSON.stringify({ at: Date.now(), slug: state.slug, data: fields() }));
    } catch (e) { /* 隐身模式忽略 */ }
  }

  function clearDraft() {
    try { localStorage.removeItem(DRAFT_KEY); } catch (e) { /* ignore */ }
  }

  function restoreDraft() {
    var raw;
    try { raw = localStorage.getItem(DRAFT_KEY); } catch (e) { return false; }
    if (!raw) return false;
    var d;
    try { d = JSON.parse(raw); } catch (e) { return false; }
    if (!d || !d.data || (!d.data.title && !d.data.body)) return false;
    fill(d.data, d.slug);
    state.autoSlug = false;
    state.saved = '';
    setStatus('已恢复上次未保存的草稿', 'warn');
    return true;
  }

  function fill(d, slug) {
    el.title.value = d.title || '';
    el.date.value = d.date || today();
    el.slug.value = d.slug || (slug || '');
    el.tags.value = d.tags || '';
    el.summary.value = d.summary || '';
    el.draft.checked = !!d.draft;
    el.body.value = d.body || '';
    autoGrow();
    updateCount();
    renderOutline();
    if (state.mode === 'preview') renderPreview();
  }

  function newDoc() {
    state.slug = null;
    state.autoSlug = true;
    state.saved = '';
    setUrl(null);
    fill({ date: today(), tags: '', summary: '', body: '', title: '', slug: '' });
    el.slug.value = '';
    el.slug.placeholder = 'note-' + stamp();
    setStatus('新的一篇，还没保存');
    syncRemove();
    renderList();
    el.title.focus();
    saveDraft();
  }

  // ------------------------------------------------------------ 与本地服务通信

  function api(path, options) {
    return fetch(API + path, Object.assign({ cache: 'no-store' }, options)).then(function (r) {
      return r.json().then(function (body) {
        if (!r.ok) throw new Error(body.error || ('HTTP ' + r.status));
        return body;
      });
    });
  }

  function ping() {
    var ctrl = new AbortController();
    var timer = setTimeout(function () { ctrl.abort(); }, 1500);
    return fetch(API + '/api/health', { signal: ctrl.signal, cache: 'no-store' })
      .then(function (r) { return r.ok; })
      .catch(function () { return false; })
      .then(function (ok) { clearTimeout(timer); setSync(ok); return ok; });
  }

  function loadPublishStatus() {
    return api('/api/publish/status').then(function (st) {
      state.pub = st;
      return st;
    }).catch(function () { state.pub = null; });
  }

  function publish() {
    if (!state.online) { setStatus('发布需要本机写作服务', 'bad'); return; }
    if (!state.slug || snapshot() !== state.saved) {
      setStatus('先点「保存」，把改动写进文件再发布', 'warn');
      return;
    }
    var st = state.pub || {};
    var where = st.remote
      ? '将提交并推送到 ' + (st.remotes || []).join('、')
      : '仓库尚未配置 GitHub 远端，只会提交到本地，不会上线';
    if (!window.confirm('《' + (el.title.value || state.slug) + '》\n' +
        '文件：content/thoughts/' + state.slug + '.md\n' + where + '\n\n继续发布？')) return;

    setStatus('发布中……');
    api('/api/publish', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ slug: state.slug, push: true })
    }).then(function (res) {
      if (!res.committed) { setStatus(res.note || '没有新改动', 'warn'); return; }
      setStatus(res.pushed
        ? ('已发布 · ' + res.sha + ' · 已推送上线')
        : ('已提交本地 · ' + res.sha + '；' + (res.note || '未推送')),
        res.pushed ? 'ok' : 'warn');
      return loadPublishStatus();
    }).catch(function (e) { setStatus('发布失败：' + e.message, 'bad'); });
  }

  function loadList() {
    return api('/api/thoughts').then(function (res) {
      state.items = res.items || [];
      renderList();
      el.count.textContent = state.items.length;
    }).catch(function () {
      el.list.innerHTML = '<div class="write-empty">本地清单读不到。<br>已发布的随想去 <a class="link" href="../thoughts/">随想列表</a>；要在这里写，先在自己电脑上跑 <code>python scripts/write_server.py</code>。</div>';
    });
  }

  function syncRemove() {
    if (el.remove) el.remove.hidden = !state.slug;
  }

  function renderList() {
    var q = (el.search.value || '').trim().toLowerCase();
    var items = state.items.filter(function (it) {
      if (!q) return true;
      return (it.title + ' ' + (it.tags || []).join(' ')).toLowerCase().indexOf(q) !== -1;
    });
    if (!items.length) {
      el.list.innerHTML = '<div class="write-empty">' +
        (state.items.length ? '没有匹配的随想。' : '还没有随想。右边写第一篇，保存后就出现在这里。') + '</div>';
      return;
    }
    el.list.innerHTML = items.map(function (it) {
      var meta = [it.date, (it.tags || []).join(' / ')].filter(Boolean).join('　');
      return '<button type="button" class="write-item" data-open-slug="' + esc(it.slug) + '"' +
        (it.slug === state.slug ? ' data-active="true"' : '') + '>' +
        '<span class="write-item-title">' + esc(it.title) + '</span>' +
        '<span class="write-item-meta"><span class="dot"></span>' + esc(meta) +
        (it.draft ? '　草稿' : '') + '</span></button>';
    }).join('');
  }

  function openDoc(slug) {
    if (snapshot() !== state.saved && (el.title.value || el.body.value)) {
      if (!window.confirm('当前这篇还没保存，切走会丢掉。继续？')) return;
    }
    api('/api/thoughts/' + slug).then(function (doc) {
      state.slug = doc.slug;
      state.autoSlug = false;
      setUrl(doc.slug);
      fill({
        title: doc.title, date: doc.date, slug: doc.slug,
        tags: (doc.tags || []).join(', '), summary: doc.summary,
        draft: doc.draft, body: doc.body
      }, doc.slug);
      state.saved = snapshot();
      syncRemove();
      setStatus('已载入 ' + (doc.file || doc.slug), 'ok');
      renderList();
      clearDraft();
      if (!restoreCaret()) el.title.focus();
    }).catch(function (e) {
      setStatus('打不开：' + e.message, 'bad');
    });
  }

  function save() {
    var f = fields();
    if (!f.title) { setStatus('先给这篇起个标题', 'bad'); el.title.focus(); return; }
    if (!f.slug) f.slug = slugify(f.title);
    el.slug.value = f.slug;

    if (!state.online) {
      saveDraft();
      setStatus('线上只读：已存本机草稿，点「下载 .md」带走', 'warn');
      return;
    }

    var isUpdate = !!state.slug;
    // 标签按逗号切成数组再发：服务端拿到裸字符串会按字符拆开写成 front matter
    var payload = {
      title: f.title, date: f.date, slug: f.slug, summary: f.summary,
      draft: f.draft, body: f.body,
      tags: f.tags.split(/[,，]/).map(function (t) { return t.trim(); }).filter(Boolean)
    };

    keepCaret(f.slug);
    setStatus('保存中……');
    api('/api/thoughts', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload)
    }).then(function (res) {
      state.slug = res.slug;
      state.autoSlug = false;
      setUrl(res.slug);
      state.saved = snapshot();
      syncRemove();
      setStatus((isUpdate ? '已更新 · ' : '已保存 · ') + res.rel, 'ok');
      clearDraft();
      return loadList();
    }).catch(function (e) {
      setStatus('保存失败：' + e.message + (state.online ? '' : '（写作服务没启动）'), 'bad');
      saveDraft();
    });
  }

  function removeDoc() {
    if (!state.slug) return;
    if (!window.confirm('把《' + (el.title.value || state.slug) + '》移到回收目录？\n文件会放到 .cache/trash/，还能捡回来。')) return;
    api('/api/thoughts/' + state.slug, { method: 'DELETE' }).then(function () {
      setStatus('已移到回收目录', 'ok');
      state.slug = null;
      newDoc();
      return loadList();
    }).catch(function (e) { setStatus('删除失败：' + e.message, 'bad'); });
  }

  // ------------------------------------------------------------ 事件

  el.title.addEventListener('input', function () {
    if (state.autoSlug && !state.slug) el.slug.value = slugify(el.title.value);
    onEdit();
  });
  el.slug.addEventListener('input', function () {
    state.autoSlug = false;
    el.slug.value = el.slug.value.toLowerCase().replace(/[^a-z0-9-]/g, '-');
    onEdit();
  });
  [el.date, el.tags, el.summary, el.draft].forEach(function (n) {
    n.addEventListener('input', onEdit);
    n.addEventListener('change', onEdit);
  });
  el.body.addEventListener('input', onEdit);
  el.body.addEventListener('keydown', function (e) {
    if (e.key === 'Tab') {
      e.preventDefault();
      insert('  ', '', '');
    }
  });

  app.querySelectorAll('[data-md]').forEach(function (b) {
    b.addEventListener('click', function () { applyAction(b.dataset.md); });
  });
  app.querySelectorAll('[data-mode]').forEach(function (b) {
    b.addEventListener('click', function () { setMode(b.dataset.mode); });
  });

  var outlineBtn = app.querySelector('[data-outline-toggle]');
  outlineBtn.addEventListener('click', function () {
    el.outline.hidden = !el.outline.hidden;
    if (!el.outline.hidden) { renderOutline(); outlineBtn.dataset.on = 'true'; }
    else outlineBtn.dataset.on = 'false';
  });
  el.outline.addEventListener('click', function (e) {
    var b = e.target.closest('[data-jump]');
    if (b) jumpTo(parseInt(b.dataset.jump, 10));
  });
  document.addEventListener('click', function (e) {
    if (!el.outline.hidden && !el.outline.contains(e.target) && !outlineBtn.contains(e.target)) {
      el.outline.hidden = true;
      outlineBtn.dataset.on = 'false';
    }
  });

  el.list.addEventListener('click', function (e) {
    var b = e.target.closest('[data-open-slug]');
    if (b) openDoc(b.dataset.openSlug);
  });
  el.search.addEventListener('input', renderList);
  el.newBtn.addEventListener('click', newDoc);
  el.save.addEventListener('click', save);
  el.copy.addEventListener('click', function () {
    navigator.clipboard.writeText(markdown()).then(function () {
      setStatus('Markdown 已复制到剪贴板', 'ok');
    }).catch(function () { setStatus('复制失败，手动全选吧', 'bad'); });
  });
  el.remove.addEventListener('click', removeDoc);
  if (el.publish) el.publish.addEventListener('click', publish);
  el.download.addEventListener('click', function () {
    var f = fields();
    var name = (f.date || today()) + '-' + (f.slug || slugify(f.title)) + '.md';
    var blob = new Blob([markdown()], { type: 'text/markdown;charset=utf-8' });
    var a = document.createElement('a');
    a.href = URL.createObjectURL(blob);
    a.download = name;
    a.click();
    setTimeout(function () { URL.revokeObjectURL(a.href); }, 2000);
    setStatus('已下载 ' + name, 'ok');
  });

  document.addEventListener('keydown', function (e) {
    var mod = e.metaKey || e.ctrlKey;
    if (mod && e.key.toLowerCase() === 's') { e.preventDefault(); save(); }
    if (mod && e.key.toLowerCase() === 'b') { e.preventDefault(); applyAction('bold'); }
    if (mod && e.key.toLowerCase() === 'i') { e.preventDefault(); applyAction('italic'); }
  });

  window.addEventListener('beforeunload', function (e) {
    if (snapshot() !== state.saved) {
      saveDraft();
      e.preventDefault();
      e.returnValue = '';
    }
  });

  // ------------------------------------------------------------ 启动

  el.date.value = today();
  syncRemove();
  autoGrow();
  renderOutline();
  setStatus('未保存');

  // 先把表单状态定下来，再谈网络：否则 ping 迟到会把已经写好的内容清掉
  var params = new URLSearchParams(location.search);
  var openSlug = params.get('slug');
  if (params.get('new') === '1') {
    newDoc();
  } else if (!openSlug && !restoreDraft()) {
    el.slug.placeholder = 'note-' + stamp();
  }
  if (openSlug) openDoc(openSlug);

  ping().then(function (ok) {
    if (ok) { loadPublishStatus(); return loadList(); }
    else {
      el.list.innerHTML = '<div class="write-empty">线上读不到本地清单。<br>已发布的随想去 <a class="link" href="../thoughts/">随想列表</a>；要在这里写，先在自己电脑上跑 <code>python scripts/write_server.py</code>。</div>';
    }
  });

  // 给“删除”留个入口：Ctrl/Cmd + Shift + Backspace
  document.addEventListener('keydown', function (e) {
    if ((e.metaKey || e.ctrlKey) && e.shiftKey && e.key === 'Backspace') {
      e.preventDefault();
      removeDoc();
    }
  });
})();
