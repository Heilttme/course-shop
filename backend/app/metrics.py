from prometheus_client import Counter, Histogram

HTTP_REQUESTS = Counter('shop_http_requests', 'Completed API requests', ('method', 'route', 'status'))
HTTP_DURATION = Histogram('shop_http_request_duration_seconds', 'API request duration', ('route',))
CATALOG_READS = Counter('shop_catalog_reads', 'Catalog reads by source', ('source',))
PUBLISHED_EVENTS = Counter('shop_outbox_published', 'Events confirmed by the broker')
READY_DOCUMENTS = Counter('shop_documents_ready', 'Order PDFs saved by the worker')
