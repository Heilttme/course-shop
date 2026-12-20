import hashlib
import json
import os
import re
import secrets
import threading
import time
import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Literal

import pika
from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse, JSONResponse
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from pydantic import BaseModel, Field, field_validator
from psycopg.types.json import Jsonb

from app.common import DOCUMENTS, QUEUE, audit, broker, cache, log, password_hash, password_matches, pool
from app.metrics import CATALOG_READS, HTTP_DURATION, HTTP_REQUESTS, PUBLISHED_EVENTS

BASE = '/shop'
ORIGIN = os.environ.get('PUBLIC_ORIGIN', 'https://15073.koara.live')
stop = threading.Event()
DUMMY_HASH = password_hash(secrets.token_urlsafe(20))


def initialize():
    pool.open(wait=True, timeout=20)
    with pool.connection() as conn:
        conn.execute('SELECT pg_advisory_xact_lock(323480, 1)')
        email = os.environ['ADMIN_EMAIL']
        conn.execute('INSERT INTO users(email,name,password_hash,role) VALUES(%s,%s,%s,%s) ON CONFLICT(email) DO NOTHING',
                     (email, 'Администратор', password_hash(os.environ['ADMIN_PASSWORD']), 'admin'))
        if conn.execute('SELECT count(*) AS n FROM products').fetchone()['n'] == 0:
            products = [
                ('Блокнот «Планы»', 'Плотная бумага, мягкая обложка и 160 страниц для идей. Формат A5, разметка в точку.', 'Бумага', 89000, 'notebook', '#b4c6b5'),
                ('Лампа «Тёплый свет»', 'Лаконичная настольная лампа с тёплым рассеянным светом. Для чтения и спокойных вечеров.', 'Для стола', 349000, 'lamp', '#e3b461'),
                ('Кружка «Пауза»', 'Керамическая кружка ручной формы, 320 мл. Матовая глазурь, удобная ручка.', 'Для паузы', 129000, 'mug', '#b6bde0'),
                ('Органайзер «Порядок»', 'Деревянная подставка для ручек, заметок и мелочей. Натуральная берёза, три отделения.', 'Для стола', 169000, 'organizer', '#cfaa88'),
                ('Планер на неделю', '52 недатированных листа: задачи, встречи и место для маленьких побед. Формат A4.', 'Бумага', 69000, 'planner', '#e0a39a'),
                ('Подставка «Опора»', 'Устойчивая металлическая подставка для книги или планшета. Освобождает руки и место на столе.', 'Для стола', 219000, 'stand', '#8eacc1'),
            ]
            for p in products:
                conn.execute('INSERT INTO products(name,description,category,price_cents,art,color) VALUES(%s,%s,%s,%s,%s,%s)', p)


def dispatch():
    while not stop.wait(2):
        connection = None
        try:
            with pool.connection() as conn:
                pending = conn.execute('SELECT id,order_id FROM outbox WHERE published_at IS NULL ORDER BY id LIMIT 10 FOR UPDATE SKIP LOCKED').fetchall()
                if not pending:
                    continue
                connection, channel = broker()
                channel.confirm_delivery()
                for row in pending:
                    channel.basic_publish(exchange='', routing_key=QUEUE,
                        body=json.dumps({'order_id': str(row['order_id'])}), mandatory=True,
                        properties=pika.BasicProperties(delivery_mode=2, content_type='application/json', message_id=str(row['order_id'])))
                    conn.execute('UPDATE outbox SET published_at=now(),attempts=attempts+1 WHERE id=%s', (row['id'],))
                    PUBLISHED_EVENTS.inc()
        except Exception as exc:
            log.warning('outbox_retry %s', type(exc).__name__)
        finally:
            if connection and connection.is_open:
                connection.close()


@asynccontextmanager
async def lifespan(app):
    initialize()
    stop.clear()
    t = threading.Thread(target=dispatch, daemon=True)
    t.start()
    try:
        yield
    finally:
        stop.set()
        t.join(timeout=6)
        pool.close()


app = FastAPI(title='Тихий стол', docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)


@app.middleware('http')
async def guards(request: Request, call_next):
    started = time.monotonic()
    if request.method in ('POST', 'PUT', 'PATCH', 'DELETE'):
        if request.headers.get('x-shop-request') != '1' or request.headers.get('origin', ORIGIN) != ORIGIN:
            return JSONResponse({'detail': 'Недопустимый источник запроса'}, status_code=403)
        if int(request.headers.get('content-length', '0')) > 16384:
            return JSONResponse({'detail': 'Слишком большой запрос'}, status_code=413)
    try:
        response = await call_next(request)
    except Exception as exc:
        log.exception('request_failed %s', type(exc).__name__)
        response = JSONResponse({'detail': 'Сервис временно недоступен. Попробуйте ещё раз.'}, status_code=503)
    if request.url.path.startswith('/api/'):
        route = getattr(request.scope.get('route'), 'path', 'unmatched')
        method = request.method if request.method in ('GET', 'HEAD', 'POST', 'PUT', 'DELETE', 'OPTIONS') else 'other'
        HTTP_REQUESTS.labels(method, route, response.status_code).inc()
        HTTP_DURATION.labels(route).observe(time.monotonic() - started)
    response.headers['Cache-Control'] = 'no-store'
    response.headers['X-Content-Type-Options'] = 'nosniff'
    return response


def current_user(request: Request):
    token = request.cookies.get('shop_session', '')
    if not token:
        raise HTTPException(401, 'Войдите в аккаунт')
    with pool.connection() as conn:
        user = conn.execute('SELECT u.id,u.email,u.name,u.role FROM sessions s JOIN users u ON u.id=s.user_id WHERE token_hash=%s AND expires_at>now()',
                            (hashlib.sha256(token.encode()).hexdigest(),)).fetchone()
    if not user:
        raise HTTPException(401, 'Сессия закончилась. Войдите снова')
    return user


def admin(user=Depends(current_user)):
    if user['role'] != 'admin':
        raise HTTPException(403, 'Недостаточно прав')
    return user


def order_user(user=Depends(current_user)):
    if user['role'] not in ('customer', 'admin'):
        raise HTTPException(403, 'Заказы недоступны для этой роли')
    return user


@app.get('/api/monitor/access', status_code=204)
def monitor_access(user=Depends(current_user)):
    if user['role'] != 'monitor':
        raise HTTPException(403, 'Требуется роль мониторинга')
    return Response(status_code=204)


def set_session(response, conn, uid):
    token = secrets.token_urlsafe(32)
    conn.execute('DELETE FROM sessions WHERE expires_at<now()')
    conn.execute('INSERT INTO sessions VALUES(%s,%s,%s)', (hashlib.sha256(token.encode()).hexdigest(), uid, datetime.now(timezone.utc) + timedelta(days=7)))
    response.set_cookie('shop_session', token, httponly=True, secure=True, samesite='strict', path=BASE, max_age=604800)


class Credentials(BaseModel):
    email: str = Field(min_length=5, max_length=160)
    password: str = Field(min_length=10, max_length=128)


class Registration(Credentials):
    name: str = Field(min_length=2, max_length=80)

    @field_validator('name', mode='before')
    @classmethod
    def trim_name(cls, value):
        return value.strip() if isinstance(value, str) else value


def email_checked(value):
    value = value.strip().lower()
    if not re.fullmatch(r'[^\s@]+@[^\s@]+\.[^\s@]+', value):
        raise HTTPException(422, 'Введите корректный email')
    return value


def rate_auth(request, email):
    key = 'auth:' + hashlib.sha256((request.headers.get('x-real-ip', '') + email).encode()).hexdigest()
    try:
        n = cache.incr(key)
        if n == 1:
            cache.expire(key, 300)
        if n > 12:
            raise HTTPException(429, 'Слишком много попыток. Подождите 5 минут')
    except HTTPException:
        raise
    except Exception:
        pass


@app.get('/api/hello')
def hello():
    return {'message': 'hello-world', 'service': 'quiet-desk'}


@app.get('/api/health')
def health():
    with pool.connection() as conn:
        conn.execute('SELECT 1')
    return {'status': 'ok', 'service': 'quiet-desk'}


@app.get('/metrics')
def metrics():
    return Response(generate_latest(), headers={'Content-Type': CONTENT_TYPE_LATEST})


@app.post('/api/auth/register', status_code=201)
def register(body: Registration, request: Request, response: Response):
    email = email_checked(body.email)
    rate_auth(request, email)
    with pool.connection() as conn:
        user = conn.execute("INSERT INTO users(email,name,password_hash) VALUES(%s,%s,%s) ON CONFLICT(email) DO NOTHING RETURNING id,email,name,role",
                            (email, body.name.strip(), password_hash(body.password))).fetchone()
        if not user:
            raise HTTPException(409, 'Этот email уже зарегистрирован')
        set_session(response, conn, user['id'])
        audit(conn, 'register', user['id'])
    return user


@app.post('/api/auth/login')
def login(body: Credentials, request: Request, response: Response):
    email = email_checked(body.email)
    rate_auth(request, email)
    with pool.connection() as conn:
        user = conn.execute('SELECT * FROM users WHERE email=%s', (email,)).fetchone()
        valid = password_matches(body.password, user['password_hash'] if user else DUMMY_HASH)
        if not user or not valid:
            audit(conn, 'login_failed', detail=hashlib.sha256(email.encode()).hexdigest()[:12])
            conn.commit()
            raise HTTPException(401, 'Неверный email или пароль')
        set_session(response, conn, user['id'])
        audit(conn, 'login', user['id'])
        return {k: user[k] for k in ('id', 'email', 'name', 'role')}


@app.post('/api/auth/logout')
def logout(request: Request, response: Response):
    token = request.cookies.get('shop_session', '')
    with pool.connection() as conn:
        conn.execute('DELETE FROM sessions WHERE token_hash=%s', (hashlib.sha256(token.encode()).hexdigest(),))
    response.delete_cookie('shop_session', path=BASE, secure=True, httponly=True, samesite='strict')
    return {'ok': True}


@app.get('/api/session')
def session(request: Request):
    try:
        return current_user(request)
    except HTTPException as exc:
        if exc.status_code == 401:
            return None
        raise


@app.get('/api/me')
def me(user=Depends(current_user)):
    return user


def invalidate_catalog():
    try:
        cache.delete('catalog:v1')
    except Exception:
        log.warning('cache_invalidation_failed')


@app.get('/api/products')
def products(response: Response):
    try:
        value = cache.get('catalog:v1')
        if value:
            cache.incr('stats:cache_hits')
            response.headers['X-Catalog-Cache'] = 'HIT'
            CATALOG_READS.labels('redis').inc()
            return json.loads(value)
    except Exception:
        pass
    with pool.connection() as conn:
        rows = conn.execute('SELECT * FROM products WHERE active ORDER BY id').fetchall()
    value = [{**r, 'created_at': r['created_at'].isoformat()} for r in rows]
    try:
        cache.setex('catalog:v1', 30, json.dumps(value, ensure_ascii=False))
        cache.incr('stats:cache_misses')
    except Exception:
        pass
    response.headers['X-Catalog-Cache'] = 'MISS'
    CATALOG_READS.labels('postgres').inc()
    return value


class Product(BaseModel):
    name: str = Field(min_length=2, max_length=100)
    description: str = Field(min_length=5, max_length=1500)
    category: str = Field(min_length=2, max_length=40)
    price_cents: int = Field(gt=0, le=10000000)
    art: str = Field(default='notebook', pattern='^(notebook|lamp|mug|organizer|planner|stand)$')
    color: str = Field(default='#b4c6b5', pattern='^#[0-9a-fA-F]{6}$')
    active: bool = True

    @field_validator('name', 'description', 'category', mode='before')
    @classmethod
    def trim_text(cls, value):
        return value.strip() if isinstance(value, str) else value


@app.post('/api/admin/products', status_code=201)
def add_product(body: Product, user=Depends(admin)):
    with pool.connection() as conn:
        row = conn.execute('INSERT INTO products(name,description,category,price_cents,art,color,active) VALUES(%s,%s,%s,%s,%s,%s,%s) RETURNING *',
                           tuple(body.model_dump().values())).fetchone()
        audit(conn, 'product_created', user['id'], str(row['id']))
    invalidate_catalog()
    return row


@app.put('/api/admin/products/{pid}')
def update_product(pid: int, body: Product, user=Depends(admin)):
    with pool.connection() as conn:
        row = conn.execute('UPDATE products SET name=%s,description=%s,category=%s,price_cents=%s,art=%s,color=%s,active=%s WHERE id=%s RETURNING *',
                           (*body.model_dump().values(), pid)).fetchone()
        if not row:
            raise HTTPException(404, 'Товар не найден')
        audit(conn, 'product_updated', user['id'], str(pid))
    invalidate_catalog()
    return row


@app.delete('/api/admin/products/{pid}')
def delete_product(pid: int, user=Depends(admin)):
    with pool.connection() as conn:
        row = conn.execute('DELETE FROM products WHERE id=%s RETURNING id', (pid,)).fetchone()
        if not row:
            raise HTTPException(404, 'Товар не найден')
        audit(conn, 'product_deleted', user['id'], str(pid))
    invalidate_catalog()
    return {'ok': True}


class Item(BaseModel):
    product_id: int = Field(gt=0)
    quantity: int = Field(ge=1, le=50)


class Order(BaseModel):
    items: list[Item] = Field(min_length=1, max_length=20)
    recipient: str = Field(min_length=2, max_length=100)
    contact: str = Field(min_length=5, max_length=160)
    note: str = Field(default='', max_length=1000)
    idempotency_key: uuid.UUID

    @field_validator('recipient', 'contact', mode='before')
    @classmethod
    def trim_contact(cls, value):
        return value.strip() if isinstance(value, str) else value


@app.post('/api/orders', status_code=201)
def create_order(body: Order, user=Depends(order_user)):
    ids = [i.product_id for i in body.items]
    if len(set(ids)) != len(ids) or sum(i.quantity for i in body.items) > 50:
        raise HTTPException(422, 'Допускается до 50 единиц без повторяющихся позиций')
    with pool.connection() as conn:
        conn.execute('SELECT pg_advisory_xact_lock(%s)', (user['id'],))
        existing = conn.execute('SELECT * FROM orders WHERE user_id=%s AND idempotency_key=%s', (user['id'], body.idempotency_key)).fetchone()
        if existing:
            return existing
        recent = conn.execute("SELECT count(*) AS n FROM orders WHERE user_id=%s AND created_at>now()-interval '1 hour'", (user['id'],)).fetchone()['n']
        if recent >= 30:
            raise HTTPException(429, 'Лимит заказов: 30 в час')
        rows = conn.execute('SELECT * FROM products WHERE id=ANY(%s) AND active FOR SHARE', (ids,)).fetchall()
        catalog = {r['id']: r for r in rows}
        if len(catalog) != len(ids):
            raise HTTPException(409, 'Один из товаров больше недоступен. Обновите каталог')
        total = sum(catalog[i.product_id]['price_cents'] * i.quantity for i in body.items)
        if total > 100000000:
            raise HTTPException(422, 'Слишком большая сумма заказа')
        oid = uuid.uuid4()
        row = conn.execute('INSERT INTO orders(id,user_id,idempotency_key,total_cents,recipient,contact,note) VALUES(%s,%s,%s,%s,%s,%s,%s) RETURNING *',
                           (oid, user['id'], body.idempotency_key, total, body.recipient.strip(), body.contact.strip(), body.note.strip())).fetchone()
        for item in body.items:
            p = catalog[item.product_id]
            conn.execute('INSERT INTO order_items(order_id,product_id,name,price_cents,quantity) VALUES(%s,%s,%s,%s,%s)',
                         (oid, p['id'], p['name'], p['price_cents'], item.quantity))
        conn.execute('INSERT INTO outbox(order_id) VALUES(%s)', (oid,))
        audit(conn, 'order_accepted', user['id'], str(oid))
    return row


def get_order(conn, oid, user):
    row = conn.execute('SELECT * FROM orders WHERE id=%s AND (user_id=%s OR %s)', (oid, user['id'], user['role'] == 'admin')).fetchone()
    if not row:
        audit(conn, 'order_access_denied', user['id'], str(oid))
        conn.commit()
        raise HTTPException(404, 'Заказ не найден')
    return row


@app.get('/api/orders')
def orders(user=Depends(order_user)):
    with pool.connection() as conn:
        rows = conn.execute('SELECT * FROM orders WHERE user_id=%s ORDER BY created_at DESC LIMIT 100', (user['id'],)).fetchall()
        for row in rows:
            row['items'] = conn.execute('SELECT name,quantity,price_cents FROM order_items WHERE order_id=%s ORDER BY id', (row['id'],)).fetchall()
    return rows


@app.get('/api/orders/{oid}')
def order(oid: uuid.UUID, user=Depends(order_user)):
    with pool.connection() as conn:
        row = get_order(conn, oid, user)
        row['items'] = conn.execute('SELECT name,quantity,price_cents FROM order_items WHERE order_id=%s ORDER BY id', (oid,)).fetchall()
    return row


@app.get('/api/orders/{oid}/document')
def document(oid: uuid.UUID, user=Depends(order_user)):
    with pool.connection() as conn:
        row = get_order(conn, oid, user)
    if row['status'] != 'document_ready':
        raise HTTPException(409, 'Документ ещё готовится')
    path = DOCUMENTS / f'{oid}.pdf'
    if not path.is_file():
        raise HTTPException(503, 'Документ временно недоступен')
    return FileResponse(path, media_type='application/pdf', filename=f'quiet-desk-{str(oid)[:8]}.pdf')


@app.get('/api/admin/orders')
def admin_orders(user=Depends(admin)):
    with pool.connection() as conn:
        return conn.execute('SELECT o.*,u.email FROM orders o JOIN users u ON o.user_id=u.id ORDER BY created_at DESC LIMIT 100').fetchall()


@app.get('/api/admin/users')
def admin_users(after: int = 0, user=Depends(admin)):
    with pool.connection() as conn:
        return conn.execute('SELECT id,email,name,role FROM users WHERE id>%s ORDER BY id LIMIT 100',
                            (after,)).fetchall()


class RoleChange(BaseModel):
    role: Literal['customer', 'admin', 'monitor']


@app.put('/api/admin/users/{uid}/role')
def change_role(uid: int, body: RoleChange, user=Depends(admin)):
    with pool.connection() as conn:
        conn.execute('SELECT pg_advisory_xact_lock(323480, 1)')
        actor = conn.execute('SELECT role FROM users WHERE id=%s', (user['id'],)).fetchone()
        if not actor or actor['role'] != 'admin':
            raise HTTPException(403, 'Недостаточно прав')
        target = conn.execute('SELECT role FROM users WHERE id=%s FOR UPDATE', (uid,)).fetchone()
        if not target:
            raise HTTPException(404, 'Пользователь не найден')
        if target['role'] != body.role:
            if target['role'] == 'admin' and conn.execute(
                "SELECT count(*) AS count FROM users WHERE role='admin'"
            ).fetchone()['count'] == 1:
                raise HTTPException(409, 'Должен остаться хотя бы один администратор')
            conn.execute('UPDATE users SET role=%s WHERE id=%s', (body.role, uid))
            audit(conn, 'role_changed', user['id'], f'{uid}:{target["role"]}:{body.role}')
    return {'id': uid, 'role': body.role}


@app.get('/api/admin/ops')
def ops(user=Depends(admin)):
    with pool.connection() as conn:
        counts = conn.execute("SELECT count(*) AS orders,count(*) FILTER(WHERE status='document_ready') AS documents FROM orders").fetchone()
        counts['pending_events'] = conn.execute('SELECT count(*) AS n FROM outbox WHERE published_at IS NULL').fetchone()['n']
        counts['processing'] = conn.execute("SELECT count(*) AS waiting,count(*) FILTER(WHERE created_at<now()-interval '30 seconds') AS delayed,COALESCE(EXTRACT(EPOCH FROM now()-min(created_at)),0)::int AS oldest_seconds FROM orders WHERE status='accepted'").fetchone()
        counts['audit'] = conn.execute('SELECT event,detail,created_at FROM audit ORDER BY id DESC LIMIT 20').fetchall()
    counts['database'] = {'status': 'ok'}
    try:
        counts['cache'] = {'status': 'ok', 'hits': int(cache.get('stats:cache_hits') or 0), 'misses': int(cache.get('stats:cache_misses') or 0)}
    except Exception:
        counts['cache'] = {'status': 'unavailable'}
    connection = None
    try:
        connection, channel = broker()
        queue = channel.queue_declare(queue=QUEUE, passive=True).method
        counts['queue'] = {'status': 'ok', 'ready': queue.message_count, 'consumers': queue.consumer_count}
    except Exception:
        counts['queue'] = {'status': 'unavailable'}
    finally:
        if connection and connection.is_open:
            try:
                connection.close()
            except Exception:
                pass
    return counts
