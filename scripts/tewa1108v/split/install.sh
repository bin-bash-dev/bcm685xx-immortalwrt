#!/bin/sh
# Apply just the standalone control files. No service start, downloads or network changes.
set -eu
case "${1:-}" in
	--stage)
		[ "$#" = 2 ] && [ -d "$2" ] || { echo "Create a staging directory first." >&2; exit 2; }
		dest="$(cd "$2" && pwd -P)"
		[ "$dest" != / ] || exit 2 ;;
	--install)
		[ -f /etc/openwrt_release ] && [ "$(id -u)" = 0 ] && [ "$(uname -m)" = aarch64 ] || { echo "Requires ARM64 OpenWrt as root." >&2; exit 2; }
		[ ! -e /var/run/tewa-center/attached ] || { echo "Release takeover before upgrading." >&2; exit 1; }
		if [ -e /var/run/tewa-center/lock ]; then
			exec 9>/var/run/tewa-center/lock
			flock -n 9 || { echo "Another task is active." >&2; exit 1; }
		fi
		dest= ;;
	*) echo "Usage: sh install.sh --stage DIRECTORY | --install" >&2; exit 2 ;;
esac
cd "$(dirname "$0")"
paths='
etc/config/tewa_acl
etc/config/tewa_center
etc/init.d/tewa-acl
etc/init.d/tewa-adg
etc/init.d/tewa-center
etc/init.d/tewa-mihomo
etc/init.d/tewa-mosdns
etc/uci-defaults/96-tewa-services
lib/upgrade/keep.d/tewa-center
usr/libexec/rpcd/tewa.center
usr/libexec/rpcd/tewa.sources
usr/libexec/tewa-center
usr/sbin/tewa-health
usr/sbin/tewa-remote
usr/share/luci/menu.d/luci-app-tewa-acl.json
usr/share/rpcd/acl.d/luci-app-tewa-acl.json
usr/share/tewa-center/gateway.sh
usr/share/tewa-center/management.sh
usr/share/tewa-center/manager.sh
usr/share/tewa-center/mihomo.template
usr/share/tewa-center/mosdns.template
usr/share/tewa-center/profiles.sh
usr/share/tewa-center/provider.awk
usr/share/tewa-center/rules.sh
usr/share/tewa-center/sources.sh
www/luci-static/resources/view/tewa-acl.js
www/luci-static/resources/view/tewa-center.js
www/luci-static/resources/view/tewa-settings.js
'
for rel in $paths; do
	[ -f "files/$rel" ] && [ ! -L "files/$rel" ] && [ ! -L "$dest/$rel" ] && [ ! -d "$dest/$rel" ] || { echo "Unexpected path: $rel" >&2; exit 1; }
done
for rel in $paths; do
	target="$dest/$rel"
	case "$rel" in
		etc/config/*) [ ! -f "$target" ] || { echo "Kept $rel"; continue; }; mode=600 ;;
		etc/init.d/*|etc/uci-defaults/*|usr/libexec/*|usr/sbin/*) mode=755 ;;
		*) mode=644 ;;
	esac
	mkdir -p "${target%/*}"
	tmp="$(mktemp "${target}.new.XXXXXX")"
	cp "files/$rel" "$tmp" && chmod "$mode" "$tmp" && mv -f "$tmp" "$target" || { rm -f "$tmp"; exit 1; }
done
echo "Control files installed. No cores downloaded. No LAN takeover."
