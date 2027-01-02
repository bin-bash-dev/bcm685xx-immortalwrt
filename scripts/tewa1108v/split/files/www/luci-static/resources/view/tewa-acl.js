'use strict';
'require view';
'require form';

return view.extend({
	render: function() {
		const m = new form.Map('tewa_acl', '1108V 分流范围',
			'只有源 IP、目标 IP 和对应协议的目标端口都匹配，新连接才进入分流判断。绕过分流不等于阻断访问。' +
			'接管后，LAN 的 53 端口 DNS 请求单独处理，不受以下名单限制。' +
			'保存并应用不会自动接管；请在“运行与维护”预检并手动启用接管。');
		if (!L.hasViewPermission || !L.hasViewPermission()) m.readonly = true;
		const s = m.section(form.NamedSection, 'main', 'scope');
		s.tab('devices', 'IP 地址', '可填单个 IPv4、IPv6 或 CIDR。白名单只填 IPv4 会使 IPv6 绕过分流，请同时检查双栈地址。');
		s.tab('ports', '全局目标端口', '对端服务的端口，不是本机源端口。TCP 与 UDP 独立设置。每项填 1–65535 内的单端口或连续范围。');

		function addFilter(key, title, placeholder, isPort, profile) {
			const tab = isPort ? 'ports' : 'devices';
			const mode = key + '_mode';
			const option = profile ? profile.option.bind(profile) : s.taboption.bind(s, tab);
			const select = option(form.ListValue, mode, title);
			if (profile)
				select.value('inherit', '继承 · 继续匹配网段或全局');
			select.value('all', '不限 · 全部参与分流');
			select.value('whitelist', '白名单 · 仅所列项参与分流');
			select.value('blacklist', '黑名单 · 所列项绕过分流');
			if (isPort)
				select.value('bypass', '整个协议绕过分流');
			select.default = profile ? 'inherit' : 'all';
			select.rmempty = false;

			const entries = option(form.DynamicList, key, title + '列表');
			if (profile)
				entries.modalonly = true;
			entries.depends(mode, 'whitelist');
			entries.depends(mode, 'blacklist');
			entries.retain = true;
			entries.rmempty = false;
			entries.placeholder = placeholder;
			entries.datatype = isPort ? 'portrange' : 'or(ipaddr(1),cidr)';
			if (isPort) {
				entries.validate = function(section, value) {
					const valid = [].concat(value).every(v => {
						if (!/^[1-9]\d{0,4}(-[1-9]\d{0,4})?$/.test(v))
							return false;
						const [lo, hi = lo] = v.split('-').map(Number);
						return lo <= hi && hi <= 65535;
					});
					return valid || '请输入 1–65535 以内的端口或递增范围，不要添加前导零';
				};
			}
		}

		addFilter('src', '源 IP（局域网设备）', '192.168.10.20', false);
		addFilter('dst', '目标 IP（访问的服务器）', '203.0.113.0/24', false);
		addFilter('tcp', 'TCP 目标端口', '443', true);
		addFilter('udp', 'UDP 目标端口', '5000-5100', true);

		const profiles = m.section(form.GridSection, 'profile', '设备与网段端口策略',
			'通过全局 IP 筛选后，TCP 和 UDP 分别按单个 IP、最小匹配网段、全局端口的顺序判断。' +
			'相同精度时按列表顺序匹配，可拖动调整。“继承”继续查找下一条策略。');
		profiles.anonymous = true;
		profiles.addremove = true;
		profiles.sortable = true;
		profiles.addbtntitle = '添加设备或网段';

		const enabled = profiles.option(form.Flag, 'enabled', '启用');
		enabled.default = '1';
		enabled.rmempty = false;
		profiles.option(form.Value, 'name', '备注').placeholder = '例如：下载机';
		const sources = profiles.option(form.DynamicList, 'src', '源 IP / 网段',
			'可同时添加该设备的 IPv4、IPv6 或多个 CIDR。只填写 IPv4 不会影响 IPv6。');
		sources.datatype = 'or(ipaddr(1),cidr)';
		sources.rmempty = false;
		sources.placeholder = '192.168.10.20';
		for (const proto of ['tcp', 'udp'])
			addFilter(proto, proto.toUpperCase() + ' 目标端口', '443', true, profiles);

		return m.render();
	}
});
