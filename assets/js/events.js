/**
 * events.js — 事件驱动页的类别 / 影响度筛选。
 * 首屏事件由 Hugo 全量渲染（无 JS 完整可读），这里只做显示/隐藏与月份空组折叠。
 */
(function () {
  'use strict';

  var filter = document.querySelector('[data-ev-filter]');
  var timeline = document.querySelector('[data-ev-timeline]');
  if (!filter || !timeline) return;

  var cat = 'all';
  var impact = 'all';
  var events = Array.prototype.slice.call(timeline.querySelectorAll('.ev-event'));
  var months = Array.prototype.slice.call(timeline.querySelectorAll('[data-ev-month]'));
  var empty = timeline.querySelector('[data-ev-empty]');

  function apply() {
    var visible = 0;
    events.forEach(function (el) {
      var okCat = cat === 'all' || el.getAttribute('data-ev-cat') === cat;
      var okImpact = impact === 'all' || el.getAttribute('data-ev-impact') === impact;
      var show = okCat && okImpact;
      el.hidden = !show;
      if (show) visible++;
    });
    // 整月都筛掉时，把月份标题一起隐藏，避免留下空标题
    months.forEach(function (m) {
      var any = Array.prototype.slice.call(m.querySelectorAll('.ev-event'))
        .some(function (el) { return !el.hidden; });
      m.hidden = !any;
    });
    if (empty) empty.hidden = visible !== 0;
  }

  function bindChips(attr, setter) {
    var chips = Array.prototype.slice.call(filter.querySelectorAll('[data-ev-' + attr + ']'));
    chips.forEach(function (chip) {
      chip.addEventListener('click', function () {
        chips.forEach(function (c) { c.classList.remove('ev-chip-on'); });
        chip.classList.add('ev-chip-on');
        setter(chip.getAttribute('data-ev-' + attr));
        apply();
      });
    });
  }

  bindChips('cat', function (v) { cat = v; });
  bindChips('impact', function (v) { impact = v; });
})();
