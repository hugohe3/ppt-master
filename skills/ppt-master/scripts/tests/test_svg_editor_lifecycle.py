#!/usr/bin/env python3
"""Check preview ownership before launcher reuse and shutdown.

Run with: python3 -m unittest tests.test_svg_editor_lifecycle
Dependencies: standard library and the editor's Flask dependency.
"""

import io
import json
import tempfile
import unittest
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch

from svg_editor import server


class PreviewIdentityTests(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.project = Path(temporary.name).resolve()
        (self.project / 'svg_output').mkdir()
        self.lock = {'pid': 12345, 'port': 6060}
        self.lock_file = server._lock_file(self.project)
        self.lock_file.parent.mkdir()
        self.lock_file.write_text(json.dumps(self.lock), encoding='utf-8')
        self.health = {
            'service': 'live_preview', 'project': str(self.project), 'pid': 12345,
        }

    def _response(self, request, **kwargs):
        url = request.full_url if hasattr(request, 'full_url') else request
        body = self.health if url.endswith('/api/health') else {'status': 'ok'}
        response = io.BytesIO(json.dumps(body).encode('utf-8'))
        response.status = 200
        return response

    def _run(self, flags, *, health=None, network_error=None):
        if health is not None:
            self.health = health
        with ExitStack() as stack:
            request = stack.enter_context(patch.object(
                server, '_urlopen_local', side_effect=network_error or self._response,
            ))
            kill = stack.enter_context(patch.object(server.os, 'kill'))
            browser = stack.enter_context(patch.object(server, '_open_browser'))
            stack.enter_context(patch.object(server, '_find_free_port', return_value=6061))
            stack.enter_context(patch.object(server, '_claim_lock', return_value=self.lock))
            stack.enter_context(patch.object(
                server, '_process_alive', side_effect=[True, False, False],
            ))
            result = server.main([str(self.project), *flags])
        return result, request, kill, browser

    def test_copied_lock_refuses_reuse_in_all_launch_paths(self) -> None:
        self.health['project'] = str(self.project / 'other')
        for flags in ([], ['--daemon'], ['--port', '6060']):
            with self.subTest(flags=flags):
                result, request, kill, browser = self._run(flags)
                self.assertEqual(result, 1)
                browser.assert_not_called()
                kill.assert_not_called()
                self.assertTrue(self.lock_file.exists())
                self.assertEqual(request.call_count, 1)

    def test_copied_legacy_lock_refuses_reuse(self) -> None:
        self.health['project'] = str(self.project / 'other')
        legacy = self.project / server.LEGACY_LOCK_FILE_NAME
        legacy.write_text(json.dumps(self.lock), encoding='utf-8')
        result, _, kill, browser = self._run([])
        self.assertEqual(result, 1)
        self.assertTrue(legacy.exists())
        kill.assert_not_called()
        browser.assert_not_called()

    def test_shutdown_requires_project_service_and_pid_identity(self) -> None:
        for field, value in (
            ('project', str(self.project / 'other')),
            ('service', 'confirm_ui'),
            ('pid', 54321),
        ):
            with self.subTest(field=field):
                health = {**self.health, field: value}
                result, request, kill, _ = self._run(['--shutdown'], health=health)
                self.assertEqual(result, 1)
                self.assertEqual(request.call_count, 1)
                self.assertTrue(request.call_args.args[0].endswith('/api/health'))
                kill.assert_not_called()
                self.assertTrue(self.lock_file.exists())
                self.health = {
                    'service': 'live_preview', 'project': str(self.project), 'pid': 12345,
                }

    def test_unavailable_health_never_reuses_or_signals(self) -> None:
        for flags in (['--daemon'], ['--shutdown']):
            with self.subTest(flags=flags):
                result, _, kill, browser = self._run(flags, network_error=OSError('offline'))
                self.assertEqual(result, 1)
                kill.assert_not_called()
                browser.assert_not_called()
                self.assertTrue(self.lock_file.exists())

    def test_same_project_reuses_and_stops_normally(self) -> None:
        result, request, kill, browser = self._run(['--daemon'])
        self.assertEqual(result, 0)
        self.assertEqual(request.call_count, 1)
        browser.assert_called_once_with(server._server_url(6060))
        kill.assert_not_called()
        result, request, kill, _ = self._run(['--shutdown'])
        self.assertEqual(result, 0)
        self.assertEqual(request.call_count, 2)
        self.assertEqual(request.call_args.args[0].method, 'POST')
        kill.assert_not_called()
        self.assertFalse(self.lock_file.exists())

    def test_explicit_other_port_still_refuses_reuse(self) -> None:
        result, _, kill, browser = self._run(['--daemon', '--port', '6061'])
        self.assertEqual(result, 1)
        browser.assert_not_called()
        kill.assert_not_called()

    def test_stale_lock_is_cleared_without_contacting_service(self) -> None:
        with patch.object(server, '_process_alive', return_value=False), patch.object(
            server, '_urlopen_local',
        ) as request, patch.object(server.os, 'kill') as kill:
            self.assertEqual(server.main([str(self.project), '--shutdown']), 0)
        request.assert_not_called()
        kill.assert_not_called()
        self.assertFalse(self.lock_file.exists())

    def test_live_launch_refuses_reusing_plain_server(self) -> None:
        for live_value in (False, None, 'false', 'true', 1):
            health = {
                'service': 'live_preview', 'project': str(self.project), 'pid': 12345,
            }
            if live_value is not None:
                health['live'] = live_value
            for flags in (['--daemon', '--live'], ['--live']):
                with self.subTest(live_value=live_value, flags=flags):
                    with self.assertLogs(server.logger, level='ERROR') as logs:
                        result, request, kill, browser = self._run(flags, health=health)
                    self.assertEqual(result, 1)
                    self.assertEqual(request.call_count, 1)
                    browser.assert_not_called()
                    kill.assert_not_called()
                    self.assertTrue(any('live=false' in line for line in logs.output))

    def test_shutdown_stops_live_legacy_lock_even_when_primary_lock_is_stale(self) -> None:
        self.lock_file.write_text(json.dumps({'pid': 99999, 'port': 6061}), encoding='utf-8')
        legacy_file = self.project / server.LEGACY_LOCK_FILE_NAME
        legacy_file.write_text(json.dumps({'pid': 12345, 'port': 6060}), encoding='utf-8')
        alive_map = {99999: False, 12345: True}

        def fake_alive(pid: int) -> bool:
            if pid == 12345 and fake_alive.stopped:
                return False
            return alive_map.get(pid, False)

        fake_alive.stopped = False

        def fake_urlopen(request, **kwargs):
            url = request.full_url if hasattr(request, 'full_url') else request
            if url.endswith('/api/shutdown'):
                fake_alive.stopped = True
            return self._response(request, **kwargs)

        with patch.object(server, '_process_alive', side_effect=fake_alive), patch.object(
            server, '_urlopen_local', side_effect=fake_urlopen,
        ) as request, patch.object(server.os, 'kill') as kill:
            result = server.main([str(self.project), '--shutdown'])
        self.assertEqual(result, 0)
        self.assertEqual(request.call_count, 2)
        kill.assert_not_called()
        self.assertFalse(self.lock_file.exists())
        self.assertFalse(legacy_file.exists())

    def test_wait_for_ready_rejects_non_live_health_when_live_required(self) -> None:
        class DummyProc:
            returncode = None

            def poll(self):
                return None

        self.health['live'] = False
        with patch.object(server, '_urlopen_local', side_effect=self._response), patch.object(
            server.time, 'sleep', return_value=None,
        ), self.assertLogs(server.logger, level='ERROR') as logs:
            pid = server._wait_for_ready(6060, DummyProc(), self.project, timeout=0.05, require_live=True)
        self.assertEqual(pid, 0)
        self.assertTrue(any('live=true' in line for line in logs.output))

    def test_live_launch_reuses_live_server(self) -> None:
        health = {**self.health, 'live': True}
        with self.assertLogs(server.logger, level='INFO') as logs:
            result, request, kill, browser = self._run(['--daemon', '--live'], health=health)
        self.assertEqual(result, 0)
        self.assertEqual(request.call_count, 1)
        browser.assert_called_once_with(server._server_url(6060))
        kill.assert_not_called()
        self.assertTrue(any('browser launch requested' in line for line in logs.output))

    def test_plain_launch_can_reuse_live_server(self) -> None:
        health = {**self.health, 'live': True}
        result, request, kill, browser = self._run(['--daemon', '--no-browser'], health=health)
        self.assertEqual(result, 0)
        self.assertEqual(request.call_count, 1)
        browser.assert_not_called()
        kill.assert_not_called()

    def test_reuse_reports_browser_auto_open_failure(self) -> None:
        with patch.object(server, '_open_browser', return_value=False), patch.object(
            server, '_urlopen_local', side_effect=self._response,
        ), patch.object(server, '_process_alive', return_value=True), self.assertLogs(
            server.logger, level='INFO',
        ) as logs:
            result = server.main([str(self.project), '--daemon'])
        self.assertEqual(result, 0)
        self.assertTrue(any('browser did not auto-open' in line for line in logs.output))

    def test_shutdown_stops_valid_primary_lock_even_when_legacy_pid_was_recycled(self) -> None:
        legacy_file = self.project / server.LEGACY_LOCK_FILE_NAME
        legacy_file.write_text(json.dumps({'pid': 77777, 'port': 6069}), encoding='utf-8')
        stopped = []

        def fake_alive(pid: int) -> bool:
            if pid == 12345:
                return not stopped
            return pid == 77777

        def fake_urlopen(request, **kwargs):
            url = request.full_url if hasattr(request, 'full_url') else request
            if ':6069/' in url:
                raise OSError('unrelated process')
            if url.endswith('/api/shutdown'):
                stopped.append(True)
            return self._response(request, **kwargs)

        with patch.object(server, '_process_alive', side_effect=fake_alive), patch.object(
            server, '_urlopen_local', side_effect=fake_urlopen,
        ), patch.object(server.os, 'kill') as kill:
            result = server.main([str(self.project), '--shutdown'])
        self.assertEqual(result, 0)
        self.assertEqual(stopped, [True])
        kill.assert_not_called()
        self.assertFalse(self.lock_file.exists())

    def test_urlopen_local_bypasses_environment_http_proxy(self) -> None:
        import http.server
        import os
        import threading
        import server_common

        class _OkHandler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b'{"status":"ok"}')

            def log_message(self, *args):
                pass

        env = {'HTTP_PROXY': 'http://127.0.0.1:9', 'ALL_PROXY': 'socks5://127.0.0.1:9', 'NO_PROXY': '', 'no_proxy': ''}
        try:
            httpd = http.server.HTTPServer(('127.0.0.1', 0), _OkHandler)
        except PermissionError:
            # Sandboxes can deny loopback sockets. Keep urllib and its proxy
            # selection live, and assert which address reaches the transport.
            with patch.dict(os.environ, env), patch('socket.create_connection') as connect:
                transport = connect.return_value
                transport.makefile.return_value = io.BytesIO(b'HTTP/1.0 200 OK\r\n\r\n{"status":"ok"}')
                with server_common.urlopen_local('http://127.0.0.1:6060/api/health', timeout=2) as resp:
                    self.assertEqual(json.load(resp), {'status': 'ok'})
                self.assertEqual(connect.call_args.args[0], ('127.0.0.1', 6060))
                self.assertIn(b'GET /api/health HTTP/', transport.sendall.call_args.args[0])
            return
        port = httpd.server_address[1]
        thread = threading.Thread(target=httpd.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(httpd.shutdown)
        self.addCleanup(httpd.server_close)

        with patch.dict(os.environ, env):
            with server_common.urlopen_local(f'http://127.0.0.1:{port}/api/health', timeout=2) as resp:
                self.assertEqual(json.load(resp), {'status': 'ok'})

    def test_confirm_ui_shutdown_refuses_unverified_owner_without_signaling(self) -> None:
        from confirm_ui import server as confirm_server

        lock_file = self.project / confirm_server.LOCK_FILE_NAME
        lock_file.write_text(json.dumps({'pid': 22222, 'port': 5050}), encoding='utf-8')
        bad_health = io.BytesIO(json.dumps({
            'service': 'confirm_ui', 'project': str(self.project / 'other'), 'pid': 22222,
        }).encode('utf-8'))
        bad_health.status = 200
        with patch.object(confirm_server, '_process_alive', return_value=True), patch.object(
            confirm_server, '_urlopen_local', return_value=bad_health,
        ) as req, patch.object(confirm_server.os, 'kill') as kill:
            rc = confirm_server._shutdown_existing(lock_file, self.project)
        self.assertEqual(rc, 1)
        self.assertEqual(req.call_count, 1)
        kill.assert_not_called()
        self.assertTrue(lock_file.exists())

        with patch.object(confirm_server, '_process_alive', return_value=True), patch.object(
            confirm_server, '_urlopen_local', side_effect=OSError('offline'),
        ), patch.object(confirm_server.os, 'kill') as kill:
            rc2 = confirm_server._shutdown_existing(lock_file, self.project)
        self.assertEqual(rc2, 1)
        kill.assert_not_called()
        self.assertTrue(lock_file.exists())

    def test_claim_lock_recovers_recycled_self_pid_in_new_namespace(self) -> None:
        import os
        import server_common

        self.lock_file.write_text(
            json.dumps({'pid': os.getpid(), 'port': 6061}), encoding='utf-8',
        )
        conflict = server_common.claim_lock(self.lock_file, 6062)
        self.assertIsNone(conflict)
        claimed = server_common.read_lock(self.lock_file)
        self.assertEqual(claimed, {'pid': os.getpid(), 'port': 6062})

    def test_daemon_clears_stale_dead_lock_before_spawning_child(self) -> None:
        observed_lock_before_spawn = []

        def fake_popen(*args, **kwargs):
            observed_lock_before_spawn.append(self.lock_file.exists())

            class _Proc:
                returncode = None

                def poll(self):
                    return None

            return _Proc()

        with patch.object(server, '_process_alive', return_value=False), patch.object(
            server, '_popen_detached', side_effect=fake_popen,
        ), patch.object(server, '_wait_for_ready', return_value=42), patch.object(
            server, '_find_free_port', return_value=6061,
        ):
            rc = server.main([str(self.project), '--daemon', '--live', '--no-browser'])
        self.assertEqual(rc, 0)
        self.assertEqual(observed_lock_before_spawn, [False])

    def test_shutdown_clears_recycled_self_pid_lock_as_stale(self) -> None:
        import os

        self.lock_file.write_text(
            json.dumps({'pid': os.getpid(), 'port': 6061}), encoding='utf-8',
        )
        with patch.object(server, '_urlopen_local') as req, patch.object(
            server.os, 'kill',
        ) as kill:
            rc = server.main([str(self.project), '--shutdown'])
        self.assertEqual(rc, 0)
        req.assert_not_called()
        kill.assert_not_called()
        self.assertFalse(self.lock_file.exists())
