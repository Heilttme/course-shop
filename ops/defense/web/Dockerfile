FROM python:3.12-slim AS assets
COPY frontend /src
COPY ops/defense/web/bundle.py /bundle.py
RUN python /bundle.py /src /dist

FROM nginx:1.28-alpine
COPY --from=assets /dist /usr/share/nginx/html
COPY ops/defense/web/default.conf /etc/nginx/conf.d/default.conf
