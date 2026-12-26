# Private WebUI deployment

This directory deploys the socio-evo viewer behind a login on the Debian frontend whose SSH alias is `cornerhead` (`root@8.133.175.124`). nginx terminates HTTPS, serves the protected static release, and asks a separate authentication process, the gateway, about each request. No containers or research processes run on this host.

| What | Where |
| --- | --- |
| Browser address | `https://8.133.175.124:20131/` |
| Site | `/opt/socio-evo/site`, a link to the current release: the static viewer and the JSON bundle published by `frontend.publish`, with no live research API |
| This kit on the host | `/opt/webui-auth/deploy`, with the installed gateway, its Python environment and the public CA certificate beside it in `/opt/webui-auth` |
| Configuration and secrets | `/etc/webui` |
| Session database | `/var/lib/webui/socio-evo` |

The site requires a valid login, including for static assets and data. Anonymous browser navigation goes to the login form, and other requests receive 401, not a successful HTML response. An unavailable gateway fails closed.

## Install and update

The provisioner targets a host that is already set up, with nginx (including `auth_request`), nftables with an `inet filter` table and its `input` chain, Python 3.11+, `python3-venv`, curl, OpenSSL and root SSH access. It does not change SSH policy or access keys, and it does not install cloud agents. Inspect the host and its firewall before running it elsewhere. The first installation needs a site already [pushed](#pushing-a-site), because provisioning stops when `/opt/socio-evo/site` is not a link to a release.

From the socio-evo checkout:

```bash
ops/webui/provision.sh cornerhead
```

A public IP after the host replaces the default one, and `PUSH_SSH` replaces the `ssh` command, for example to add options.

The gateway is a program shared with other sites and has its own private repository, `leozippon/webui-auth`. `provision.sh` takes `gateway.py` from the committed `main` of the checkout beside this repository, or of the one `WEBUI_AUTH_REPO` names, never from a working copy, and stops if it is not there. Commit a gateway change in that repository before provisioning.

The upload replaces `/opt/webui-auth/deploy` as a whole, so that root-only directory mirrors this kit, together with the gateway and `frontend/deploy/nginx-site.conf`, and keeps no file the kit has dropped. Change the sources here, never on the host.

The preparation creates the private CA, the service account, its credentials and configuration, the protected release layout and the service units, without opening the public port. It does not rotate existing credentials or replace an existing CA. `--prepare-only` stops there.

The activation arms a five-minute rollback timer, starts the guard, the gateway and nginx, checks TLS, login, Origin enforcement and session persistence locally, and then opens the input port. A last step confirms the result and cancels the timer. Each step of `provision.sh` uses an SSH connection of its own, even when the operator's SSH configuration shares connections, so the confirmation proves that a new connection still gets through. If activation or confirmation fails, the timer restores the preceding nginx and owned firewall configuration. Inspect `journalctl -u webui-rollback` before retrying. A second activation is refused while the timer is active.

`/var/backups/webui/pre-migration.tar.gz` is one protected backup of the initial site and relevant configuration. It is kept, not made again on each provision. The activation's own snapshot is deleted after confirmation.

## Pushing a site

Push a stable site already published by `python -m frontend.publish`, never one the publisher is still writing. `frontend/deploy/follow.sh` publishes and pushes in turn to follow live runs.

```bash
frontend/deploy/push.sh cornerhead build/site
```

It delegates to `ops/webui/push.sh`. Only changed files are transferred, unchanged files are hard-linked, every file is checksum-verified, and `site` switches by one atomic rename. Production pushes require root and force `root:www-data`, 0750 directories and 0640 files, so local ownership and modes cannot make published research readable to other host accounts. One previous release is retained for rollback, and older ones are removed only after a successful switch. The optional last argument, `ROOT`, names a development or test target, not a protected production layout.

To roll back a site, use root to atomically replace `site` with a link to the retained release, then verify the site. Never edit files shared by hard links in place.

## Credentials, trust and sessions

The viewer has a generated username and password, a password hash, a session secret and a session database. The plaintext credentials stay in root-only `/etc/webui/credentials/socio-evo.json`. Do not paste them into logs or commit them. The gateway's configuration, `/etc/webui/socio-evo/auth.json`, has mode 0600 and belongs to the no-login account `socio-evo`, and its state directory has mode 0700. The gateway runs as that account through `webui-auth@socio-evo.service` and binds only `/run/webui-socio-evo/auth.sock`. The account has its own primary group and is not a member of `www-data`. The setgid runtime directory gives nginx traversal and socket access, not access to credentials or state. Site releases are readable by root and nginx, not by the gateway's account.

The IP certificate is signed by a private CA, not a browser-public issuer. Retrieve only the public CA certificate over the verified SSH connection:

```bash
install -d -m 700 "$HOME/.config/private-webui"
scp cornerhead:/opt/webui-auth/public/ca.crt "$HOME/.config/private-webui/ca.crt"
# Optional private credential retrieval. Keep this directory and this file private.
(umask 077; scp cornerhead:/etc/webui/credentials/socio-evo.json "$HOME/.config/private-webui/socio-evo.json")
```

Import the CA into the browser or OS trust store only on intended clients, then open the exact HTTPS address above and sign in. Trusting a CA authorizes its issuer, so protect it accordingly. Never bypass the warning with `curl -k`. Command-line verification uses `curl --cacert ...`.

The private CA and server keys remain root-only in `/etc/webui/tls/`. The CA is valid for ten years and the server certificate for 397 days from creation. Inspect the actual expiry of `/opt/webui-auth/public/ca.crt` and, as root, of `/etc/webui/tls/server.crt` with `openssl x509 -in FILE -noout -dates`. Renew the server certificate before it expires using the existing CA, preserving the IP SAN. Check the new one with `openssl verify -CAfile /etc/webui/tls/ca.crt -verify_ip 8.133.175.124 ...`, install it atomically, and run `nginx -t` before reloading. Replace the CA only as an explicit trust migration on every client.

A successful login issues a Secure, HttpOnly, host-only, SameSite=Lax cookie with a 30-day lifetime. The expiry is fixed, not extended on each request, and sessions survive gateway restarts. Visit `/_auth/logout` and confirm the form to revoke the session on the server. Login and logout forms carry a short-lived CSRF token. Password or identity changes invalidate old sessions. Coordinate an intentional credential rotation rather than deleting only the plaintext credential file.

Cookies are not port-scoped. The gateway names its two `__Host-socio-evo_session` and `__Host-socio-evo_csrf`, and nginx sends it only these. Unsafe methods require the configured HTTPS Origin including its port, so another port on the same IP is not an authorized Origin. root and nginx are trusted boundary accounts, and this does not protect against root compromise.

## Firewall and verification

Host input keeps its existing rules and gains one, named `webui-public`, that admits TCP 20131 once the local TLS and login checks pass. The deployment replaces only its own `inet webui` guard table and never flushes the whole ruleset. Persistent per-table reloads are atomic and idempotent. nftables and the guard load before networking and nginx. nginx requires the guard and starts after the gateway. Restarting the gateway does not stop nginx, and requests fail closed while it is down. Stopping nftables does not flush the protections.

The guard admits only root and nginx to local port 20131, and rejects everyone at the old ports 8080 and 8090. It covers all host addresses (including IPv6), loopback ranges and the public NAT IP, not just packets on `lo`. The same ports on unrelated remote hosts are unaffected. A local login does not exempt `admin`, `nobody` or the gateway's account from these kernel checks.

On the frontend:

```bash
ssh cornerhead 'python3 -B /opt/webui-auth/deploy/verify.py --local --restart'
ssh cornerhead 'python3 -B /opt/webui-auth/deploy/check_isolation.py'
ssh cornerhead 'nginx -t && nft -c -f /etc/nftables.conf'
ssh cornerhead 'systemctl status webui-firewall webui-auth@socio-evo nginx'
```

`verify.py` checks real TLS, credentials, cookie attributes, data, exact-port Origin enforcement and logout without exposing secrets. It requires the page and a bundle index, reports the bundle's format and accepts any integer, and does not look at the page's other files, because page and data are pushed together and the page itself refuses a bundle of another format. `--local` maps the real certificate and origin to loopback. Omit it to test the public NAT path from the host. Rate limits apply to diagnostic logins too, so avoid repeated rapid verification.

`check_isolation.py` proves two things:

- `admin`, `nobody` and `socio-evo` cannot connect to 20131, 8080 or 8090 at any address of the host, and cannot read the site, the credentials or the TLS keys. `admin` and `nobody` cannot read the gateway's configuration or session database either.
- The host holds nothing of a service this kit does not deploy. It looks at `/etc/webui`, `/var/lib/webui`, `/run/webui-*`, the enabled nginx sites and the loaded `webui-auth@` units, and requires the ports nginx listens on and those `webui-public` admits to be exactly 20131. It fails with the names of what it finds.

A successful check on the host does not establish that the site can be reached from the Internet. From an external client with the private files retrieved above, verify the public endpoint without bypassing TLS:

```bash
python3 ops/webui/verify.py --ca "$HOME/.config/private-webui/ca.crt" --credentials-dir "$HOME/.config/private-webui"
```

The cloud security group or firewall may also have to admit TCP 20131. Report cloud timeouts separately from host-level success.

Scripted checks set Origin explicitly and cannot establish that a browser generates it. The gateway and nginx both use `Referrer-Policy: same-origin`, so native login and logout form POSTs retain the exact HTTPS Origin, while cross-origin referrers remain suppressed. Missing, `null` and wrong-port Origins are still rejected. Actual Safari must be checked separately on an available Apple client.
