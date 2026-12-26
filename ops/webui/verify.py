#!/usr/bin/env python3
"""Credential-safe production smoke checks, on the frontend or using private retrieved credentials."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import time
from urllib.parse import urlencode

SERVICES = {'socio-evo': 20131}


def wait_for_gateway(service: str) -> None:
    for _ in range(50):
        result = subprocess.run([
            'curl', '-s', '--max-time', '1', '--unix-socket', f'/run/webui-{service}/auth.sock',
            '-H', 'X-Original-Method: GET', '-o', '/dev/null', '-w', '%{http_code}',
            'http://auth/_auth/check',
        ], capture_output=True, text=True)
        if result.returncode == 0 and result.stdout == '401':
            return
        time.sleep(0.1)
    raise RuntimeError(f'{service}: authentication socket did not become ready')


class Client:
    def __init__(self, service: str, work: Path, public_ip: str, local: bool,
                 ca: Path, credentials_dir: Path):
        self.service, self.work = service, work
        self.credentials_dir = credentials_dir
        self.origin = f'https://{public_ip}:{SERVICES[service]}'
        self.jar = work / 'cookies.txt'
        self.base = ['curl', '-sS', '--max-time', '15', '--cacert', str(ca)]
        if local:
            self.base += ['--resolve', f'{public_ip}:{SERVICES[service]}:127.0.0.1']

    def request(self, path: str, *, method: str = 'GET', form: dict | None = None,
                headers: dict[str, str] | None = None, jar: Path | None = None) -> tuple[int, str, str]:
        head, body = self.work / 'headers.txt', self.work / 'body.txt'
        custom = self.work / 'request-headers.txt'
        custom.write_text(''.join(f'{name}: {value}\n' for name, value in (headers or {}).items()))
        custom.chmod(0o600)
        args = self.base + ['--cookie', str(jar or self.jar), '--cookie-jar', str(self.jar),
                            '-X', method, '-D', str(head), '-o', str(body), '-w', '%{http_code}']
        if headers:
            args += ['--header', '@' + str(custom)]
        payload = None
        if form is not None:
            payload = urlencode(form)
            args += ['--data-binary', '@-', '-H', 'Content-Type: application/x-www-form-urlencoded']
        result = subprocess.run(args + [self.origin + path], input=payload, text=True,
                                capture_output=True, check=True)
        return int(result.stdout), body.read_text(), head.read_text()

    def expect(self, expected: int, path: str, **kwargs) -> tuple[str, str]:
        status, body, headers = self.request(path, **kwargs)
        if status != expected:
            raise RuntimeError(f'{self.service}: {kwargs.get("method", "GET")} {path}: expected {expected}, got {status}')
        if 'cache-control: no-store' not in headers.lower():
            raise RuntimeError(f'{self.service}: response must be no-store')
        return body, headers

    def login(self) -> None:
        self.expect(401, '/')
        self.expect(404, '/_auth/check')
        self.expect(303, '/', headers={'Accept': 'text/html'})
        body, _ = self.expect(200, '/_auth/login')
        match = re.search(r'name="csrf" value="([^"]+)"', body)
        if match is None:
            raise RuntimeError('missing login CSRF form')
        credential_path = self.credentials_dir / f'{self.service}.json'
        info = credential_path.stat()
        if info.st_uid != os.geteuid() or info.st_mode & 0o077:
            raise RuntimeError('credentials must be owned by the caller with private permissions')
        credential = json.loads(credential_path.read_text())
        form = {'csrf': match[1], 'username': credential['username'], 'password': credential['password']}
        _, headers = self.expect(303, '/_auth/login', method='POST', form=form,
                                 headers={'Origin': self.origin})
        cookie = next((line for line in headers.splitlines() if line.lower().startswith('set-cookie: __host-')
                       and f'__Host-{self.service}_session=' in line), '')
        if not all(word in cookie for word in ('Secure', 'HttpOnly', 'SameSite=Lax', 'Path=/', 'Max-Age=2592000')):
            raise RuntimeError(f'{self.service}: invalid 30-day host cookie attributes')
        if 'Domain=' in cookie:
            raise RuntimeError('host cookie must not declare a Domain')
        self.expect(200, '/')

    def check_data(self) -> int:
        """The format of the deployed bundle. Which format, and how the page lays out its files, is
        the publisher's business: page and data are pushed together, and the page itself refuses a
        bundle of another format."""
        body, _ = self.expect(200, '/data/index.json')
        index = json.loads(body)
        if not isinstance(index, dict) or type(index.get('format')) is not int:
            raise RuntimeError(f'{self.service}: /data/index.json is not an object with an integer format')
        self.expect(404, '/.env')
        # No state-changing endpoint is invoked. Conflicting metadata must not bypass Origin.
        wrong = self.origin.rsplit(':', 1)[0] + f':{SERVICES[self.service] + 1}'
        for headers in ({}, {'Origin': wrong}, {'Origin': wrong, 'X-Original-Method': 'GET',
                                                'X-Original-Origin': self.origin}):
            self.expect(403, '/index.html', method='POST', headers=headers)
        self.expect(405, '/index.html', method='POST', headers={'Origin': self.origin})
        return index['format']

    def logout(self) -> None:
        old = self.work / 'previous-cookies.txt'
        shutil.copyfile(self.jar, old)
        old.chmod(0o600)
        body, _ = self.expect(200, '/_auth/logout')
        match = re.search(r'name="csrf" value="([^"]+)"', body)
        if match is None:
            raise RuntimeError('missing logout confirmation form')
        self.expect(303, '/_auth/logout', method='POST', form={'csrf': match[1]}, headers={'Origin': self.origin})
        self.expect(401, '/', jar=old)


def verify(services: list[str], public_ip: str, local: bool, restart: bool,
           ca: Path, credentials_dir: Path) -> None:
    with tempfile.TemporaryDirectory(prefix='webui-check-') as name:
        work = Path(name)
        clients = {}
        for service in services:
            directory = work / service
            directory.mkdir(mode=0o700)
            client = clients[service] = Client(service, directory, public_ip, local, ca, credentials_dir)
            client.login()
            bundle_format = client.check_data()
            if restart:
                subprocess.run(['systemctl', 'restart', f'webui-auth@{service}.service'], check=True)
                # A stale socket pathname does not prove readiness after restart.
                wait_for_gateway(service)
                client.expect(200, '/')
            print(f'{service}: verified TLS, anonymous denial, login/cookie, static/data '
                  f'(bundle format {bundle_format}), exact-port Origin' +
                  (', restart persistence' if restart else ''))
        for client in clients.values():
            client.logout()
        print('logout: server-side revocation verified')


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--service', choices=SERVICES)
    parser.add_argument('--public-ip', default='8.133.175.124')
    parser.add_argument('--local', action='store_true', help='resolve the real TLS origin to loopback')
    parser.add_argument('--restart', action='store_true', help='verify issued cookies survive auth restart')
    parser.add_argument('--ca', type=Path, default=Path('/etc/webui/tls/ca.crt'))
    parser.add_argument('--credentials-dir', type=Path, default=Path('/etc/webui/credentials'),
                        help='private retrieved credential directory for an external verification')
    args = parser.parse_args()
    if args.restart and os.geteuid() != 0:
        parser.error('root on the frontend is required for --restart')
    os.umask(0o077)
    try:
        verify([args.service] if args.service else list(SERVICES), args.public_ip, args.local, args.restart,
               args.ca, args.credentials_dir)
    except RuntimeError as exc:
        parser.exit(1, f'WebUI verification failed: {exc}\n')
    except FileNotFoundError as exc:
        parser.exit(1, f'WebUI verification failed: missing {exc.filename}\n')
    except (OSError, ValueError, subprocess.CalledProcessError):
        parser.exit(1, 'WebUI verification failed; check TLS, auth services, and protected configuration (no secrets printed).\n')


if __name__ == '__main__':
    main()
