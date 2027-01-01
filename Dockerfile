# Лендинг портала: статика, запечённая в образ (деплой — pull тега, без volume-монтирования).
# nginx-unprivileged: процесс не от root, слушаем 8080 (см. deploy/nginx.conf и compose label/healthcheck).
FROM nginxinc/nginx-unprivileged:1.31-alpine@sha256:b5047b9b76845eac124358373c6852377c52e4b05834a47647e955dd91cb8f1e
# Шаблон nginx: официальный образ на старте делает envsubst по /etc/nginx/templates
# (подставляются только переменные из env контейнера, напр. STATS_TOKEN; $uri и т.п. не трогает).
COPY deploy/nginx.conf.template /etc/nginx/templates/default.conf.template
COPY site/ /usr/share/nginx/html/
EXPOSE 8080
