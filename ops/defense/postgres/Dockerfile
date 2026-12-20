FROM postgres:16-alpine
RUN apk add --no-cache python3 py3-psutil py3-yaml py3-psycopg2 py3-pip \
    && python3 -m venv --system-site-packages /opt/patroni \
    && /opt/patroni/bin/pip install --no-cache-dir 'patroni[etcd3]==4.1.3'
ENV PATH="/opt/patroni/bin:$PATH"
COPY ops/defense/postgres/entrypoint.sh /patroni-entrypoint.sh
ENTRYPOINT ["/bin/sh", "/patroni-entrypoint.sh"]
