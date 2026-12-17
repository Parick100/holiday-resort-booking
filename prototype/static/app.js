/* 湖畔度假村 · 交互脚本（无框架、无依赖） */
(function () {
  'use strict';

  /* ---------------- 房型详情：缩略图切换 ---------------- */
  var main = document.querySelector('.gallery-main img');
  var thumbs = document.querySelectorAll('.gallery-thumbs img');
  thumbs.forEach(function (t, i) {
    // 键盘可达性放在动效模块之外，reduced-motion 下同样可用
    t.setAttribute('tabindex', '0');
    t.setAttribute('role', 'button');
    t.setAttribute('aria-label', '查看第 ' + (i + 1) + ' 张图片');
    function swap() {
      if (!main) return;
      var full = t.getAttribute('data-full') || t.src;
      main.src = full;
      thumbs.forEach(function (x) { x.classList.remove('active'); });
      t.classList.add('active');
    }
    t.addEventListener('click', swap);
    t.addEventListener('keydown', function (e) {
      if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); swap(); }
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

  /* ---------------- 前台：办理入住前弹窗确认 ---------------- */
  var ciModal = document.getElementById('checkin-modal');
  var ciForms = document.querySelectorAll('form.checkin-row-form');
  if (ciModal && ciForms.length) {
    var activeCi = null;
    var ciAck = document.getElementById('ci-ack');
    var ciConfirm = document.getElementById('ci-confirm');
    var ciSet = function (id, val) {
      var el = document.getElementById(id);
      if (el) el.textContent = val || '';
    };
    var closeCi = function () {
      ciModal.hidden = true;
      document.body.classList.remove('pay-modal-open');
    };
    var openCi = function (f) {
      activeCi = f;
      var d = f.dataset;
      ciSet('ci-bid', '#' + (d.bid || ''));
      ciSet('ci-guest', d.guest);
      ciSet('ci-phone', d.phone);
      ciSet('ci-type', d.type);
      ciSet('ci-room', d.roomnos);
      ciSet('ci-dates', d.dates);
      ciSet('ci-nights', d.nights);
      ciSet('ci-amount', d.amount);
      ciSet('ci-pay', d.pay);
      if (ciAck) ciAck.checked = false;
      if (ciConfirm) { ciConfirm.disabled = true; ciConfirm.textContent = '确认办理入住'; }
      ciModal.hidden = false;
      document.body.classList.add('pay-modal-open');
      if (ciAck) ciAck.focus();
    };
    ciForms.forEach(function (f) {
      f.addEventListener('submit', function (e) {
        if (f.dataset.confirmed === '1') return;
        e.preventDefault();
        openCi(f);
      });
    });
    if (ciAck && ciConfirm) {
      ciAck.addEventListener('change', function () { ciConfirm.disabled = !ciAck.checked; });
    }
    if (ciConfirm) {
      ciConfirm.addEventListener('click', function () {
        if (!activeCi || (ciAck && !ciAck.checked)) return;
        activeCi.dataset.confirmed = '1';
        var rowBtn = activeCi.querySelector('button');
        if (rowBtn) { rowBtn.disabled = true; rowBtn.textContent = '处理中…'; }
        ciConfirm.disabled = true;
        ciConfirm.textContent = '正在办理入住…';
        activeCi.requestSubmit();
      });
    }
    ciModal.querySelectorAll('[data-ci-close]').forEach(function (el) {
      el.addEventListener('click', closeCi);
    });
    document.addEventListener('keydown', function (e) {
      if (e.key === 'Escape' && !ciModal.hidden) closeCi();
    });
  }

  /* ---------------- 支付：先弹出付款二维码，点“我已完成付款”再提交 ---------------- */
  var payForm = document.getElementById('pay-form');
  if (payForm) {
    var payModal = document.getElementById('pay-qr');
    var payConfirmed = false;
    var payQrImg = document.getElementById('pay-qr-img');
    var payMethodLabel = document.getElementById('pay-qr-method');
    var payHint = document.getElementById('pay-qr-hint');
    var payConfirmBtn = document.getElementById('pay-confirm-btn');
    var payOpenBtn = document.getElementById('pay-open-qr');

    var selectedPayMethod = function () {
      var r = payForm.querySelector('input[name="method"]:checked');
      return r ? r.value : 'ALIPAY';
    };
    var paintPayQr = function () {
      var alipay = selectedPayMethod() === 'ALIPAY';
      if (payQrImg) payQrImg.src = alipay ? '/static/img/pay-qr-alipay.png' : '/static/img/pay-qr-wechat.png';
      if (payMethodLabel) payMethodLabel.textContent = alipay ? '支付宝' : '微信支付';
      if (payHint) payHint.textContent = alipay ? '请打开支付宝「扫一扫」扫描二维码' : '请打开微信「扫一扫」扫描二维码';
    };
    var closePayQr = function () {
      if (!payModal) return;
      payModal.hidden = true;
      document.body.classList.remove('pay-modal-open');
      if (payOpenBtn) payOpenBtn.focus();
    };
    var openPayQr = function () {
      if (!payModal) return;
      paintPayQr();
      payModal.hidden = false;
      document.body.classList.add('pay-modal-open');
      if (payConfirmBtn) payConfirmBtn.focus();
    };
    payForm.addEventListener('submit', function (e) {
      if (!payConfirmed) { e.preventDefault(); openPayQr(); return; }
      if (payConfirmBtn) payConfirmBtn.textContent = '正在确认付款…';
    });
    if (payModal) {
      payModal.querySelectorAll('[data-pay-close]').forEach(function (el) {
        el.addEventListener('click', closePayQr);
      });
      document.addEventListener('keydown', function (e) {
        if (e.key === 'Escape' && !payModal.hidden) closePayQr();
      });
    }
    if (payConfirmBtn) {
      payConfirmBtn.addEventListener('click', function () { payConfirmed = true; });
    }
    payForm.querySelectorAll('input[name="method"]').forEach(function (r) {
      r.addEventListener('change', function () { if (payModal && !payModal.hidden) paintPayQr(); });
    });
  }

  /* ---------------- 表单提交后禁用按钮，避免重复提交 ---------------- */
  document.querySelectorAll('form[method="post"]').forEach(function (f) {
    if (f.hasAttribute('data-manual')) return;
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


/* ---------------- 动效模块（UI_MOTION_CHECKLIST） ---------------- */
(function () {
  'use strict';
  var reduce = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  if (reduce) return;

  /* M2 滚动进入视口：淡入 + 上移 12px，只播一次 */
  document.documentElement.classList.add('has-reveal');
  var targets = document.querySelectorAll(
    '.section-head, .listing-card, .review, .feature-card, .panel, .page-head, ' +
    '.faq-item, .member-card, .book-box, .receipt, .facts-strip > div, ' +
    '.cal-day, .gallery, .detail-grid, .table-wrap'
  );
  Array.prototype.forEach.call(targets, function (el, i) {
    el.setAttribute('data-reveal', '');
    if (el.classList.contains('listing-card') || el.classList.contains('faq-item')) {
      el.style.setProperty('--d', Math.min(i % 6, 5) * 60 + 'ms');
    }
  });
  if ('IntersectionObserver' in window) {
    var io = new IntersectionObserver(function (entries) {
      entries.forEach(function (e) {
        if (e.isIntersecting) {
          e.target.classList.add('is-in');
          io.unobserve(e.target);
        }
      });
    }, { rootMargin: '0px 0px -8% 0px', threshold: 0.06 });
    Array.prototype.forEach.call(targets, function (el) { io.observe(el); });
  } else {
    Array.prototype.forEach.call(targets, function (el) { el.classList.add('is-in'); });
  }

  /* M3 图片加载完成后淡入 */
  Array.prototype.forEach.call(document.querySelectorAll('main img'), function (img) {
    if (/\.svg$/i.test(img.getAttribute('src') || '')) return;
    img.classList.add('img-fade');
    var done = function () { img.classList.add('is-loaded'); };
    if (img.complete && img.naturalWidth) { done(); }
    else { img.addEventListener('load', done, { once: true });
           img.addEventListener('error', done, { once: true }); }
  });

  /* M4 房型画册：缩略图切换时主图交叉淡化，并支持键盘 */
  var main = document.querySelector('.gallery-main');
  var mainImg = main ? main.querySelector('img') : null;
  var thumbs = document.querySelectorAll('.gallery-thumbs img');
  Array.prototype.forEach.call(thumbs, function (t, i) {
    t.setAttribute('tabindex', '0');
    t.setAttribute('role', 'button');
    t.setAttribute('aria-label', '查看第 ' + (i + 1) + ' 张图片');
    function swap() {
      if (!mainImg) return;
      var full = t.getAttribute('data-full') || t.src;
      if (full === mainImg.src) return;
      main.classList.add('is-swapping');
      setTimeout(function () {
        mainImg.src = full;
        main.classList.remove('is-swapping');
      }, 180);
      Array.prototype.forEach.call(thumbs, function (x) { x.classList.remove('active'); });
      t.classList.add('active');
    }
    t.addEventListener('click', swap);
    t.addEventListener('keydown', function (e) {
      if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); swap(); }
    });
  });

  /* M1 首屏轮换：3 张图，8 秒一张，标签页隐藏时暂停（不依赖画廊） */
  var slides = document.querySelector('.hero-slides');
  if (slides) {
    var urls = (slides.getAttribute('data-hero-images') || '').split('|').filter(Boolean);
    if (urls.length) {
      var layers = urls.map(function (u) {
        var s = document.createElement('span');
        s.style.backgroundImage = "url('" + u + "')";
        slides.appendChild(s);
        return s;
      });
      var at = 0, timer = null;
      var tick = function () {
        layers.forEach(function (l, i) { l.classList.toggle('on', i === at); });
        at = (at + 1) % layers.length;
      };
      tick();
      var start = function () {
        if (timer) return;
        timer = setInterval(function () {
          if (!document.hidden) tick();
        }, 8000);
      };
      var stop = function () { clearInterval(timer); timer = null; };
      document.addEventListener('visibilitychange', function () {
        if (document.hidden) { stop(); } else { start(); }
      });
      start();
      /* 在图片层上插一层柔和压暗，随遮罩一起淡出 */
      var scrim = document.createElement('div');
      scrim.className = 'hero-scrim';
      slides.parentNode.insertBefore(scrim, slides.nextSibling);
    }
  }

  /* M1b Hero 滚动视差与渐隐：滚动越多，图片上移、整块淡出 */
  (function () {
    var hero = document.querySelector('.hero');
    if (!hero) return;
    var onScroll = function () {
      var y = window.pageYOffset || document.documentElement.scrollTop || 0;
      var v = Math.max(0, Math.min(y, 640));
      hero.style.setProperty('--hero-scroll', v);
    };
    var queued = false;
    window.addEventListener('scroll', function () {
      if (queued) return;
      queued = true;
      window.requestAnimationFrame(function () { queued = false; onScroll(); });
    }, { passive: true });
    onScroll();
  })();

  /* M5 顶栏：滚动后底部细线加深（不加阴影） */
  var header = document.querySelector('.site-header');
  if (header) {
    var ticking = false;
    var onScroll = function () {
      if (ticking) return;
      ticking = true;
      window.requestAnimationFrame(function () {
        header.classList.toggle('is-scrolled', window.scrollY > 8);
        ticking = false;
      });
    };
    window.addEventListener('scroll', onScroll, { passive: true });
    onScroll();
  }

  /* M7 控制台统计数字：600ms 内数到目标值 */
  Array.prototype.forEach.call(document.querySelectorAll('.stat .n'), function (el) {
    var raw = (el.textContent || '').trim();
    var m = raw.match(/^([^\d-]*)(-?\d[\d,]*)(.*)$/);
    if (!m) return;
    var target = parseInt(m[2].replace(/,/g, ''), 10);
    if (!isFinite(target) || Math.abs(target) > 9999999) return;
    var prefix = m[1] || '', suffix = m[3] || '';
    var t0 = null, dur = 600;
    var step = function (ts) {
      if (t0 === null) t0 = ts;
      var p = Math.min(1, (ts - t0) / dur);
      var eased = 1 - Math.pow(1 - p, 3);
      el.textContent = prefix + Math.round(target * eased).toLocaleString('en-US') + suffix;
      if (p < 1) requestAnimationFrame(step);
    };
    el.textContent = prefix + '0' + suffix;
    requestAnimationFrame(step);
  });
})();

/* ---------------- 第三轮：窄屏表格滚动提示 ---------------- */
(function () {
  'use strict';
  function mark() {
    Array.prototype.forEach.call(document.querySelectorAll('.table-wrap'), function (w) {
      var t = w.querySelector('table');
      if (!t) return;
      var overflow = t.scrollWidth - w.clientWidth > 8;
      if (overflow) { w.setAttribute('data-scroll', '1'); }
      else { w.removeAttribute('data-scroll'); }
    });
  }
  mark();
  window.addEventListener('resize', function () {
    window.clearTimeout(window.__twTimer);
    window.__twTimer = window.setTimeout(mark, 150);
  }, { passive: true });
})();
