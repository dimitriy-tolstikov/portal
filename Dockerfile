# Лендинг портала: статика, запечённая в образ (деплой — pull тега, без volume-монтирования).
FROM nginx:1.27-alpine
COPY deploy/nginx.conf /etc/nginx/conf.d/default.conf
COPY site/ /usr/share/nginx/html/
