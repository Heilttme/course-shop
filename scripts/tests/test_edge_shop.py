import importlib.util
from pathlib import Path
import unittest

spec = importlib.util.spec_from_file_location('edge_shop', Path(__file__).resolve().parents[2] / 'scripts/edge-shop.py')
edge = importlib.util.module_from_spec(spec)
spec.loader.exec_module(edge)

ARCHIVE = '    location / {\n        limit_req zone=candy_archive burst=40 nodelay;\n        proxy_pass http://127.0.0.1:17861;\n    }\n'
UNRELATED = '    location /health { return 200 "healthy"; }\n    location /shop-special/ { return 404; }\n'
LEGACY = '    location = /shop { return 302 /shop/; }\n    location ^~ /shop/ {\n        proxy_pass http://127.0.0.1:18080/;\n    }\n'


class EdgeShopTest(unittest.TestCase):
    def test_separates_api_and_static_without_changing_other_routes(self):
        source = 'server {\n' + UNRELATED + LEGACY + ARCHIVE + '}\n'
        result = edge.configured_source(source)
        self.assertIn(UNRELATED, result)
        self.assertIn(ARCHIVE, result)
        self.assertIn('location ^~ /shop/api/', result)
        self.assertIn('zone=quiet_desk_static burst=40', result)
        self.assertEqual(edge.without_shop_routes(result), edge.without_shop_routes(source))

    def test_monitoring_routes_require_monitor_role(self):
        result = edge.configured_source('server {\n' + LEGACY + ARCHIVE + '}\n')
        check = result.split('location = /shop/_monitor_auth {')[1].split('}')[0]
        self.assertIn('internal;', check)
        self.assertIn('/api/monitor/access', check)
        for panel in ('grafana', 'prometheus', 'alertmanager', 'kibana'):
            route = result.split(f'location ^~ /shop/monitor/{panel}/ {{')[1].split('\n    }')[0]
            self.assertIn('auth_request /shop/_monitor_auth;', route)
            self.assertIn('proxy_set_header Cookie "";', route)
            self.assertIn('proxy_hide_header Set-Cookie;', route)

    def test_repeated_configuration_is_identical(self):
        first = edge.configured_source('server {\n' + LEGACY + ARCHIVE + '}\n')
        self.assertEqual(edge.configured_source(first), first)

    def test_missing_protected_route_is_rejected(self):
        with self.assertRaises(RuntimeError):
            edge.configured_source('server {\n' + LEGACY + '}\n')

    def test_unbalanced_owned_block_is_rejected(self):
        with self.assertRaises(RuntimeError):
            edge.without_shop_routes('    location ^~ /shop/ {\n return 200;')


if __name__ == '__main__':
    unittest.main(verbosity=2)
