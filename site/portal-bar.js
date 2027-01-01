/* Portal bar: кнопка на портал, меню модулей, текущий пользователь, экран загрузки переходов.
   Канонический файл лежит на portal.* и подключается во все модули одной строкой:
   <script src="https://portal.tolstik.dev/portal-bar.js" data-portal-bar defer></script>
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

  /* preconnect к auth: запрос /me при инициализации не ждёт отдельное TLS-соединение */
  try {
    var pc = document.createElement('link');
    pc.rel = 'preconnect';
    pc.href = 'https://auth.' + base;
    pc.crossOrigin = 'use-credentials';
    document.head.appendChild(pc);
  } catch (e) {}

  /* Фавиконка (фолбэк для модулей без portal-theme.js — напр. areyoubot):
     ранний синхронный путь ставит portal-theme.js; здесь — только если иконки ещё нет
     совсем, чтобы не мигать и не затирать родную. Набор — те же /icons/<sub>.svg с portal.*,
     список MODULES ниже и есть белый список (auth сюда не входит — своей иконки в наборе нет). */
  if (!document.querySelector('link[rel="icon"], link[rel="shortcut icon"]')) {
    try {
      var known = ['portal', 'tasks', 'support', 'inbox', 'warehouse', 'crm', 'billing', 'areyoubot'];
      if (known.indexOf(current) !== -1 && /[a-z]/i.test(parts[parts.length - 1])) {
        var fav = document.createElement('link');
        fav.id = 'portal-icon';
        fav.rel = 'icon';
        fav.type = 'image/svg+xml';
        fav.href = 'https://portal.' + base + '/icons/' + current + '.svg';
        (document.head || document.documentElement).appendChild(fav);
      }
    } catch (e) {}
  }

  var MODULES = [
    { sub: 'portal',    name: 'Портал',       path: '/' },
    { sub: 'tasks',     name: 'Задачи',       path: '/api/auth/guest' },
    { sub: 'support',   name: 'Поддержка',    path: '/' },
    { sub: 'inbox',     name: 'Сообщения',    path: '/' },
    { sub: 'warehouse', name: 'Склад',        path: '/' },
    { sub: 'crm',       name: 'Клиенты',      path: '/' },
    { sub: 'billing',   name: 'Оплата',       path: '/' },
    { sub: 'areyoubot', name: 'Ты бот?',      path: '/' }
  ];
  function urlOf(m) { return 'https://' + m.sub + '.' + base + m.path; }
  var nameOf = {};
  MODULES.forEach(function (m) { nameOf[m.sub] = m.name; });
  /* Подписи для переходов на инфраструктурные поддомены (не модули меню):
     иначе в оверлее будет голый hostname вида «auth.tolstik.dev» (клик «войти» у гостя). */
  nameOf['auth'] = 'Вход';

  /* --- экран загрузки: создаём РАНО (сразу при исполнении скрипта, defer — DOM уже есть),
     до window load и до init(): иначе перехода не видно, а после load он ещё и виснет. --- */
  var NAV_KEY = 'portal-nav-at';
  var cameViaPortal = false;
  try {
    var navAt = parseInt(sessionStorage.getItem(NAV_KEY) || '0', 10);
    if (navAt && Date.now() - navAt < 30000) { cameViaPortal = true; sessionStorage.removeItem(NAV_KEY); }
  } catch (e) {}
  var loader = null, loaderText = null, failsafeTimer = null;
  // animation у спиннера — с !important: хост-страницы с глобальным
  // @media (prefers-reduced-motion:reduce){*{animation:none!important}} (лендинг портала)
  // иначе глушат вращение, хотя на других модулях оно работает.
  var LOADER_CSS = '#portal-loading{position:fixed;inset:0;z-index:2147483001;display:none;place-items:center;' +
    'background:rgba(95,36,16,.94);color:#fdeeda;font:16px/1.4 system-ui,sans-serif;text-align:center}' +
    '#portal-loading.on{display:grid}' +
    '#portal-loading .pl-spin{width:44px;height:44px;margin:0 auto 14px;border-radius:50%;will-change:transform;' +
    'border:4px solid rgba(253,238,218,.35);border-top-color:#ffc79b;animation:pl-rot .8s linear infinite!important}' +
    '@keyframes pl-rot{to{transform:rotate(360deg)}}';
  function ensureLoader() {
    if (loader) return loader;
    var st = document.getElementById('portal-loading-style');
    if (!st) {
      st = document.createElement('style');
      st.id = 'portal-loading-style';
      st.textContent = LOADER_CSS;
      (document.head || document.documentElement).appendChild(st);
    }
    loader = document.getElementById('portal-loading');
    if (!loader) {
      loader = document.createElement('div');
      loader.id = 'portal-loading';
      loader.setAttribute('role', 'status');
      loader.innerHTML = '<div><div class="pl-spin" aria-hidden="true"></div><div id="portal-loading-text">Загружаем…</div></div>';
      document.body.appendChild(loader);
    }
    loaderText = loader.querySelector('#portal-loading-text');
    return loader;
  }
  function showLoading(label) {
    if (!document.body) return;
    ensureLoader();
    /* Голый hostname («auth.tolstik.dev») вместо имени — кривой текст: показываем общий.
       Знак конца («Ты бот?») уже внутри кавычек — многоточие после него не нужно. */
    var name = String(label || '').trim();
    if (/^[a-z0-9-]+(\.[a-z0-9-]+)+$/i.test(name)) name = '';
    if (loaderText) loaderText.textContent = name
      ? 'Открываем «' + name + '»' + (/[?!…]$/.test(name) ? '' : '…')
      : 'Загружаем…';
    loader.classList.add('on');
    if (failsafeTimer) clearTimeout(failsafeTimer);
    failsafeTimer = setTimeout(hideLoading, 8000); // failsafe от зависшего оверлея
  }
  function hideLoading() {
    if (failsafeTimer) { clearTimeout(failsafeTimer); failsafeTimer = null; }
    if (loader) loader.classList.remove('on');
  }
  /* Гасим оверлей, когда страница реально готова: load уже был (init после load) —
     тогда просто ждём пары кадров (первый пейнт), иначе — события load. Раньше тут
     вешался второй load-слушатель уже после load, он не срабатывал, и оверлей жил 8 c. */
  function scheduleArrivalHide() {
    function done() {
      requestAnimationFrame(function () {
        requestAnimationFrame(function () { setTimeout(hideLoading, 150); });
      });
    }
    if (document.readyState === 'complete') done();
    else window.addEventListener('load', done, { once: true });
  }
  window.addEventListener('pageshow', function (e) { if (e.persisted) hideLoading(); });
  if (cameViaPortal) {
    if (document.body) { showLoading(nameOf[current]); scheduleArrivalHide(); }
    else document.addEventListener('DOMContentLoaded', function () { showLoading(nameOf[current]); scheduleArrivalHide(); }, { once: true });
  }

  function init() {
  if (document.getElementById('portal-bar')) return;
  /* --- стили --- */
  var css = [
    ':root{--portal-bar-h:' + BAR_H + 'px}',
    'html.portal-bar-on{padding-top:var(--portal-bar-h)}',
    '#portal-bar{position:fixed;inset:0 0 auto 0;height:var(--portal-bar-h);z-index:2147483000;',
    'display:flex;align-items:center;gap:10px;padding:0 max(12px,calc((100% - 1140px)/2 + 24px));',
    'background:linear-gradient(90deg,#5f2410,#9a3b12);border-bottom:1px solid #7c2e0d;color:#fdeeda;',
    'font:14px/1.4 system-ui,-apple-system,"Segoe UI",sans-serif}',
    '@media(max-width:640px){#portal-bar{padding:0 24px}}',
    '#portal-bar a{color:#fdeeda;text-decoration:none}',
    '#portal-bar .pb-back{font-weight:650;color:#ffc79b;white-space:nowrap}',
    '#portal-bar .pb-back:hover{text-decoration:underline}',
    '#portal-bar .pb-menuwrap{position:relative}',
    '#portal-bar .pb-menubtn{background:rgba(255,250,244,.12);color:#fdeeda;border:1px solid rgba(253,238,218,.45);border-radius:8px;',
    'padding:5px 12px;font:inherit;cursor:pointer;white-space:nowrap}',
    '#portal-bar .pb-menubtn:hover{border-color:#ffc79b;background:rgba(255,250,244,.2)}',
    '#portal-bar .pb-menu{position:absolute;top:calc(100% + 8px);left:0;min-width:210px;display:none;',
    'background:#fffaf4;border:1px solid #ead9c3;border-radius:10px;padding:6px;box-shadow:0 12px 32px rgba(92,36,16,.35);color:#2b1d13}',
    '#portal-bar .pb-menu.open{display:block}',
    '#portal-bar .pb-menu a{display:flex;justify-content:space-between;gap:12px;padding:8px 10px;border-radius:7px;color:#2b1d13}',
    '#portal-bar .pb-menu a:hover{background:#fae8d8}',
    '#portal-bar .pb-menu a.pb-current{color:#9a3b12;font-weight:650;pointer-events:none}',
    '#portal-bar .pb-menu .pb-host{color:#6d5b4a;font-size:12px}',
    '#portal-bar .pb-spacer{flex:1}',
    '#portal-bar .pb-user{display:flex;align-items:center;gap:8px;white-space:nowrap;color:#fdeeda}',
    '#portal-bar .pb-user .pb-dot{width:9px;height:9px;border-radius:50%;background:#8bd450;flex:none}',
    '#portal-bar .pb-user.is-guest .pb-dot{background:#ffd166}',
    '#portal-bar .pb-user a{color:#ffc79b}',
    '#portal-bar .pb-user a:hover{text-decoration:underline}',
    '#portal-loading{position:fixed;inset:0;z-index:2147483001;display:none;place-items:center;',
    'background:rgba(95,36,16,.94);color:#fdeeda;font:16px/1.4 system-ui,sans-serif;text-align:center}',
    '#portal-loading.on{display:grid}',
    '#portal-loading .pl-spin{width:44px;height:44px;margin:0 auto 14px;border-radius:50%;will-change:transform;',
    'border:4px solid rgba(253,238,218,.35);border-top-color:#ffc79b;animation:pl-rot .8s linear infinite!important}',
    '@keyframes pl-rot{to{transform:rotate(360deg)}}'
  ].join('');
  var style = document.createElement('style');
  style.id = 'portal-bar-style';
  style.textContent = css;
  document.head.appendChild(style);
  document.documentElement.classList.add('portal-bar-on');

  /* --- экран загрузки: узел мог создать ранний бутстрап выше — переиспользуем его --- */
  ensureLoader();
  function markNav() { try { sessionStorage.setItem(NAV_KEY, String(Date.now())); } catch (e) {} }
  // Мы пришли по переходу из другого модуля: оверлей уже показан ранним бутстрапом,
  // здесь только перепоказываем (на случай, если фреймворк снёс узел) и планируем гашение.
  if (cameViaPortal) {
    showLoading(nameOf[current]);
    scheduleArrivalHide();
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

  /* --- перехват навигации к другим поддоменам: оверлей + короткая задержка ---
     Без задержки браузер уходит на следующий origin в тот же тик и не успевает
     перерисовать кадр: спиннер на уходящей странице не виден вовсе. */
  var navPending = false;
  document.addEventListener('click', function (e) {
    if (e.defaultPrevented || e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
    var a = e.target.closest ? e.target.closest('a[href]') : null;
    if (!a) return;
    if (a.target && a.target !== '_self') return; // новая вкладка — оверлей в этой не нужен
    if (a.hasAttribute('download')) return;
    var href = a.getAttribute('href') || '';
    if (href.charAt(0) === '#') return;
    var url;
    try { url = new URL(a.href, location.href); } catch (err) { return; }
    if (url.hostname === location.hostname) return;
    if (!url.hostname.endsWith('.' + base)) return;
    if (navPending) return;
    navPending = true;
    var label = a.getAttribute('data-portal-nav') || nameOf[url.hostname.split('.')[0]];
    markNav();
    showLoading(label);
    e.preventDefault();
    var target = url.href;
    setTimeout(function () { location.href = target; }, 150);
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
        var days = (typeof me.days_left === 'number') ? ' · песочница: ' + me.days_left + ' дн.' : '';
        userEl.innerHTML = '<span class="pb-dot"></span><span>' + escapeHtml(me.name || 'Гость') + escapeHtml(days) + '</span>';
        userEl.title = (me.email || me.name || '') + (me.session_expires_at ? ' · до ' + me.session_expires_at.slice(0, 10) : '');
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
