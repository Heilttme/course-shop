import importlib.util
import io
from pathlib import Path
import sqlite3
import struct
import unittest
from unittest.mock import Mock, patch


SOURCE = Path(__file__).resolve().parents[2] / 'monitoring/server-monitor/monitor.py'
SPEC = importlib.util.spec_from_file_location('server_monitor', SOURCE)
monitor = importlib.util.module_from_spec(SPEC)
with patch('sqlite3.connect', return_value=sqlite3.connect(':memory:')):
    SPEC.loader.exec_module(monitor)


def frame(stream, line):
    data = line.encode() + b'\n'
    return struct.pack('>BxxxI', stream, len(data)) + data


def response(payload, status=200):
    result = io.BytesIO(payload)
    result.status = status
    return result


class DockerLogsTest(unittest.TestCase):
    def setUp(self):
        monitor.DB.execute('DELETE FROM events')
        self.conn = Mock()
        self.stamp = '2026-12-20T16:42:51.426552837Z'

    def test_resume_preserves_nanoseconds_and_both_streams(self):
        second = '2026-12-20T16:42:51.426552838Z'
        third = '2026-12-20T16:42:51.426552839Z'
        self.conn.getresponse.return_value = response(
            frame(1, self.stamp + ' old') + frame(2, second + ' error') + frame(1, third + ' ok'))
        self.assertEqual(list(monitor.stream_logs(self.conn, 'api', self.stamp)),
                         [(second, 'error'), (third, 'ok')])
        self.assertIn('since=1797784971.426552837', self.conn.request.call_args.args[1])

    def test_broken_source_does_not_block_others(self):
        self.conn.getresponse.side_effect = [
            response(b'', 404), response(frame(1, self.stamp + ' healthy')),
            response(b''), response(frame(1, self.stamp + ' incomplete')[:-2]),
            *[response(b'') for _ in range(len(monitor.SERVICES)-4)]]
        with patch.object(monitor, 'DockerConnection', return_value=self.conn):
            self.assertEqual(monitor.collect_all(), ['web', 'worker'])
        self.assertEqual(monitor.DB.execute('SELECT component, message FROM events').fetchall(),
                         [('api', 'healthy')])
        self.assertEqual(self.conn.request.call_count, len(monitor.SERVICES))
        self.assertIn('tail=100', self.conn.request.call_args.args[1])

    def test_limits_frame_before_allocating(self):
        self.conn.getresponse.return_value = response(struct.pack('>BxxxI', 1, 2**31))
        with self.assertRaises(ValueError):
            list(monitor.stream_logs(self.conn, 'api', None))


if __name__ == '__main__':
    unittest.main()
