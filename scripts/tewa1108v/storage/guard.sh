# TEWA-1108V: never grow a UBIFS volume beyond its superblock maximum.
tewa_target_lebs() {
	local cur="$1" free="$2" max="$3"
	case "$cur:$free:$max" in *[!0-9:]*|:*|*::|*::*|*:) return 1 ;; esac
	[ "$free" -ge 18 ] && [ "$free" -le 2024 ] && [ "$cur" -gt 0 ] && [ "$max" -le 2024 ] && [ "$max" -gt "$cur" ] || return 1
	local target=$((cur + free - 2))
	[ "$target" -le "$max" ] || target="$max"
	printf "%s\n" "$target"
}

tewa_data_limit() {
	local vol="$1" cur="$2" bytes data_type
	read -r data_type < "$vol/type" || return 1
	[ "$data_type" = dynamic ] && [ -c "/dev/${vol##*/}" ] || return 1
	read -r bytes < "$vol/usable_eb_size" || return 1
	[ "$bytes" = 126976 ] || return 1
	set -- $(hexdump -n 48 -v -e '12/4 "%u "' "/dev/${vol##*/}" 2>/dev/null)
	[ "$#" -eq 12 ] && [ "$1" = 101718065 ] && [ "${9}" = 2048 ] && [ "${10}" = "$bytes" ] && [ "${11}" = "$cur" ] || return 1
	printf "%s\n" "${12}"
}
