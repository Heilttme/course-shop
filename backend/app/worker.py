import json
import os
import time
from html import escape
from pathlib import Path

from prometheus_client import start_http_server
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle

from app.common import DOCUMENTS, QUEUE, audit, broker, log, pool
from app.metrics import READY_DOCUMENTS


def money(cents):
    return f'{cents / 100:,.2f}'.replace(',', ' ') + ' RUB'


def create_pdf(row, items, target):
    font = Path('/app/app/font.ttf')
    if font.exists():
        pdfmetrics.registerFont(TTFont('Desk', str(font)))
        name = 'Desk'
    else:
        name = 'Helvetica'
    styles = getSampleStyleSheet()
    for style in styles.byName.values():
        style.fontName = name
    styles.add(ParagraphStyle(name='SmallDesk', fontName=name, fontSize=9, leading=14))
    doc = SimpleDocTemplate(str(target), pagesize=A4, rightMargin=42, leftMargin=42)
    parts = [Paragraph('Тихий стол', styles['Title']), Spacer(1, 16),
             Paragraph('Подтверждение заказа · ' + str(row['id'])[:8].upper(), styles['Heading2']),
             Paragraph('Дата: ' + row['created_at'].strftime('%d.%m.%Y %H:%M UTC'), styles['Normal']),
             Paragraph('Получатель: ' + escape(row['recipient']), styles['Normal']), Spacer(1, 20)]
    data = [['Товар', 'Кол-во', 'Цена', 'Сумма']]
    for item in items:
        data.append([Paragraph(escape(item['name']), styles['SmallDesk']), str(item['quantity']), money(item['price_cents']), money(item['price_cents'] * item['quantity'])])
    table = Table(data, colWidths=[235, 50, 95, 100], repeatRows=1)
    table.setStyle(TableStyle([('FONTNAME', (0,0),(-1,-1), name), ('FONTSIZE',(0,0),(-1,-1),9),
        ('BACKGROUND',(0,0),(-1,0), colors.HexColor('#e8eee6')), ('BOTTOMPADDING',(0,0),(-1,-1),12),
        ('TOPPADDING',(0,0),(-1,-1),12), ('LINEBELOW',(0,0),(-1,-1),0.3,colors.HexColor('#dddddd'))]))
    parts += [table, Spacer(1,20), Paragraph('Итого: ' + money(row['total_cents']), styles['Heading2'])]
    if row['note']:
        parts.append(Paragraph('Комментарий: ' + escape(row['note']), styles['Normal']))
    parts += [Spacer(1, 28), Paragraph('Учебный магазин. Заказ не является оплатой или фискальным чеком. Реальная продажа и доставка не осуществляются.', styles['SmallDesk'])]
    doc.build(parts)


def handle(channel, method, properties, body):
    try:
        import uuid
        oid = uuid.UUID(json.loads(body)['order_id'])
        generated = False
        with pool.connection() as conn:
            row = conn.execute('SELECT * FROM orders WHERE id=%s FOR UPDATE', (oid,)).fetchone()
            if not row:
                channel.basic_ack(method.delivery_tag)
                return
            path = DOCUMENTS / f'{oid}.pdf'
            if row['status'] != 'document_ready' or not path.exists():
                items = conn.execute('SELECT * FROM order_items WHERE order_id=%s ORDER BY id', (oid,)).fetchall()
                tmp = DOCUMENTS / f'{oid}.tmp'
                create_pdf(row, items, tmp)
                os.replace(tmp, path)
                conn.execute("UPDATE orders SET status='document_ready',document_name=%s WHERE id=%s", (path.name, oid))
                audit(conn, 'document_ready', row['user_id'], str(oid))
                generated = True
        if generated:
            READY_DOCUMENTS.inc()
        channel.basic_ack(method.delivery_tag)
    except (ValueError, KeyError, json.JSONDecodeError):
        log.warning('invalid_message')
        channel.basic_nack(method.delivery_tag, requeue=False)
    except Exception:
        log.exception('document_retry')
        time.sleep(2)
        channel.basic_nack(method.delivery_tag, requeue=True)


def main():
    pool.open(wait=True, timeout=30)
    DOCUMENTS.mkdir(exist_ok=True)
    if os.environ.get('WORKER_METRICS_PORT'):
        start_http_server(int(os.environ['WORKER_METRICS_PORT']))
    while True:
        connection = None
        try:
            connection, channel = broker()
            channel.basic_qos(prefetch_count=1)
            channel.basic_consume(queue=QUEUE, on_message_callback=handle)
            log.info('worker_ready')
            channel.start_consuming()
        except Exception as exc:
            log.warning('broker_reconnect %s', type(exc).__name__)
            time.sleep(5)
        finally:
            if connection and connection.is_open:
                connection.close()


if __name__ == '__main__':
    main()
