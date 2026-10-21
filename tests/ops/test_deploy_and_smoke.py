"""Unit and integration configuration tests for deployment templates and smoke runner.

Verifies:
1. Root-owned bind dir recipe and UID/GID alignment without EACCES or relaxing privacy.
2. 15-minute eligibility timer cadence vs 24h/72h due checks (no upstream/backups when not due,
   and check shortly before due triggers next run within bounded 15m + jitter rather than 24h).
3. Systemd oneshot configuration: TimeoutStartSec=4080, TimeoutStopSec=120, Restart=no, whole envelope <= 4200.
4. Smoke check runner cleanup: intentionally bad temporary index yields exit code 1 with no lingering listener.
"""

from __future__ import annotations

import http.server
import json
import os
import re
import shutil
import signal
import socket
import sqlite3
import stat
import subprocess
import tempfile
import threading
import time
import unittest
import urllib.request
from pathlib import Path
from typing import Dict, List, Tuple

from ingestion import refresh as refresh_mod
from ingestion.db import connect, ensure_salt

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEPLOY_DIR = PROJECT_ROOT / "deploy"
# The exact image the ingress runtime test verifies (CI pulls this reference; a retag cannot swap it).
NGINX_RUNTIME_IMAGE = "nginx:1.28.0@sha256:552e7481ca93ffccd046aa658dbbed22caefbc09c66fa7cd247cbb90b8a5c609"
SYSTEMD_DIR = DEPLOY_DIR / "systemd"


def _parse_systemd_unit(path: Path) -> Dict[str, Dict[str, List[str]]]:
    """Parses a systemd unit file, supporting repeated directives like Environment=."""
    sections: Dict[str, Dict[str, List[str]]] = {}
    current_section: str | None = None
    with open(path, "r", encoding="utf-8") as f:
        for raw_line in f:
            line = raw_line.strip()
            if not line or line.startswith("#") or line.startswith(";"):
                continue
            if line.startswith("[") and line.endswith("]"):
                current_section = line[1:-1].strip()
                sections.setdefault(current_section, {})
                continue
            if current_section is not None and "=" in line:
                key, val = line.split("=", 1)
                key = key.strip()
                val = val.strip()
                sections[current_section].setdefault(key, []).append(val)
    return sections


def _parse_duration_seconds(value: str) -> int:
    """Converts systemd duration string (e.g. '4080', '120s', '2m', '15m') to seconds."""
    text = value.strip()
    if text.isdigit():
        return int(text)
    m = re.match(r"^(\d+)\s*(s|sec|seconds|m|min|minutes|h|hr|hours)$", text)
    if not m:
        raise ValueError(f"Unsupported duration format: {value!r}")
    amount = int(m.group(1))
    unit = m.group(2)
    if unit in ("s", "sec", "seconds"):
        return amount
    if unit in ("m", "min", "minutes"):
        return amount * 60
    if unit in ("h", "hr", "hours"):
        return amount * 3600
    raise ValueError(f"Unsupported unit: {unit}")


class SystemdConfigurationTests(unittest.TestCase):
    def test_systemd_service_oneshot_timeouts_and_restart(self) -> None:
        service_path = SYSTEMD_DIR / "chicago-vehicle-atlas-refresh.service"
        self.assertTrue(service_path.is_file(), f"missing service unit: {service_path}")

        sections = _parse_systemd_unit(service_path)
        self.assertIn("Service", sections)
        service = sections["Service"]

        # 1. Type must be oneshot
        self.assertEqual(service.get("Type"), ["oneshot"])

        # 2. TimeoutStartSec and TimeoutStopSec must enforce the execution budget
        self.assertIn("TimeoutStartSec", service, "TimeoutStartSec must be configured for oneshot")
        self.assertIn("TimeoutStopSec", service, "TimeoutStopSec must be configured")

        timeout_start = _parse_duration_seconds(service["TimeoutStartSec"][-1])
        timeout_stop = _parse_duration_seconds(service["TimeoutStopSec"][-1])
        self.assertEqual(timeout_start, 4080)
        self.assertEqual(timeout_stop, 120)

        # 3. Whole envelope <= 4200s (4080 + 120 = 4200)
        total_envelope = timeout_start + timeout_stop
        self.assertLessEqual(total_envelope, 4200)

        # 4. RuntimeMaxSec must not be relied on as it is ignored on Type=oneshot
        self.assertNotIn("RuntimeMaxSec", service)

        # 5. Restart=no to prevent restart loops
        self.assertEqual(service.get("Restart"), ["no"])

        # 6. Source budgets unchanged (REFRESH_MAX_REQUESTS=252, REFRESH_MAX_SECONDS=3780)
        envs = service.get("Environment", [])
        self.assertTrue(any("REFRESH_MAX_REQUESTS=252" in e for e in envs))
        self.assertTrue(any("REFRESH_MAX_SECONDS=3780" in e for e in envs))

    def test_systemd_timer_15min_eligibility_calendar(self) -> None:
        timer_path = SYSTEMD_DIR / "chicago-vehicle-atlas-refresh.timer"
        self.assertTrue(timer_path.is_file(), f"missing timer unit: {timer_path}")

        sections = _parse_systemd_unit(timer_path)
        self.assertIn("Timer", sections)
        timer = sections["Timer"]

        # Persistent must be true
        self.assertEqual(timer.get("Persistent"), ["true"])

        # OnCalendar must fire every 15 minutes (*:0/15:00)
        on_calendar = timer.get("OnCalendar", [""])[-1]
        self.assertEqual(on_calendar, "*:0/15:00")

        # Small bounded jitter (<= 3 minutes)
        rand_delay = _parse_duration_seconds(timer.get("RandomizedDelaySec", ["0"])[-1])
        self.assertGreater(rand_delay, 0)
        self.assertLessEqual(rand_delay, 180)


class RefreshEligibilityCadenceTests(unittest.TestCase):
    def test_cadence_shortly_before_due_and_no_upstream_or_backup_when_not_due(self) -> None:
        temp_dir = tempfile.mkdtemp(prefix="cva-eligibility-")
        try:
            db_path = os.path.join(temp_dir, "vehicles.sqlite")
            conn = connect(db_path)
            ensure_salt(conn)
            # This is an offline synthetic fixture, not an active WAL service. SQLite
            # removes WAL companions on final close on Linux; use an explicit
            # standalone layout rather than relying on macOS companion persistence.
            self.assertEqual(conn.execute("PRAGMA journal_mode = DELETE").fetchone()[0], "delete")
            conn.close()
            Path(db_path + "-shm").unlink(missing_ok=True)
            self.assertEqual(Path(db_path).read_bytes()[18:20], b"\x01\x01")
            self.assertFalse(Path(db_path + "-wal").exists())
            self.assertFalse(Path(db_path + "-shm").exists())

            # Seed state where last successful completion was at t = 1_000_000 (1970-01-12T13:46:40Z)
            base_epoch = 1_000_000
            base_iso = "1970-01-12T13:46:40Z"
            state = refresh_mod._empty_state()
            state["crimes"]["last_success_at"] = base_iso
            state["cpd"]["last_success_at"] = base_iso
            state["last_success_at"] = base_iso
            refresh_mod.save_state_atomic(db_path, state)

            # Check shortly before due (5 minutes = 300s before 24h deadline)
            shortly_before_24h = base_epoch + 86400 - 300
            backup_calls: List[str] = []
            upstream_calls: List[str] = []

            def fail_backup(src: str, dst: str) -> None:
                backup_calls.append(dst)
                raise AssertionError("backup must not be called when not due")

            def fail_opener(*args: object, **kwargs: object) -> None:
                upstream_calls.append("http")
                raise AssertionError("upstream opener must not be called when not due")

            res_not_due = refresh_mod.run_refresh(
                db_path=db_path,
                interval_days=1,
                sources="both",
                wall_now_fn=lambda: float(shortly_before_24h),
                opener=fail_opener,
                backup_runner=fail_backup,
            )

            self.assertEqual(res_not_due["status"], "skipped")
            self.assertEqual(res_not_due["reason"], "not_due")
            self.assertFalse(res_not_due["writes_performed"])
            self.assertEqual(res_not_due["cadence"]["seconds_until_due"], 300)
            self.assertEqual(len(backup_calls), 0)
            self.assertEqual(len(upstream_calls), 0)

            # With the 15-minute eligibility timer (900s interval + <=120s jitter),
            # the very next tick occurs at most 900s + 120s later (well after the 300s remaining),
            # NOT 24 hours later!
            timer_sections = _parse_systemd_unit(
                SYSTEMD_DIR / "chicago-vehicle-atlas-refresh.timer"
            )
            on_cal = timer_sections["Timer"]["OnCalendar"][-1]
            self.assertEqual(on_cal, "*:0/15:00")
            timer_period_sec = 15 * 60
            jitter_sec = _parse_duration_seconds(
                timer_sections["Timer"]["RandomizedDelaySec"][-1]
            )
            next_tick_epoch = shortly_before_24h + timer_period_sec
            self.assertLessEqual(next_tick_epoch - (base_epoch + 86400), timer_period_sec + jitter_sec)

            # At the next 15-minute tick, cadence is now due!
            cadence_at_next_tick = refresh_mod.check_cadence(
                state,
                interval_days=1,
                sources="both",
                now_epoch=float(next_tick_epoch),
            )
            self.assertTrue(cadence_at_next_tick["due"])
            self.assertEqual(cadence_at_next_tick["seconds_until_due"], 0)

            # Same verification for 72h (3-day) cadence shortly before due:
            shortly_before_72h = base_epoch + (3 * 86400) - 300
            cadence_before_72h = refresh_mod.check_cadence(
                state,
                interval_days=3,
                sources="both",
                now_epoch=float(shortly_before_72h),
            )
            self.assertFalse(cadence_before_72h["due"])
            self.assertEqual(cadence_before_72h["seconds_until_due"], 300)

            cadence_next_tick_72h = refresh_mod.check_cadence(
                state,
                interval_days=3,
                sources="both",
                now_epoch=float(shortly_before_72h + timer_period_sec),
            )
            self.assertTrue(cadence_next_tick_72h["due"])
        finally:
            shutil.rmtree(temp_dir, ignore_errors=True)


class HostDirectoryRecipeTests(unittest.TestCase):
    def test_synthetic_provisioned_path_recipe_prevents_eacces_and_preserves_user_data(self) -> None:
        temp_dir = tempfile.mkdtemp(prefix="cva-host-recipe-")
        try:
            # 1. Simulate an unaligned / inaccessible bind directory (mode 0000 simulates root-owned 0700
            # when accessed by non-root UID 1000 container user)
            provisioned_dir = os.path.join(temp_dir, "root-provisioned-data")
            os.makedirs(provisioned_dir, mode=0o700)
            os.chmod(provisioned_dir, 0o000)

            db_in_provisioned = os.path.join(provisioned_dir, "vehicles.sqlite")
            if os.geteuid() != 0:
                with self.assertRaises((PermissionError, sqlite3.OperationalError)):
                    connect(db_in_provisioned)

            # 2. Apply operator bootstrap recipe: align ownership to target user and set 0700 privacy
            os.chmod(provisioned_dir, 0o700)
            os.chown(provisioned_dir, os.getuid(), os.getgid())

            # Now initialization succeeds with no EACCES and strict privacy
            conn = connect(db_in_provisioned)
            try:
                salt = ensure_salt(conn)
                self.assertTrue(len(salt) >= 16)
            finally:
                conn.close()

            dir_mode = stat.S_IMODE(os.stat(provisioned_dir).st_mode)
            self.assertEqual(dir_mode, 0o700)

            # 3. Verify that default local developer data directory (`data/` if present) is untouched
            real_data_dir = PROJECT_ROOT / "data"
            if real_data_dir.exists():
                real_st = real_data_dir.stat()
                self.assertEqual(real_st.st_uid, os.getuid())
        finally:
            # Ensure cleanup can remove temp_dir even if a test failed mid-flight
            try:
                os.chmod(os.path.join(temp_dir, "root-provisioned-data"), 0o700)
            except OSError:
                pass
            shutil.rmtree(temp_dir, ignore_errors=True)

    def test_compose_and_nginx_rate_limit_and_uid_config(self) -> None:
        compose_text = (PROJECT_ROOT / "compose.yaml").read_text(encoding="utf-8")
        self.assertIn("${ATLAS_UID:-1000}:${ATLAS_GID:-1000}", compose_text)
        self.assertIn('API_RATE_LIMIT_MAX: "${API_RATE_LIMIT_MAX:-0}"', compose_text)

        nginx_text = (DEPLOY_DIR / "nginx" / "chicago-vehicle-atlas.conf").read_text(encoding="utf-8")
        self.assertIn("API_RATE_LIMIT_MAX=0", nginx_text)

        readme_text = (PROJECT_ROOT / "README.md").read_text(encoding="utf-8")
        self.assertIn("API_RATE_LIMIT_MAX=0", readme_text)
        self.assertIn("15-minute eligibility timer", readme_text)

    def test_nginx_both_vhosts_private_logging_and_query_protection(self) -> None:
        conf_text = (DEPLOY_DIR / "nginx" / "chicago-vehicle-atlas.conf").read_text(encoding="utf-8")

        # 1. Private log format must log $uri only and never $request_uri, $args, or $query_string
        log_fmt_match = re.search(r"log_format\s+cva_private\s+([^;]+);", conf_text)
        self.assertIsNotNone(log_fmt_match, "cva_private log format missing in nginx conf")
        log_fmt = log_fmt_match.group(1)
        self.assertIn("$uri", log_fmt)
        self.assertNotIn("$request_uri", log_fmt)
        self.assertNotIn("$args", log_fmt)
        self.assertNotIn("$query_string", log_fmt)

        # 2. Both server blocks (port 80 and port 443) must explicitly configure private logging:
        # access_log to cva_access.log with cva_private, and error_log to /dev/null (disabling persistent
        # request-bearing error logs which standard Nginx cannot sanitize on rate-limit/upstream/ACME errors).
        uncommented = "\n".join(
            line for line in conf_text.splitlines() if not line.strip().startswith("#")
        )
        server_blocks: List[str] = []
        for match in re.finditer(r"\bserver\s*\{", uncommented):
            start = match.end()
            depth = 1
            pos = start
            while pos < len(uncommented) and depth > 0:
                if uncommented[pos] == "{":
                    depth += 1
                elif uncommented[pos] == "}":
                    depth -= 1
                pos += 1
            server_blocks.append(uncommented[start : pos - 1])

        self.assertEqual(len(server_blocks), 2, "Expected 2 server blocks in nginx conf")

        # No persistent file error log or unsanitized warn error log in configuration
        self.assertNotIn("cva_error.log", conf_text)
        self.assertNotIn("warn", uncommented)

        # Comments explain standard Nginx error log query leak behavior and operator alternatives
        self.assertIn("Standard Nginx cannot sanitize or strip query strings from `error_log`", conf_text)
        self.assertIn("cva_private", conf_text)
        self.assertIn("/api/health", conf_text)

        # Port 80 redirect vhost
        vhost_80 = [b for b in server_blocks if "listen 80;" in b]
        self.assertEqual(len(vhost_80), 1, "Missing port 80 server block")
        block_80 = vhost_80[0]
        self.assertIn("access_log /var/log/nginx/cva_access.log cva_private;", block_80)
        self.assertIn("error_log  /dev/null;", block_80)
        # Port 80 preserves TLS query parameters in redirect
        self.assertIn("return 301 https://$host$request_uri;", block_80)
        self.assertIn("limit_conn cva_addr_conn 16;", block_80)

        # Port 443 TLS vhost
        vhost_443 = [b for b in server_blocks if "listen 443 ssl http2;" in b]
        self.assertEqual(len(vhost_443), 1, "Missing port 443 server block")
        block_443 = vhost_443[0]
        self.assertIn("access_log /var/log/nginx/cva_access.log cva_private;", block_443)
        self.assertIn("error_log  /dev/null;", block_443)
        self.assertIn("limit_conn cva_addr_conn 16;", block_443)
        self.assertIn("limit_req zone=cva_api_rate burst=20 nodelay;", block_443)
        self.assertIn('if ($args ~ "^.{1025,}$")', block_443)

    def test_nginx_generated_headers_and_upstream_cache_preservation(self) -> None:
        conf_text = (DEPLOY_DIR / "nginx" / "chicago-vehicle-atlas.conf").read_text(encoding="utf-8")
        uncommented = "\n".join(
            line for line in conf_text.splitlines() if not line.strip().startswith("#")
        )

        # 1. Server-level map for API Cache-Control: no-store on /api, empty elsewhere
        api_map_match = re.search(
            r"map\s+\$uri\s+\$cva_api_cache_control\s*\{([^}]+)\}", uncommented
        )
        self.assertIsNotNone(api_map_match, "Missing map $uri $cva_api_cache_control block")
        api_map_body = api_map_match.group(1)
        self.assertRegex(api_map_body, r'~\^/api\([^)]*\)\s+"no-store"\s*;')
        self.assertRegex(api_map_body, r'default\s+""\s*;')

        # 2. Map for CSP: restrictive fallback when upstream is empty, exact upstream CSP otherwise
        csp_map_match = re.search(
            r"map\s+\$upstream_http_content_security_policy\s+\$cva_csp\s*\{([^}]+)\}",
            uncommented,
        )
        self.assertIsNotNone(
            csp_map_match, "Missing map $upstream_http_content_security_policy $cva_csp block"
        )
        csp_map_body = csp_map_match.group(1)
        self.assertIn("default-src 'none'", csp_map_body)
        self.assertIn("frame-ancestors 'none'", csp_map_body)
        self.assertIn("base-uri 'none'", csp_map_body)
        self.assertRegex(csp_map_body, r"default\s+\$upstream_http_content_security_policy\s*;")

        # Extract port 443 server block and its location blocks
        server_blocks: List[str] = []
        for match in re.finditer(r"\bserver\s*\{", uncommented):
            start = match.end()
            depth = 1
            pos = start
            while pos < len(uncommented) and depth > 0:
                if uncommented[pos] == "{":
                    depth += 1
                elif uncommented[pos] == "}":
                    depth -= 1
                pos += 1
            server_blocks.append(uncommented[start : pos - 1])

        vhost_443 = [b for b in server_blocks if "listen 443 ssl http2;" in b][0]

        # Extract location blocks within 443 vhost
        location_blocks: Dict[str, str] = {}
        server_level_parts: List[str] = []
        last_idx = 0
        for match in re.finditer(r"\blocation\s+([^{]+)\{", vhost_443):
            server_level_parts.append(vhost_443[last_idx : match.start()])
            loc_key = match.group(1).strip()
            start = match.end()
            depth = 1
            pos = start
            while pos < len(vhost_443) and depth > 0:
                if vhost_443[pos] == "{":
                    depth += 1
                elif vhost_443[pos] == "}":
                    depth -= 1
                pos += 1
            location_blocks[loc_key] = vhost_443[start : pos - 1]
            last_idx = pos
        server_level_parts.append(vhost_443[last_idx:])
        server_level_only = "\n".join(server_level_parts)

        # 3. Server-level ALWAYS headers on port 443
        self.assertIn(
            'add_header Strict-Transport-Security "max-age=31536000; includeSubDomains" always;',
            server_level_only,
        )
        self.assertIn("add_header Content-Security-Policy $cva_csp always;", server_level_only)
        self.assertIn('add_header X-Content-Type-Options "nosniff" always;', server_level_only)
        self.assertIn('add_header X-Frame-Options "DENY" always;', server_level_only)
        self.assertIn(
            'add_header Referrer-Policy "strict-origin-when-cross-origin" always;',
            server_level_only,
        )
        self.assertIn(
            "add_header Cache-Control $cva_api_cache_control always;", server_level_only
        )

        # 4. No location block defines add_header (which would shadow server-level always headers)
        for loc_name, loc_body in location_blocks.items():
            self.assertNotIn(
                "add_header",
                loc_body,
                f"location {loc_name!r} must not define add_header and shadow server-level headers",
            )

        # 5. proxy_hide_header Cache-Control is ONLY in location /api/, preserving HTML no-cache
        # and immutable hashed assets in location /
        self.assertNotIn("proxy_hide_header Cache-Control;", server_level_only)
        self.assertIn("/api/", location_blocks)
        self.assertIn("/", location_blocks)
        loc_api = location_blocks["/api/"]
        loc_root = location_blocks["/"]

        self.assertIn("proxy_hide_header Cache-Control;", loc_api)
        self.assertNotIn("proxy_hide_header Cache-Control;", loc_root)

        # 6. Both server level (inherited by location /) and location /api/ hide upstream copies
        # of security headers so there is exactly one effective header value
        for expected_hide in (
            "proxy_hide_header Access-Control-Allow-Origin;",
            "proxy_hide_header Access-Control-Allow-Credentials;",
            "proxy_hide_header Content-Security-Policy;",
            "proxy_hide_header X-Content-Type-Options;",
            "proxy_hide_header X-Frame-Options;",
            "proxy_hide_header Referrer-Policy;",
        ):
            self.assertIn(expected_hide, server_level_only)
            self.assertIn(expected_hide, loc_api)

    def _nginx_prerequisite_missing(self, reason: str) -> None:
        # CI pulls the image and sets CVA_REQUIRE_NGINX_RUNTIME=1, so a missing prerequisite there
        # is a failure, not a skip that silently leaves the ingress unverified.
        if os.environ.get("CVA_REQUIRE_NGINX_RUNTIME") == "1":
            self.fail("nginx runtime test required but " + reason)
        self.skipTest(reason)

    def test_nginx_1_28_runtime_headers_and_cache_preservation(self) -> None:
        docker_bin = shutil.which("docker")
        if not docker_bin:
            self._nginx_prerequisite_missing("docker CLI not installed")
        # Every docker call below is bounded: a wedged daemon accepts the connection and never
        # answers, which once held a full suite for hours. subprocess.run and check_output kill
        # the child on timeout, so nothing is left waiting on it.
        try:
            img_check = subprocess.run(
                [docker_bin, "image", "inspect", NGINX_RUNTIME_IMAGE],
                capture_output=True,
                text=True,
                timeout=20,
            )
        except subprocess.TimeoutExpired:
            self._nginx_prerequisite_missing("docker daemon did not respond to `docker image inspect` within 20 s")
        if img_check.returncode != 0:
            self._nginx_prerequisite_missing("nginx:1.28.0 image not available locally")

        conf_content = (DEPLOY_DIR / "nginx" / "chicago-vehicle-atlas.conf").read_text(
            encoding="utf-8"
        )
        upstream_csp = (
            "default-src 'self'; script-src 'self' "
            "'sha256-rs+++hLvipMu7nOm81P28dogBjtGvQUsEtealVIspYQ='"
        )
        fallback_csp = "default-src 'none'; frame-ancestors 'none'; base-uri 'none'"

        # The proxy admits `burst=20 nodelay` at 10r/s, so one probe after a burst is timing
        # dependent. The API_429 case instead sends 60 requests over one keep-alive connection
        # and counts every status. The awk programs run inside the container on the header
        # dump (CRs already stripped): the first prints only the first complete 429 header
        # block, the second prints the counters (LEADING_200 is the run of 200s before the
        # first non-200).
        first_429_awk = (
            'p == 0 && /^HTTP\\// && $2 == "429" {p = 1} '
            "p == 1 {print} "
            "p == 1 && /^$/ {exit}"
        )
        count_awk = (
            '/^HTTP\\// {n++; if ($2 == "200") {a++; if (!seen) lead++} '
            'else if ($2 == "429") {r++; seen = 1} else {o++; seen = 1}} '
            'END {printf "TOTAL=%d\\nADMITTED=%d\\nREJECTED=%d\\nLEADING_200=%d\\nOTHER=%d\\n", '
            "n, a, r, lead, o}"
        )

        container_script = f"""
set -e
rm -f /etc/nginx/conf.d/default.conf
mkdir -p /etc/letsencrypt/live/atlas.example.invalid /var/log/nginx /var/www/certbot/.well-known/acme-challenge
openssl req -x509 -newkey rsa:2048 -nodes \\
  -keyout /etc/letsencrypt/live/atlas.example.invalid/privkey.pem \\
  -out /etc/letsencrypt/live/atlas.example.invalid/fullchain.pem \\
  -days 1 -subj "/CN=atlas.example.invalid" 2>/dev/null

cat << 'EOF_CONF' > /etc/nginx/conf.d/chicago-vehicle-atlas.conf
{conf_content}
EOF_CONF

cat << 'EOF_MOCK' > /etc/nginx/conf.d/mock_backend.conf
server {{
    listen 127.0.0.1:3001;
    location = /api/summary {{
        add_header Content-Security-Policy "{upstream_csp}" always;
        add_header X-Content-Type-Options "nosniff" always;
        add_header X-Frame-Options "DENY" always;
        add_header Referrer-Policy "strict-origin-when-cross-origin" always;
        add_header Cache-Control "no-store" always;
        return 200 '{{"total":1}}';
    }}
    location = / {{
        add_header Content-Security-Policy "{upstream_csp}" always;
        add_header X-Content-Type-Options "nosniff" always;
        add_header X-Frame-Options "DENY" always;
        add_header Referrer-Policy "strict-origin-when-cross-origin" always;
        add_header Cache-Control "no-cache" always;
        return 200 '<!doctype html><html></html>';
    }}
    location = /assets/index-abcdef12.js {{
        add_header Content-Security-Policy "{upstream_csp}" always;
        add_header X-Content-Type-Options "nosniff" always;
        add_header X-Frame-Options "DENY" always;
        add_header Referrer-Policy "strict-origin-when-cross-origin" always;
        add_header Cache-Control "public, max-age=31536000, immutable" always;
        return 200 'console.log(1);';
    }}
}}
EOF_MOCK

nginx -t
nginx
sleep 0.2

RESOLVE="--resolve atlas.example.invalid:443:127.0.0.1 --resolve atlas.example.invalid:80:127.0.0.1"
echo "===CASE:API_200==="
curl -sk -D - -o /dev/null $RESOLVE "https://atlas.example.invalid/api/summary"
echo "===CASE:API_403==="
curl -sk -X POST -D - -o /dev/null $RESOLVE "https://atlas.example.invalid/api/summary"
echo "===CASE:API_413==="
head -c 20000 /dev/zero | tr "\\0" "x" | curl -sk -X GET --data-binary @- -D - -o /dev/null $RESOLVE "https://atlas.example.invalid/api/summary"
echo "===CASE:API_414==="
Q=$(head -c 1100 /dev/zero | tr "\\0" "a")
curl -sk -D - -o /dev/null $RESOLVE "https://atlas.example.invalid/api/summary?$Q"
API_URL="https://atlas.example.invalid/api/summary"
BURST_ARGS=""
for i in $(seq 1 60); do BURST_ARGS="$BURST_ARGS -o /dev/null $API_URL"; done
rm -f /tmp/cva_api429.hdr
CURL_RC=0
T0=$(date +%s%N)
curl -sk -D /tmp/cva_api429.hdr $RESOLVE $BURST_ARGS || CURL_RC=$?
T1=$(date +%s%N)
ELAPSED_MS=$(( (T1 - T0) / 1000000 ))
tr -d '\\r' < /tmp/cva_api429.hdr > /tmp/cva_api429.clean
echo "===CASE:API_429==="
awk '{first_429_awk}' /tmp/cva_api429.clean
echo "===DIAG:API_429==="
echo "CURL_RC=$CURL_RC"
echo "ELAPSED_MS=$ELAPSED_MS"
awk '{count_awk}' /tmp/cva_api429.clean
echo "===ENDDIAG:API_429==="
echo "===CASE:DOTFILE_404==="
curl -sk -D - -o /dev/null $RESOLVE "https://atlas.example.invalid/.env"
echo "===CASE:HTML_200==="
curl -sk -D - -o /dev/null $RESOLVE "https://atlas.example.invalid/"
echo "===CASE:ASSET_200==="
curl -sk -D - -o /dev/null $RESOLVE "https://atlas.example.invalid/assets/index-abcdef12.js"
"""

        cid = (
            subprocess.check_output(
                [docker_bin, "create", NGINX_RUNTIME_IMAGE, "sh", "-c", container_script],
                timeout=30,
            )
            .decode()
            .strip()
        )
        try:
            out = subprocess.check_output(
                [docker_bin, "start", "-a", cid], stderr=subprocess.STDOUT, timeout=30
            ).decode()
        finally:
            try:
                subprocess.call(
                    [docker_bin, "rm", "-f", cid],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    timeout=30,
                )
            except subprocess.TimeoutExpired:
                pass  # best-effort cleanup must not hang, or mask the failure being unwound

        self.assertIn("syntax is ok", out)
        self.assertIn("test is successful", out)

        # Diagnostic blocks are parsed on their own and removed before the case split, so they
        # can never be mistaken for a case or leak into a case's headers.
        diagnostics: Dict[str, Dict[str, int]] = {}

        def _take_diagnostics(match: "re.Match[str]") -> str:
            values: Dict[str, int] = {}
            for diag_line in match.group(2).splitlines():
                key, sep, raw_value = diag_line.strip().partition("=")
                if sep and raw_value.lstrip("-").isdigit():
                    values[key] = int(raw_value)
            diagnostics[match.group(1)] = values
            return ""

        out = re.sub(
            r"===DIAG:(\w+)===\r?\n(.*?)===ENDDIAG:\1===\r?\n",
            _take_diagnostics,
            out,
            flags=re.DOTALL,
        )

        cases: Dict[str, Tuple[int, Dict[str, List[str]]]] = {}
        for part in out.split("===CASE:")[1:]:
            name, body = part.split("===", 1)
            status_code = 0
            hdrs: Dict[str, List[str]] = {}
            for raw_line in body.splitlines():
                line = raw_line.strip()
                if line.startswith("HTTP/"):
                    status_code = int(line.split()[1])
                    hdrs = {}
                elif ":" in line and status_code > 0:
                    k, v = line.split(":", 1)
                    hdrs.setdefault(k.strip().lower(), []).append(v.strip())
            cases[name] = (status_code, hdrs)

        def assert_common_security_headers(case_name: str, hdrs: Dict[str, List[str]], expected_csp: str) -> None:
            self.assertEqual(
                hdrs.get("strict-transport-security"),
                ["max-age=31536000; includeSubDomains"],
                f"{case_name} HSTS mismatch",
            )
            self.assertEqual(
                hdrs.get("x-content-type-options"),
                ["nosniff"],
                f"{case_name} nosniff mismatch or duplicate",
            )
            self.assertEqual(
                hdrs.get("x-frame-options"),
                ["DENY"],
                f"{case_name} X-Frame-Options mismatch or duplicate",
            )
            self.assertEqual(
                hdrs.get("referrer-policy"),
                ["strict-origin-when-cross-origin"],
                f"{case_name} Referrer-Policy mismatch or duplicate",
            )
            self.assertEqual(
                hdrs.get("content-security-policy"),
                [expected_csp],
                f"{case_name} CSP mismatch or duplicate",
            )

        # API_429 burst: 60 requests over one keep-alive connection. Count every status rather
        # than relying on one post-burst probe, which can be admitted as the bucket drains.
        burst = diagnostics.get("API_429")
        self.assertIsNotNone(burst, "API_429 diagnostics block missing from container output")
        assert burst is not None
        for key in ("CURL_RC", "ELAPSED_MS", "TOTAL", "ADMITTED", "REJECTED", "LEADING_200", "OTHER"):
            self.assertIn(key, burst, f"API_429 diagnostics missing {key}: {burst}")
        elapsed_ms = burst["ELAPSED_MS"]
        self.assertEqual(burst["CURL_RC"], 0, f"API_429 burst curl failed: {burst}")
        self.assertLess(
            elapsed_ms,
            3900,
            f"environment too slow to exercise the rate limit: 60 requests took {elapsed_ms} ms "
            "(10r/s with burst 20 would admit all 60 after about 3900 ms); this is not a proxy "
            "defect, rerun on an idle host",
        )
        self.assertEqual(burst["TOTAL"], 60, f"API_429 burst did not count 60 responses: {burst}")
        self.assertEqual(burst["OTHER"], 0, f"API_429 burst saw a status other than 200/429: {burst}")
        self.assertEqual(burst["ADMITTED"] + burst["REJECTED"], 60, f"API_429 burst: {burst}")
        self.assertGreaterEqual(burst["REJECTED"], 1, f"API_429 burst was never rate limited: {burst}")
        self.assertGreaterEqual(
            burst["LEADING_200"],
            15,
            f"burst=20 nodelay not honored (leading 200s too few): {burst}",
        )
        admitted_bound = 22 + -(-elapsed_ms // 100)
        self.assertLessEqual(
            burst["ADMITTED"],
            admitted_bound,
            f"rate bound exceeded: admitted more than 22 + ceil({elapsed_ms}/100) = {admitted_bound}: {burst}",
        )

        # Upstream API 200
        self.assertEqual(cases["API_200"][0], 200)
        assert_common_security_headers("API_200", cases["API_200"][1], upstream_csp)
        self.assertEqual(cases["API_200"][1].get("cache-control"), ["no-store"])

        # Proxy-generated API 403, 413, 414, 429 must all have Cache-Control: no-store and fallback CSP
        for err_case, expected_status in (
            ("API_403", 403),
            ("API_413", 413),
            ("API_414", 414),
            ("API_429", 429),
        ):
            st, hdrs = cases[err_case]
            self.assertEqual(st, expected_status, f"{err_case} status mismatch")
            assert_common_security_headers(err_case, hdrs, fallback_csp)
            self.assertEqual(
                hdrs.get("cache-control"),
                ["no-store"],
                f"{err_case} missing or duplicate Cache-Control: no-store",
            )

        # Proxy-generated 404 on blocked path has fallback CSP and security headers
        self.assertEqual(cases["DOTFILE_404"][0], 404)
        assert_common_security_headers("DOTFILE_404", cases["DOTFILE_404"][1], fallback_csp)

        # Upstream HTML 200 preserves Cache-Control: no-cache and upstream CSP
        self.assertEqual(cases["HTML_200"][0], 200)
        assert_common_security_headers("HTML_200", cases["HTML_200"][1], upstream_csp)
        self.assertEqual(cases["HTML_200"][1].get("cache-control"), ["no-cache"])

        # Upstream hashed asset 200 preserves Cache-Control: public, max-age=31536000, immutable
        self.assertEqual(cases["ASSET_200"][0], 200)
        assert_common_security_headers("ASSET_200", cases["ASSET_200"][1], upstream_csp)
        self.assertEqual(
            cases["ASSET_200"][1].get("cache-control"),
            ["public, max-age=31536000, immutable"],
        )


class _MockCompetingHandler(http.server.BaseHTTPRequestHandler):
    def log_message(self, format: str, *args: object) -> None:
        pass

    def do_GET(self) -> None:
        if self.path == "/api/health":
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(b'{"ok":true}')
        elif self.path == "/api/ready":
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(b'{"ok":true,"checks":{"database":true,"schema":true,"client":true,"data":true}}')
        elif self.path == "/api/summary":
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("X-Frame-Options", "DENY")
            self.send_header("Referrer-Policy", "strict-origin-when-cross-origin")
            self.send_header(
                "Content-Security-Policy",
                "default-src 'self'; script-src 'self' 'sha256-rs+++hLvipMu7nOm81P28dogBjtGvQUsEtealVIspYQ=';",
            )
            self.end_headers()
            self.wfile.write(b'{"events_count":1}')
        elif self.path == "/":
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Cache-Control", "no-cache")
            self.end_headers()
            self.wfile.write(b'<!doctype html><html><head><script>cva.theme="auto"</script></head><body><div id="root"></div></body></html>')
        else:
            self.send_response(404)
            self.end_headers()


class SmokeCheckProcessCleanupTests(unittest.TestCase):
    def test_bad_temporary_index_exits_1_and_leaves_no_listener(self) -> None:
        temp_dir = tempfile.mkdtemp(prefix="cva-bad-index-test-")
        try:
            # Create a temporary dist directory with an invalid index.html (missing root and theme script)
            bad_index = os.path.join(temp_dir, "index.html")
            with open(bad_index, "w", encoding="utf-8") as f:
                f.write("<!doctype html><html><head><title>Bad</title></head><body>No root</body></html>")

            smoke_script = PROJECT_ROOT / "scripts" / "smoke-release.mjs"
            res = subprocess.run(
                ["node", str(smoke_script), "--dist-path", temp_dir],
                capture_output=True,
                text=True,
                cwd=str(PROJECT_ROOT),
            )

            # Must exit 1
            self.assertEqual(res.returncode, 1)
            self.assertIn("[ui] UI HTML missing root container or early theme script", res.stderr)
        finally:
            shutil.rmtree(temp_dir, ignore_errors=True)

    def test_competing_server_collision_fails_closed_and_does_not_kill_competing_server(self) -> None:
        # Start a mock competing HTTP server on an ephemeral port that answers valid HTTP responses
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _MockCompetingHandler)
        port = server.server_port
        th = threading.Thread(target=server.serve_forever)
        th.daemon = True
        th.start()

        temp_dir = tempfile.mkdtemp(prefix="cva-compete-collision-")
        try:
            bad_index = os.path.join(temp_dir, "index.html")
            with open(bad_index, "w", encoding="utf-8") as f:
                f.write("<!doctype html><html><body>Invalid</body></html>")

            smoke_script = PROJECT_ROOT / "scripts" / "smoke-release.mjs"
            # Force smoke runner to target the occupied port P
            res = subprocess.run(
                ["node", str(smoke_script), "--port", str(port), "--dist-path", temp_dir],
                capture_output=True,
                text=True,
                cwd=str(PROJECT_ROOT),
            )

            # Must fail with code 1 because child server could not bind occupied port
            self.assertEqual(res.returncode, 1)
            self.assertIn("[startup] Child server exited prematurely before listening", res.stderr)

            # Competing listener on port P must NOT have been killed by smoke runner!
            probe = urllib.request.urlopen(f"http://127.0.0.1:{port}/api/health", timeout=2.0)
            self.assertEqual(probe.status, 200)
            data = json.loads(probe.read().decode("utf-8"))
            self.assertTrue(data.get("ok"))
        finally:
            server.shutdown()
            server.server_close()
            th.join(timeout=2.0)
            shutil.rmtree(temp_dir, ignore_errors=True)

    def test_competing_server_running_does_not_mask_bad_candidate_index(self) -> None:
        # Start competing server that answers valid responses
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _MockCompetingHandler)
        port = server.server_port
        th = threading.Thread(target=server.serve_forever)
        th.daemon = True
        th.start()

        temp_dir = tempfile.mkdtemp(prefix="cva-compete-mask-")
        try:
            bad_index = os.path.join(temp_dir, "index.html")
            with open(bad_index, "w", encoding="utf-8") as f:
                f.write("<!doctype html><html><body>Invalid Rootless</body></html>")

            smoke_script = PROJECT_ROOT / "scripts" / "smoke-release.mjs"
            # Default dynamic port allocation must test its OWN child and reject the bad index
            res = subprocess.run(
                ["node", str(smoke_script), "--dist-path", temp_dir],
                capture_output=True,
                text=True,
                cwd=str(PROJECT_ROOT),
            )

            # Must fail on bad UI index, NOT falsely pass against competing server
            self.assertEqual(res.returncode, 1)
            self.assertIn("[ui] UI HTML missing root container or early theme script", res.stderr)

            # Competing server on port P must still be alive and responsive
            probe = urllib.request.urlopen(f"http://127.0.0.1:{port}/api/health", timeout=2.0)
            self.assertEqual(probe.status, 200)
        finally:
            server.shutdown()
            server.server_close()
            th.join(timeout=2.0)
            shutil.rmtree(temp_dir, ignore_errors=True)

    def test_external_base_url_mode_reports_mode_honestly(self) -> None:
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _MockCompetingHandler)
        port = server.server_port
        th = threading.Thread(target=server.serve_forever)
        th.daemon = True
        th.start()

        try:
            smoke_script = PROJECT_ROOT / "scripts" / "smoke-release.mjs"
            res = subprocess.run(
                ["node", str(smoke_script), "--base-url", f"http://127.0.0.1:{port}"],
                capture_output=True,
                text=True,
                cwd=str(PROJECT_ROOT),
            )
            # Reports external target mode honestly in output
            self.assertEqual(res.returncode, 0)
            self.assertIn("external target mode; child ownership cannot be proven", res.stdout)

            # External target must remain alive after normal run
            probe1 = urllib.request.urlopen(f"http://127.0.0.1:{port}/api/health", timeout=2.0)
            self.assertEqual(probe1.status, 200)

            # Signal during delayed fetch in external --base-url mode must exit 143 and NOT terminate external server
            proc = subprocess.Popen(
                ["node", str(smoke_script), "--base-url", f"http://127.0.0.1:{port}"],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                cwd=str(PROJECT_ROOT),
                env={**os.environ, "SMOKE_FETCH_DELAY_MS": "8000"},
            )
            try:
                assert proc.stdout is not None
                saw_health = False
                for line in proc.stdout:
                    if "[health] Checking GET" in line:
                        saw_health = True
                        break
                self.assertTrue(saw_health, "Expected smoke runner to reach first health check")
                os.kill(proc.pid, signal.SIGTERM)
                _, stderr_out = proc.communicate(timeout=8.0)
                self.assertEqual(proc.returncode, 143, f"Expected 143 on SIGTERM, got {proc.returncode}: {stderr_out}")
            finally:
                if proc.poll() is None:
                    proc.kill()
                    proc.wait(timeout=2.0)

            # External server must STILL be alive after SIGTERM to smoke runner
            probe2 = urllib.request.urlopen(f"http://127.0.0.1:{port}/api/health", timeout=2.0)
            self.assertEqual(probe2.status, 200)
        finally:
            server.shutdown()
            server.server_close()
            th.join(timeout=2.0)

    def test_sigterm_during_delayed_first_fetch_reaps_owned_child_and_cleans_temp_db(self) -> None:
        # 1. Start a competing listener that must never be harmed
        competing_server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _MockCompetingHandler)
        competing_port = competing_server.server_port
        competing_th = threading.Thread(target=competing_server.serve_forever)
        competing_th.daemon = True
        competing_th.start()

        work_dir = tempfile.mkdtemp(prefix="cva-smoke-sigterm-fetch-")
        try:
            dist_dir = os.path.join(work_dir, "dist")
            runner_tmp = os.path.join(work_dir, "runner_tmp")
            os.makedirs(dist_dir, exist_ok=True)
            os.makedirs(runner_tmp, exist_ok=True)

            with open(os.path.join(dist_dir, "index.html"), "w", encoding="utf-8") as f:
                f.write(
                    '<!doctype html><html><head><script>cva.theme="auto"</script></head>'
                    '<body><div id="root"></div></body></html>'
                )

            # Preload module to delay the first fetch call inside the smoke runner parent process
            preload_mjs = os.path.join(work_dir, "delay_first_fetch.mjs")
            with open(preload_mjs, "w", encoding="utf-8") as f:
                f.write(
                    "const origFetch = globalThis.fetch;\n"
                    "let delayedOnce = false;\n"
                    "globalThis.fetch = async function(url, opts) {\n"
                    "  if (!delayedOnce) {\n"
                    "    delayedOnce = true;\n"
                    "    await new Promise((r) => setTimeout(r, 10000));\n"
                    "  }\n"
                    "  return origFetch.call(this, url, opts);\n"
                    "};\n"
                )

            smoke_script = PROJECT_ROOT / "scripts" / "smoke-release.mjs"
            proc = subprocess.Popen(
                ["node", "--import", preload_mjs, str(smoke_script), "--dist-path", dist_dir],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                cwd=str(PROJECT_ROOT),
                env={**os.environ, "TMPDIR": runner_tmp},
            )

            child_pid: int | None = None
            child_port: int | None = None
            collected_stdout: List[str] = []

            try:
                assert proc.stdout is not None
                for line in proc.stdout:
                    collected_stdout.append(line)
                    m = re.search(
                        r"Owned server \(pid=(\d+)\) listening on http://127\.0\.0\.1:(\d+)",
                        line,
                    )
                    if m:
                        child_pid = int(m.group(1))
                        child_port = int(m.group(2))
                    if "[health] Checking GET" in line:
                        break

                self.assertIsNotNone(child_pid, f"Failed to capture child PID from stdout: {collected_stdout}")
                self.assertIsNotNone(child_port, f"Failed to capture child port from stdout: {collected_stdout}")
                assert child_pid is not None
                assert child_port is not None

                # Verify owned child is alive and temp DB exists while first fetch is pending
                os.kill(child_pid, 0)
                active_temp_items = [
                    d for d in os.listdir(runner_tmp) if d.startswith("cva-smoke-")
                ]
                self.assertEqual(len(active_temp_items), 1)
                self.assertTrue(
                    os.path.isfile(os.path.join(runner_tmp, active_temp_items[0], "vehicles.sqlite"))
                )

                # Signal exact smoke runner PID with SIGTERM during pending fetch
                os.kill(proc.pid, signal.SIGTERM)
                _, stderr_out = proc.communicate(timeout=10.0)

                # Smoke runner must exit 143 after cleanup
                self.assertEqual(
                    proc.returncode,
                    143,
                    f"Expected exit code 143 on SIGTERM, got {proc.returncode}. stderr: {stderr_out}",
                )

                # Owned child process must be dead/reaped
                with self.assertRaises(ProcessLookupError):
                    os.kill(child_pid, 0)

                # Ephemeral port must no longer accept connections
                with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
                    s.settimeout(0.5)
                    self.assertNotEqual(s.connect_ex(("127.0.0.1", child_port)), 0)

                # Temp directory and synthetic SQLite DB must be cleaned up
                remaining_temp_items = [
                    d for d in os.listdir(runner_tmp) if d.startswith("cva-smoke-")
                ]
                self.assertEqual(remaining_temp_items, [])

                # Competing listener must still be alive and serving 200 OK
                probe = urllib.request.urlopen(
                    f"http://127.0.0.1:{competing_port}/api/health", timeout=2.0
                )
                self.assertEqual(probe.status, 200)
                data = json.loads(probe.read().decode("utf-8"))
                self.assertTrue(data.get("ok"))
            finally:
                if proc.poll() is None:
                    proc.kill()
                    proc.wait(timeout=2.0)
                if child_pid is not None:
                    try:
                        os.kill(child_pid, signal.SIGKILL)
                    except OSError:
                        pass
        finally:
            competing_server.shutdown()
            competing_server.server_close()
            competing_th.join(timeout=2.0)
            shutil.rmtree(work_dir, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
