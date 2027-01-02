# Validate local Mihomo provider/subscription payloads without fetching anything.
# Exit 0 when content is a plausible non-HTML provider payload; exit 1 otherwise.
BEGIN {
	lines = 0
	bad = 0
	has_yaml = 0
}
{
	if (length($0) > 65536) bad = 1
	if ($0 ~ /^[[:space:]]*$/ || $0 ~ /^[[:space:]]*#/) next
	lines++
	if (lines == 1) {
		if ($0 ~ /^[[:space:]]*</) bad = 1
		if (tolower($0) ~ /^<!doctype|^<html|^<\?xml/) bad = 1
	}
	if ($0 ~ /^proxies:[[:space:]]*($|#)/ || $0 ~ /^[[:space:]]*-[[:space:]]+name:/) has_yaml = 1
}
END {
	if (bad || lines < 1) exit 1
	if (has_yaml || lines >= 1) exit 0
	exit 1
}
