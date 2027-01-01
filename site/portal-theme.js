/* Portal theme: ранний синхронный загрузчик общей темы портала.
   Подключается во все модули одной строкой в <head> (НЕ defer, без DOM-зависимостей):
   <script src="https://portal.tolstik.dev/portal-theme.js"></script>
   По hostname определяет base-домен (parts.slice(1)); на standalone/localhost
   (<2 частей) ничего не делает — остаётся родная тема модуля.
   Override: ?ui=native или localStorage['portal-ui']='native' — не включать;
   ?ui=portal — включать даже на localhost (для тестов, base по умолчанию tolstik.dev). */
if (!window.__portalThemeLoaded) {
window.__portalThemeLoaded = true;
(function () {
  'use strict';

  var ui = null;
  try { ui = new URLSearchParams(location.search).get('ui'); } catch (e) {}

  if (ui === 'native') return;

  var stored = null;
  try { stored = localStorage.getItem('portal-ui'); } catch (e) {}
  if (ui !== 'portal' && stored === 'native') return;

  var host = location.hostname || '';
  var parts = host.split('.');
  var forced = ui === 'portal';
  if (!forced && parts.length < 2) return; // localhost/standalone — родная тема

  var base = parts.length >= 2 ? parts.slice(1).join('.') : 'tolstik.dev';
  var moduleName = parts[0] || '';

  var root = document.documentElement;
  root.dataset.portalTheme = '1';
  if (moduleName) root.dataset.portalModule = moduleName;

  if (!document.getElementById('portal-theme-css')) {
    var link = document.createElement('link');
    link.id = 'portal-theme-css';
    link.rel = 'stylesheet';
    link.href = 'https://portal.' + base + '/portal-theme.css';
    (document.head || root).appendChild(link);
  }

  /* Фавиконка: канонический набор — https://portal.<base>/icons/<модуль>.svg на portal.*
     (единый коричневый квадрат + свой глиф проекта). Ставится рано, синхронно из <head>:
     без мигания дефолтной иконкой фреймворка (vite.svg у warehouse, отсутствие у billing).
     Свои rel=icon страницы заменяем только на поддоменах портала; на localhost/standalone
     скрипт не срабатывает (guard выше) — там остаётся родная иконка модуля.
     Незнакомый поддомен (auth и т.п.) не трогаем — файла для него в наборе нет. */
  var ICON_MODULES = ['portal', 'tasks', 'support', 'inbox', 'warehouse', 'crm', 'billing', 'areyoubot'];
  if (moduleName && ICON_MODULES.indexOf(moduleName) !== -1 && /[a-z]/i.test(parts[parts.length - 1])) {
    var head = document.head || root;
    var oldIcons = head.querySelectorAll('link[rel="icon"], link[rel="shortcut icon"]');
    for (var i = 0; i < oldIcons.length; i++) oldIcons[i].remove();
    var icon = document.createElement('link');
    icon.id = 'portal-icon';
    icon.rel = 'icon';
    icon.type = 'image/svg+xml';
    icon.href = 'https://portal.' + base + '/icons/' + moduleName + '.svg';
    head.appendChild(icon);
  }
})();
}
