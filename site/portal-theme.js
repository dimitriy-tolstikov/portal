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
})();
}
