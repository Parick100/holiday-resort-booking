/* 湖畔度假村 · 交互脚本（无框架、无依赖） */
(function () {
  'use strict';

  /* ---------------- 房型详情：缩略图切换 ---------------- */
  var main = document.querySelector('.gallery-main img');
  var thumbs = document.querySelectorAll('.gallery-thumbs img');
  thumbs.forEach(function (t) {
    t.addEventListener('click', function () {
      if (!main) return;
      var full = t.getAttribute('data-full') || t.src;
      main.src = full;
      thumbs.forEach(function (x) { x.classList.remove('active'); });
      t.classList.add('active');
    });
  });
  if (thumbs.length && main) { thumbs[0].classList.add('active'); }

  /* ---------------- 搜索结果：排序 / 筛选 ---------------- */
  var grid = document.querySelector('[data-sortable]');
  var sortSel = document.getElementById('sort-select');
  if (grid && sortSel) {
    var cards = Array.prototype.slice.call(grid.querySelectorAll('.listing-card'));
    sortSel.addEventListener('change', function () {
      var mode = sortSel.value;
      var sorted = cards.slice();
      if (mode === 'price-asc' || mode === 'price-desc') {
        sorted.sort(function (a, b) {
          var pa = parseInt(a.getAttribute('data-price') || '0', 10);
          var pb = parseInt(b.getAttribute('data-price') || '0', 10);
          return mode === 'price-asc' ? pa - pb : pb - pa;
        });
      } else if (mode === 'capacity') {
        sorted.sort(function (a, b) {
          return parseInt(b.getAttribute('data-cap') || '0', 10) -
                 parseInt(a.getAttribute('data-cap') || '0', 10);
        });
      }
      sorted.forEach(function (c) { grid.appendChild(c); });
    });
  }

  /* ---------------- 日期校验：离店必须晚于入住 ---------------- */
  var from = document.querySelector('input[name="from"]');
  var to = document.querySelector('input[name="to"]');
  if (from && to) {
    from.addEventListener('change', function () {
      if (to.value && to.value <= from.value) {
        var d = new Date(from.value);
        d.setDate(d.getDate() + 1);
        to.value = d.toISOString().slice(0, 10);
      }
      to.min = from.value;
    });
  }

  /* ---------------- 移动端底部预订栏 ---------------- */
  var bar = document.querySelector('.sticky-bar');
  var anchor = document.querySelector('.book-box');
  if (bar && anchor && 'IntersectionObserver' in window) {
    var io = new IntersectionObserver(function (entries) {
      entries.forEach(function (e) {
        var on = !e.isIntersecting;
        bar.classList.toggle('show', on);
        document.body.classList.toggle('has-sticky', on);
      });
    }, { rootMargin: '-120px 0px 0px 0px' });
    io.observe(anchor);
  }

  /* ---------------- 表单提交后禁用按钮，避免重复提交 ---------------- */
  document.querySelectorAll('form[method="post"]').forEach(function (f) {
    f.addEventListener('submit', function () {
      var b = f.querySelector('button');
      if (b) { b.disabled = true; b.textContent = '处理中…'; }
    });
  });

  /* ---------------- 危险操作二次确认 ---------------- */
  document.querySelectorAll('form[data-confirm]').forEach(function (f) {
    f.addEventListener('submit', function (e) {
      if (!window.confirm(f.getAttribute('data-confirm'))) { e.preventDefault(); }
    }, true);
  });})();

