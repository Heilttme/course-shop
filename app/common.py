import hashlib
import hmac
import json
import logging
import os
import secrets
from pathlib import Path

import pika
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool
import redis

logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)s %(message)s')
log = logging.getLogger('shop')
pool = ConnectionPool(os.environ['DATABASE_URL'], min_size=1, max_size=4,
                      timeout=4, kwargs={'row_factory': dict_row, 'connect_timeout': 3},
                      check=ConnectionPool.check_connection, open=False)
cache = redis.Redis.from_url(os.environ.get('REDIS_URL', 'redis://127.0.0.1:6379/0'), socket_connect_timeout=1, socket_timeout=1, decode_responses=True)
DOCUMENTS = Path(os.environ.get('DOCUMENTS_DIR', '/documents'))
QUEUE = 'shop.documents'


def password_hash(password):
    salt = secrets.token_hex(16)
    value = hashlib.pbkdf2_hmac('sha256', password.encode(), bytes.fromhex(salt), 210000).hex()
    return f'pbkdf2_sha256$210000${salt}${value}'


def password_matches(password, encoded):
    _, iterations, salt, expected = encoded.split('$')
    actual = hashlib.pbkdf2_hmac('sha256', password.encode(), bytes.fromhex(salt), int(iterations)).hex()
    return hmac.compare_digest(actual, expected)


def broker():
    urls = os.environ.get('AMQP_URLS', os.environ['AMQP_URL']).split(',')
    last = None
    for url in urls:
        try:
            p = pika.URLParameters(url)
            p.socket_timeout = 3
            p.stack_timeout = 5
            p.blocked_connection_timeout = 3
            p.heartbeat = 30
            p.connection_attempts = 1
            conn = pika.BlockingConnection(p)
            channel = conn.channel()
            channel.queue_declare(queue=QUEUE, durable=True, arguments={'x-queue-type': 'quorum'})
            return conn, channel
        except Exception as exc:
            last = exc
    raise last


def audit(conn, event, uid=None, detail=''):
    conn.execute('INSERT INTO audit(event,user_id,detail) VALUES(%s,%s,%s)', (event, uid, detail[:200]))
    log.info(json.dumps({'event': event, 'user_id': uid, 'detail': detail[:200]}, ensure_ascii=False))
