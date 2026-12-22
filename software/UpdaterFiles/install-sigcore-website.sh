#!/bin/sh
# Install SigCore-only Apache website routes after coordinated cutover.
set -eu
src="${1:-/opt/sigcore/current/sigcore-website.conf}"
dest=/etc/apache2/conf-available/sigcore-website.conf
legacy=/etc/apache2/conf-enabled/sigcore-automation.conf
oldsite=/etc/apache2/sites-enabled/sigcore-operator.conf
if [ -e "$legacy" ] || [ -L "$legacy" ] || [ -e "$oldsite" ] || [ -L "$oldsite" ]; then
    echo 'Legacy integrated website still enabled; complete TestCentrix cutover first.' >&2
    exit 1
fi
test -f "$src"
backup=$(mktemp)
had_file=0; had_conf=0
if [ -f "$dest" ]; then cp -p "$dest" "$backup"; had_file=1; fi
if [ -L /etc/apache2/conf-enabled/sigcore-website.conf ]; then had_conf=1; fi
rollback() {
    if [ "$had_file" = 1 ]; then cp -p "$backup" "$dest"; else rm -f "$dest"; fi
    if [ "$had_conf" = 0 ]; then a2disconf sigcore-website >/dev/null 2>&1 || true; fi
    rm -f "$backup"
}
if ! a2enmod alias >/dev/null || ! install -m 644 "$src" "$dest" || ! a2enconf sigcore-website >/dev/null || ! apache2ctl configtest || ! systemctl reload apache2; then
    rollback
    echo 'ERROR: SigCore website routes not installed. Prior configuration restored.' >&2
    exit 1
fi
rm -f "$backup"
echo 'SigCore menu and Configuration routes installed.'
