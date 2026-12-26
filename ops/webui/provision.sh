#!/usr/bin/env bash
# Upload the kit and the gateway, prepare, activate, and confirm via a NEW SSH session. The gateway
# is that of the committed main of the webui-auth checkout (WEBUI_AUTH_REPO, by default the one
# beside this repository), never a working copy.
set -euo pipefail
if [[ $# -lt 1 ]]; then
    echo "usage: $0 HOST [PUBLIC_IP] [--prepare-only]" >&2; exit 2
fi
host=$1; shift
ip=8.133.175.124
if [[ $# -gt 0 && $1 != --* ]]; then ip=$1; shift; fi
prepare_only=0
while [[ $# -gt 0 ]]; do
    case "$1" in
        --prepare-only) prepare_only=1; shift;;
        *) echo "unknown option: $1" >&2; exit 2;;
    esac
done
HERE=$(cd "$(dirname "$0")" && pwd)
python3 -c 'import ipaddress,sys; ipaddress.IPv4Address(sys.argv[1])' "$ip"
auth_repo=${WEBUI_AUTH_REPO:-$HERE/../../../webui-auth}
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
git -C "$auth_repo" show main:gateway.py > "$work/gateway.py" || {
    echo "no main:gateway.py in $auth_repo; set WEBUI_AUTH_REPO to a webui-auth checkout" >&2; exit 1;
}
remote() {
    # Every call is a connection of its own: over a multiplexed one (ControlMaster in the operator's
    # SSH configuration) the confirmation would only prove that an open connection still works.
    # shellcheck disable=SC2086
    ${PUSH_SSH:-ssh} -o ControlMaster=no -o ControlPath=none "$host" "$1"
}
# The remote directory is replaced, not extracted over: files the kit no longer has do not linger.
tar --exclude=__pycache__ --exclude='*.pyc' -cf - -C "$HERE" . -C "$HERE/../../frontend/deploy" nginx-site.conf \
    -C "$work" gateway.py \
    | remote 'set -eu; umask 077; deploy=/opt/webui-auth/deploy
        rm -rf $deploy.new $deploy.old; install -d -o root -g root -m 700 $deploy.new
        tar -xf - -C $deploy.new --no-same-owner --no-same-permissions; chmod -R go-rwx $deploy.new
        if [ -e $deploy ]; then mv -T $deploy $deploy.old; fi
        mv -T $deploy.new $deploy; rm -rf $deploy.old'
remote 'set -eu; if [ ! -x /opt/webui-auth/venv/bin/python ]; then python3 -m venv /opt/webui-auth/venv; fi; /opt/webui-auth/venv/bin/pip install --disable-pip-version-check --index-url https://pypi.org/simple -r /opt/webui-auth/deploy/requirements.txt'
remote "python3 -B /opt/webui-auth/deploy/provision.py prepare --public-ip $ip"
if [[ $prepare_only = 1 ]]; then
    echo 'Prepared only. To activate: rerun without --prepare-only.'; exit 0
fi
remote "python3 -B /opt/webui-auth/deploy/provision.py activate --public-ip $ip"
# Fresh SSH connection proves access survives before cancelling the rollback timer.
remote "python3 -B /opt/webui-auth/deploy/provision.py confirm --public-ip $ip"
echo "Deployed: https://$ip:20131/"
echo 'Private credentials: /etc/webui/credentials/ on the frontend; CA: /opt/webui-auth/public/ca.crt'
