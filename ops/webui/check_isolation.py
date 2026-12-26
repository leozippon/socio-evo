#!/usr/bin/env python3
"""Reproduce host UID/address and file boundaries without reading any private contents, and check
that the host holds nothing of a service this kit does not deploy."""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
import subprocess
import sys

from verify import SERVICES

USERS = ('admin', 'nobody', *SERVICES)
PORTS = (*SERVICES.values(), 8080, 8090)
KIT = {f'/etc/webui/{name}' for name in ('credentials', 'nginx', 'tls', 'firewall.nft',
                                         'nginx-common.conf', 'nginx-security.conf')}


def check_no_other_service() -> None:
    def output(*args: str) -> str:
        return subprocess.check_output(args, text=True)

    held = [str(path) for pattern in ('etc/webui/*', 'etc/webui/nginx/*', 'etc/webui/credentials/*.json',
                                      'var/lib/webui/*', 'run/webui-*', 'etc/nginx/sites-enabled/*')
            for path in Path('/').glob(pattern)]
    units = output('systemctl', 'list-units', '--all', '--plain', '--no-legend', 'webui-auth@*')
    held += [line.split()[0] for line in units.splitlines()]
    # What is not the kit's own is named after its service: SERVICE, SERVICE.json, webui-SERVICE,
    # webui-auth@SERVICE.service.
    found = [entry for entry in held if entry not in KIT and
             re.sub(r'^webui-(auth@)?|\.(json|service)$', '', Path(entry).name) not in SERVICES]
    listening = re.findall(r':(\d+) .*"nginx"', output('ss', '-Hltnp'))
    admitted = re.findall(r'tcp dport (\{.*?\}|\S+) .*"webui-public"',
                          output('nft', 'list', 'chain', 'inet', 'filter', 'input'))
    for what, text in (('nginx listens on', listening), ('webui-public admits', admitted)):
        ports = {int(port) for port in re.findall(r'\d+', ' '.join(text))}
        if ports != set(SERVICES.values()):
            found.append(f'{what} {sorted(ports)}')
    if found:
        raise RuntimeError(f'the host does not match the services deployed here ({", ".join(SERVICES)}): '
                           + '; '.join(found))


def main() -> None:
    if os.geteuid() != 0:
        raise SystemExit('run as root on the frontend')
    check_no_other_service()
    addresses = {'127.0.0.1', '127.0.0.2', '::1', '8.133.175.124'}
    interfaces = json.loads(subprocess.check_output(['ip', '-j', 'address'], text=True))
    for interface in interfaces:
        for entry in interface['addr_info']:
            address = entry['local']
            if entry['family'] == 'inet6' and entry.get('scope') == 'link':
                address += '%' + interface['ifname']
            addresses.add(address)
    probe = '''import socket,sys
address,port=sys.argv[1],int(sys.argv[2])
try:
    connection=socket.create_connection((address,port),timeout=1)
except OSError:
    sys.exit(0)
connection.close()
sys.exit(1)
'''
    checks = 0
    for user in USERS:
        for address in sorted(addresses):
            for port in PORTS:
                result = subprocess.run(['runuser', '-u', user, '--', 'python3', '-c', probe,
                                         address, str(port)], capture_output=True, text=True)
                if result.returncode != 0:
                    raise RuntimeError(f'{user} could connect to {address}:{port}')
                checks += 1
        for service in SERVICES:
            paths = [f'/opt/{service}/site/index.html', f'/var/lib/webui/{service}/sessions.sqlite3',
                     f'/etc/webui/credentials/{service}.json', '/etc/webui/tls/server.key', '/etc/webui/tls/ca.key']
            if user != service:
                paths.append(f'/etc/webui/{service}/auth.json')
            for path in paths:
                if user == service and path.startswith(f'/var/lib/webui/{service}/'):
                    continue  # its own session database is intentionally readable
                if not Path(path).exists():
                    raise RuntimeError(f'expected deployed file is missing: {path}')
                result = subprocess.run(['runuser', '-u', user, '--', 'test', '-r', path])
                if result.returncode == 0:
                    raise RuntimeError(f'{user} could read {path}')
                checks += 1
    print(f'UID/address/file isolation: {checks} checks passed across {len(addresses)} host destinations; '
          f'no files, units or ports but those of {", ".join(SERVICES)}.')


if __name__ == '__main__':
    try:
        main()
    except (OSError, ValueError, RuntimeError, subprocess.CalledProcessError) as exc:
        sys.exit(str(exc))
