	# The released OEM IDs must not become the next firmware/overlay IDs.
	local tewa_fit_id= tewa_data_id= candidate
	if [ "$CI_KERNPART" = owrt ] && [ "$CI_ROOTPART" = owrt ]; then
		[ "$kern_ubidev" = "$data_ubidev" ] && [ -n "$kern_ubivol" ] || return 1
		for candidate in 24 25 27 28 29 30 31 32 33 34 35 36 37 38 39 40; do
			if [ -e "/sys/class/ubi/${kern_ubidev}_$candidate" ] &&
			   [ "${kern_ubidev}_$candidate" != "$kern_ubivol" ] &&
			   [ "${kern_ubidev}_$candidate" != "$data_ubivol" ]; then continue; fi
			if [ -z "$tewa_fit_id" ]; then tewa_fit_id="-n $candidate"; else tewa_data_id="-n $candidate"; break; fi
		done
		[ -n "$tewa_fit_id" ] && [ -n "$tewa_data_id" ] || return 1
	fi
