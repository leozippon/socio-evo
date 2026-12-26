# 2026-12-25

## The frontend deploys one service

The chou-quant console, which this kit deployed as the service `cornerhead` on port 20817, moved to another host and is now deployed by its own repository. The socio-evo viewer stays on the frontend at 20131. `ops/webui/` now deploys that one service, and its checks prove that the host holds nothing else.

### What the frontend held before any change

A read-only inspection found the console already removed. Its own retirement had run on 25 December at 23:22 UTC and rewrote the guard file, `/etc/nftables.conf`, the shared nginx include, nginx's drop-in and the tmpfiles entry. Nothing listened on 20817 or 38889. There was no site under `/opt/cornerhead`, no `webui-auth@cornerhead` unit, no `cornerhead` account, no `inet cornerhead` table, and no key file or key restricted to the 38889 tunnel. The guard and the `webui-public` admission named only 20131. Nothing on the host named BabelDOC.

The task asked for a one-time cleanup of the site, the auth instance, the firewall admission and the tunnel key. Since none of them existed, no removal code was added. It would have been root commands with nothing to act on, and dead code from the day it was committed. The need behind the request is met by a check instead (below), which fails if any of it comes back.

The only leftovers were the kit's own sources in `/opt/webui-auth/deploy`, uploaded in October and never pruned, including the console's nginx site and the tunnel key installer.

### Changes to the kit

- `provision.py` and `verify.py` know one service, and `provision.py` takes the list from `verify.py`. The console's site template, its two special cases in the release migration, its paths in the backup and restore lists, the retired `inet cornerhead` table and the 20817 and 38889 ports are gone. The guard and the admission rule render their ports from the service list.
- `nginx-cornerhead.conf` and `install_tunnel_key.py` are deleted, with the `--hub-pubkey` option of `provision.sh`. The shared nginx include, nginx's drop-in and the tmpfiles entry name only socio-evo.
- `check_isolation.py` gained a check that the host matches the services deployed here. It compares the entries under `/etc/webui`, `/var/lib/webui` and `/run/webui-*`, the enabled nginx sites, the loaded `webui-auth@` units, the ports nginx listens on and the ports `webui-public` admits against the service list, and fails with the names of what differs.
- `README.md` is rewritten for the one service.

`ops/webui/push.sh` still accepts the console's name and root, because another repository may call it. That is to be dropped once its owner confirms nothing does.

### Faults found on the way

- `provision.sh` could not run. It required `gateway.py` beside it, and the gateway moved to the `webui-auth` repository on 5 November. It now takes the file from the committed `main` of that checkout, never a working copy, and stops if it is missing. That file is byte-identical to the gateway installed on the frontend.
- The confirmation did not use a new connection. The operator's SSH configuration shares one connection to the frontend, so the "second session" reused the first. Each step of `provision.sh` now opens a connection of its own.
- The upload extracted over the old directory, which is how the October files survived. It now replaces the directory.
- The verifier pinned the site's content. It required bundle format 14 and a file `/app.js`. The frontend serves the site pushed on 2 November, with format 11 and its scripts under `js/`, and there is no current run to publish. A redeployment would have failed on content that has nothing to do with it and rolled nginx and the firewall back. The verifier now requires the page and a bundle index, reports the format, and leaves the rest to the publisher. The page itself refuses a bundle of another format.

### The deployment

`ops/webui/provision.sh cornerhead` ran on 26 December at 05:44 UTC: upload, prepare, activate with the rollback timer armed, and confirm over a separate connection, which cancelled the timer. Hashes taken before and after show three files changed on the host, each by wording or notation only: a comment line in each of the two nginx includes, and the guard file, which writes its port as a one-member set and loads as the same rule. The site configuration, `/etc/nftables.conf`, the units, the drop-ins and the gateway are byte-identical to before. The deploy directory now mirrors the kit.

Checked afterwards through a new SSH session:

- nginx, nftables, the guard and `webui-auth@socio-evo` are active and enabled, the rollback timer is inactive, and no unit has failed.
- `check_isolation.py` passed 70 checks across 6 host addresses and found no files, units or ports but those of socio-evo.
- nginx listens only on 20131, on IPv4 and IPv6. The only firewall tables are `inet filter` and `inet webui`.
- A search by name for BabelDOC, the console, chou-quant, 20817 and 38889 across files, configuration, units, accounts, firewall rules and authorised keys found nothing.

From outside, over TLS verified against the private CA: an anonymous request for the page or the data gets 401, a browser navigation is sent to the login form, the internal auth endpoint gets 404, and 20817 and 38889 do not answer. The server certificate expires on 4 November 2027.

### Tests

The kit has no unit tests of its own, and its proof is the deployment above. The repository's suite, run in a clean worktree of the commit, gives 418 passed and 2 skipped, and `ruff check` passes. The only test change drops the verifier's format constant from the publisher's test. In the shared working tree the suite does not complete, because of uncommitted learning changes from another session that this commit does not touch.

### Left as it is

- `/var/backups/webui/pre-migration.tar.gz` from 3 October is kept. It holds the console's static files as they were then, beside the socio-evo site and the earlier configuration.
- A directory `chou-quant-retirement-backup` in root's home belongs to the other repository's retirement.
- The restricted keys for other reverse tunnels and a key file backup under `/etc/ssh/authorized_keys.d` are not this project's.
- Whether the cloud security group still admits 20817 cannot be seen from the host. The host's input chain drops it either way.
- The site on the frontend is still the one of 2 November.
