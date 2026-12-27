// Поддомены модулей собираются от текущего хоста: portal.example.com -> tasks.example.com
// Статус карточки переключается здесь: live = доступен, soon = подключается.
const MODULES = [
  { sub: 'tasks',     icon: '✓', name: 'TaskManager',   desc: 'Задачи, проекты и воркеры: полный цикл от инбокса до выполнения.', stack: 'Next.js + Prisma + PostgreSQL', status: 'live', path: '/api/auth/guest' },
  { sub: 'support',   icon: '?', name: 'AI-поддержка',  desc: 'Текстовый агент поддержки: ответы из базы знаний, поток SSE.',   stack: 'FastAPI + PostgreSQL (RLS)',    status: 'live' },
  { sub: 'inbox',     icon: '✉', name: 'Messenger',     desc: 'Сообщения из мессенджеров с LLM-подсказками для оператора.',      stack: 'FastAPI + SQLite + воркер',     status: 'live' },
  { sub: 'warehouse', icon: '▦', name: 'Склад',         desc: 'Учёт товаров и остатков склада, роли и JWT-авторизация.',         stack: '.NET 9 + React + PostgreSQL',   status: 'live' },
];

const base = location.hostname.replace(/^[^.]+\./, '');
const grid = document.getElementById('cards');

for (const m of MODULES) {
  const live = m.status === 'live';
  const a = document.createElement('a');
  a.className = 'card' + (live ? '' : ' is-disabled');
  a.href = `https://${m.sub}.${base}${m.path || '/'}`;
  if (!live) a.setAttribute('aria-disabled', 'true');
  a.setAttribute('data-portal-nav', m.name);
  const badge = live
    ? '<span class="badge is-live">доступен</span>'
    : '<span class="badge is-soon">подключается</span>';
  a.innerHTML = `${badge}
    <span class="icon" aria-hidden="true">${m.icon}</span>
    <strong>${m.name}</strong>
    <span class="desc">${m.desc}</span>
    <span class="host">${m.sub}.${base}</span>
    <small class="meta">${m.stack}</small>`;
  grid.appendChild(a);
}
