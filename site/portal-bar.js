/* Portal bar: кнопка на портал, меню модулей, текущий пользователь, экран загрузки переходов.
   Канонический файл лежит на portal.* и подключается во все модули одной строкой:
   <script src="https://portal.tolstik.dev/portal-bar.js?v=2" data-portal-bar defer></script>
   Режимы пользователя: data-user-mode="guest" (по умолчанию, тянет /me из auth) или "owner" (статичная подпись).
   Скрипт самодостаточен: свои стили и DOM, без внешних зависимостей. Если портал недоступен — просто не загружается.
   Инициализация — после window load: SPA (Next/React) при гидратации сносит чужие узлы,
   вставленные в body до своей инициализации (ошибка гидратации #418 на tasks). */
if (!window.__portalBarLoaded) {
window.__portalBarLoaded = true;
(function () {
  'use strict';
  var BAR_H = 44;
  var host = location.hostname;
  var parts = host.split('.');
  if (parts.length < 2) return; // localhost/без поддомена — бар не нужен
  var base = parts.slice(1).join('.');
  var current = parts[0];
  var script = document.querySelector('script[data-portal-bar]');
  var userMode = (script && script.getAttribute('data-user-mode')) || 'guest';

  var MODULES = [
    { sub: 'portal',    name: 'Портал',       path: '/' },
    { sub: 'tasks',     name: 'TaskManager',  path: '/api/auth/guest' },
    { sub: 'support',   name: 'AI-поддержка', path: '/' },
    { sub: 'inbox',     name: 'Messenger',    path: '/' },
    { sub: 'warehouse', name: 'Склад',        path: '/' }
  ];
  function urlOf(m) { return 'https://' + m.sub + '.' + base + m.path; }
  var nameOf = {};
  MODULES.forEach(function (m) { nameOf[m.sub] = m.name; });

  function init() {
  if (document.getElementById('portal-bar')) return;
  /* --- стили --- */
  var css = [
    ':root{--portal-bar-h:' + BAR_H + 'px}',
    'html.portal-bar-on{padding-top:var(--portal-bar-h)}',
    '#portal-bar{position:fixed;inset:0 0 auto 0;height:var(--portal-bar-h);z-index:2147483000;',
    'display:flex;align-items:center;gap:10px;padding:0 12px;',
    'background:rgba(13,17,23,.96);border-bottom:1px solid #30363d;color:#e6edf3;',
    'font:14px/1.4 system-ui,-apple-system,"Segoe UI",sans-serif;backdrop-filter:blur(6px)}',
    '#portal-bar a{color:#e6edf3;text-decoration:none}',
    '#portal-bar .pb-back{font-weight:600;color:#58a6ff;white-space:nowrap}',
    '#portal-bar .pb-back:hover{text-decoration:underline}',
    '#portal-bar .pb-menuwrap{position:relative}',
    '#portal-bar .pb-menubtn{background:#161b22;color:#e6edf3;border:1px solid #30363d;border-radius:8px;',
    'padding:5px 12px;font:inherit;cursor:pointer;white-space:nowrap}',
    '#portal-bar .pb-menubtn:hover{border-color:#58a6ff}',
    '#portal-bar .pb-menu{position:absolute;top:calc(100% + 8px);left:0;min-width:210px;display:none;',
    'background:#161b22;border:1px solid #30363d;border-radius:10px;padding:6px;box-shadow:0 12px 32px rgba(0,0,0,.5)}',
    '#portal-bar .pb-menu.open{display:block}',
    '#portal-bar .pb-menu a{display:flex;justify-content:space-between;gap:12px;padding:8px 10px;border-radius:7px}',
    '#portal-bar .pb-menu a:hover{background:#21262d}',
    '#portal-bar .pb-menu a.pb-current{color:#58a6ff;pointer-events:none}',
    '#portal-bar .pb-menu .pb-host{color:#8b949e;font-size:12px}',
    '#portal-bar .pb-spacer{flex:1}',
    '#portal-bar .pb-user{display:flex;align-items:center;gap:8px;white-space:nowrap;color:#c9d1d9}',
    '#portal-bar .pb-user .pb-dot{width:9px;height:9px;border-radius:50%;background:#3fb950;flex:none}',
    '#portal-bar .pb-user.is-guest .pb-dot{background:#d29922}',
    '#portal-bar .pb-user a{color:#58a6ff}',
    '#portal-bar .pb-user a:hover{text-decoration:underline}',
    '#portal-loading{position:fixed;inset:0;z-index:2147483001;display:none;place-items:center;',
    'background:rgba(13,17,23,.88);color:#e6edf3;font:16px/1.4 system-ui,sans-serif;text-align:center}',
    '#portal-loading.on{display:grid}',
    '#portal-loading .pl-spin{width:44px;height:44px;margin:0 auto 14px;border-radius:50%;will-change:transform;',
    'border:4px solid #30363d;border-top-color:#58a6ff;animation:pl-rot .8s linear infinite}',
    '@keyframes pl-rot{to{transform:rotate(360deg)}}'
  ].join('');
  var style = document.createElement('style');
  style.id = 'portal-bar-style';
  style.textContent = css;
  document.head.appendChild(style);
  document.documentElement.classList.add('portal-bar-on');

  /* --- экран загрузки --- */
  var loader = document.createElement('div');
  loader.id = 'portal-loading';
  loader.setAttribute('role', 'status');
  loader.innerHTML = '<div><div class="pl-spin" aria-hidden="true"></div><div id="portal-loading-text">Загружаем…</div></div>';
  document.body.appendChild(loader);
  var loaderText = loader.querySelector('#portal-loading-text');
  function showLoading(label) {
    loaderText.textContent = label ? 'Открываем «' + label + '»…' : 'Загружаем…';
    loader.classList.add('on');
  }
  function hideLoading() { loader.classList.remove('on'); }
  // Возврат по Back из bfcache: гасим оверлей, чтобы не остался висеть.
  window.addEventListener('pageshow', function (e) { if (e.persisted) hideLoading(); });

  var NAV_KEY = 'portal-nav-at';
  function markNav() { try { sessionStorage.setItem(NAV_KEY, String(Date.now())); } catch (e) {} }
  // Мы пришли по переходу из другого модуля: показываем оверлей до полной загрузки этой страницы.
  var cameViaPortal = false;
  try {
    var at = parseInt(sessionStorage.getItem(NAV_KEY) || '0', 10);
    if (at && Date.now() - at < 30000) { cameViaPortal = true; sessionStorage.removeItem(NAV_KEY); }
  } catch (e) {}
  if (cameViaPortal) {
    showLoading(nameOf[current]);
    window.addEventListener('load', function () { setTimeout(hideLoading, 250); });
    setTimeout(hideLoading, 8000); // failsafe
  }

  /* --- шапка --- */
  var bar = document.createElement('header');
  bar.id = 'portal-bar';
  var back = current === 'portal' ? '' :
    '<a class="pb-back" data-portal-nav="Портал" href="https://portal.' + base + '/">← Портал</a>';
  var menuLinks = MODULES.map(function (m) {
    var cur = m.sub === current;
    return '<a href="' + urlOf(m) + '"' + (cur ? ' class="pb-current" aria-current="page"' : ' data-portal-nav="' + m.name + '"') +
      '><span>' + m.name + '</span><span class="pb-host">' + m.sub + '.' + base + '</span></a>';
  }).join('');
  bar.innerHTML = back +
    '<span class="pb-menuwrap"><button type="button" class="pb-menubtn" aria-haspopup="true" aria-expanded="false">Модули ▾</button>' +
    '<nav class="pb-menu" aria-label="Модули портала">' + menuLinks + '</nav></span>' +
    '<span class="pb-spacer"></span>' +
    '<span class="pb-user" id="portal-bar-user"><span class="pb-dot"></span><span>…</span></span>';
  document.body.insertBefore(bar, document.body.firstChild);

  var menuBtn = bar.querySelector('.pb-menubtn');
  var menu = bar.querySelector('.pb-menu');
  menuBtn.addEventListener('click', function () {
    var open = menu.classList.toggle('open');
    menuBtn.setAttribute('aria-expanded', String(open));
  });
  document.addEventListener('click', function (e) {
    if (!bar.contains(e.target)) { menu.classList.remove('open'); menuBtn.setAttribute('aria-expanded', 'false'); }
  });
  document.addEventListener('keydown', function (e) {
    if (e.key === 'Escape') { menu.classList.remove('open'); menuBtn.setAttribute('aria-expanded', 'false'); }
  });

  /* --- перехват навигации к другим поддоменам: сразу оверлей --- */
  document.addEventListener('click', function (e) {
    if (e.defaultPrevented || e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
    var a = e.target.closest ? e.target.closest('a[href]') : null;
    if (!a) return;
    var href = a.getAttribute('href') || '';
    if (href.charAt(0) === '#') return;
    var url;
    try { url = new URL(a.href, location.href); } catch (err) { return; }
    if (url.hostname === location.hostname) return;
    if (!url.hostname.endsWith('.' + base)) return;
    var label = a.getAttribute('data-portal-nav') || nameOf[url.hostname.split('.')[0]] || url.hostname;
    markNav();
    showLoading(label);
  });

  /* --- пользователь --- */
  var userEl = bar.querySelector('.pb-user');
  if (userMode === 'owner') {
    userEl.innerHTML = '<span class="pb-dot"></span><span>Владелец</span>';
    userEl.title = 'Сервис только для владельца, гостевая песочница здесь не выделяется';
  } else {
    fetch('https://auth.' + base + '/me', { credentials: 'include' })
      .then(function (r) { if (!r.ok) throw new Error(r.status); return r.json(); })
      .then(function (me) {
        userEl.innerHTML = '<span class="pb-dot"></span><span>' + escapeHtml(me.name || 'Гость') + '</span>';
        userEl.title = me.email || me.name || '';
      })
      .catch(function () {
        userEl.classList.add('is-guest');
        userEl.innerHTML = '<span class="pb-dot"></span><span>Гость · <a href="https://auth.' + base +
          '/login?rd=' + encodeURIComponent(location.href) + '">войти</a></span>';
      });
  }
  function escapeHtml(s) {
    return String(s).replace(/[&<>"']/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
    });
  }

  /* Watchdog: если фреймворк всё же снёс наши узлы (поздняя гидратация/перерендер) —
     возвращаем бар и лоадер на место в течение первой минуты. */
  var watchdog = setInterval(function () {
    if (!document.body) return;
    if (!document.getElementById('portal-bar')) {
      document.body.insertBefore(bar, document.body.firstChild);
    }
    if (!document.getElementById('portal-loading')) {
      document.body.appendChild(loader);
    }
    if (!document.documentElement.classList.contains('portal-bar-on')) {
      document.documentElement.classList.add('portal-bar-on');
    }
  }, 1500);
  setTimeout(function () { clearInterval(watchdog); }, 60000);
  } /* init */

  if (document.readyState === 'complete') {
    init();
  } else {
    window.addEventListener('load', function () { requestAnimationFrame(init); }, { once: true });
    // Страховка: если load подозрительно долго не наступает, инициализируемся через 5 c.
    setTimeout(function () { if (!document.getElementById('portal-bar')) init(); }, 5000);
  }
})();
}
