/**
 * 站内搜索（Pagefind 静态索引）。
 * 索引在构建后由 `npx pagefind --site public` 生成到 /pagefind/；
 * 本地 `hugo server` 未跑 pagefind 时给出友好提示，不报未捕获错误。
 */
(function () {
  'use strict';
  var input = document.getElementById('search-input');
  var list = document.getElementById('search-results');
  var msg = document.getElementById('search-msg');
  if (!input || !list) return;

  var metaBase = document.querySelector('meta[name="me-base"]');
  var base = metaBase ? metaBase.getAttribute('content') || '/' : '/';
  var indexUrl = (window.ME_PAGEFIND_URL || (base.replace(/\/$/, '') + '/pagefind/pagefind.js'));
  var pagefind = null;
  var ready = null;

  function withBase(url) {
    if (!url) return '#';
    if (/^https?:\/\//.test(url)) return url;
    if (url.indexOf(base) === 0) return url;
    return base.replace(/\/$/, '') + '/' + url.replace(/^\//, '');
  }

  function load() {
    if (ready) return ready;
    ready = import(indexUrl).then(function (pf) {
      pagefind = pf;
      if (pf.init) pf.init();
      return pf;
    });
    return ready;
  }

  function render(items, query) {
    list.innerHTML = '';
    if (!items.length) {
      msg.textContent = '没有找到与「' + query + '」相关的内容。';
      return;
    }
    msg.textContent = '找到 ' + items.length + ' 条结果（按相关度排序）';
    items.forEach(function (r) {
      var a = document.createElement('a');
      a.className = 'search-item';
      a.href = withBase(r.url);
      var t = document.createElement('span');
      t.className = 'search-title';
      t.textContent = (r.meta && r.meta.title) || r.url;
      var e = document.createElement('span');
      e.className = 'search-excerpt';
      e.innerHTML = r.excerpt || '';
      a.appendChild(t);
      a.appendChild(e);
      list.appendChild(a);
    });
  }

  var timer = null;
  function run() {
    var q = input.value.trim();
    if (!q) {
      list.innerHTML = '';
      msg.textContent = '';
      return;
    }
    msg.textContent = '搜索中…';
    load().then(function (pf) {
      return pf.search(q);
    }).then(function (search) {
      return Promise.all(search.results.slice(0, 20).map(function (r) { return r.data(); }));
    }).then(function (items) {
      render(items, q);
    }).catch(function (err) {
      msg.textContent = '搜索索引尚未生成：请在构建后运行 Pagefind，或部署线上版本使用。';
      if (window.console) console.warn('[search]', err);
    });
  }

  input.addEventListener('input', function () {
    clearTimeout(timer);
    timer = setTimeout(run, 220);
  });

  // 支持 ?q= 直达
  try {
    var q0 = new URLSearchParams(window.location.search).get('q');
    if (q0) { input.value = q0; run(); }
  } catch (e) { /* ignore */ }
})();
