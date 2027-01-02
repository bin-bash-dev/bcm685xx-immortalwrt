'use strict';
'require view';
'require rpc';
'require ui';
'require poll';

const getNodes = rpc.declare({ object: 'tewa.center', method: 'nodes' });
const chooseNode = rpc.declare({ object: 'tewa.center', method: 'switch', params: ['node'] });
const statusCall = rpc.declare({ object: 'tewa.center', method: 'status' });
const runCall = rpc.declare({ object: 'tewa.center', method: 'run', params: ['target', 'action'] });
const saveCall = rpc.declare({ object: 'tewa.center', method: 'save', params: ['kind', 'login', 'value'] });
const sourceCall = {
	status: rpc.declare({ object: 'tewa.sources', method: 'status' }),
	add: rpc.declare({ object: 'tewa.sources', method: 'add', params: ['label', 'value'] }),
	rename: rpc.declare({ object: 'tewa.sources', method: 'rename', params: ['id', 'label'] }),
	remove: rpc.declare({ object: 'tewa.sources', method: 'remove', params: ['id'] }),
	activate: rpc.declare({ object: 'tewa.sources', method: 'activate', params: ['id'] }),
	refresh: rpc.declare({ object: 'tewa.sources', method: 'refresh', params: ['id'] })
};

const css = [
	'.tc3{--tc-border:rgba(128,148,168,.28);--tc-accent:#0e897e;display:grid;gap:16px;line-height:1.55}',
	'.tc3 .tc-head{padding:22px;background:linear-gradient(110deg,#102f40,#11535a);border-radius:14px;color:#fff;display:flex;align-items:center;justify-content:space-between;gap:18px;flex-wrap:wrap}',
	'.tc3 .tc-title{font-size:1.55em;font-weight:650;letter-spacing:.02em;line-height:1.6}',
	'.tc3 .tc-kicker{letter-spacing:.14em;color:#95e5d4;font-size:.8em;font-weight:600}',
	'.tc3 .tc-row,.tc3 .tc-line,.tc3 .tc-actions{display:flex;gap:8px;flex-wrap:wrap;align-items:center}',
	'.tc3 .tc-row,.tc3 .tc-line{justify-content:space-between}',
	'.tc3 .tc-actions{margin-top:10px}',
	'.tc3 .tc-actions button{margin:0;padding:6px 11px;white-space:normal;line-height:1.4}',
	'.tc3 .tc-main{background:#08786e;color:#fff;border-color:transparent}',
	'.tc3 button:disabled{opacity:.43;cursor:not-allowed}',
	'.tc3 .tc-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,260px),1fr));gap:12px}',
	'.tc3 .tc-box{border:1px solid var(--tc-border);border-radius:12px;padding:15px;min-width:0;overflow-wrap:anywhere}',
	'.tc3 .tc-name{font-size:1.08em;font-weight:650}',
	'.tc3 .tc-sub{font-size:.92em;opacity:.81;margin:5px 0;overflow-wrap:anywhere}',
	'.tc3 .tc-badge{border-radius:6px;padding:3px 9px;background:rgba(128,148,168,.17);font-size:.88em}',
	'.tc3 .good{color:#116754;background:#dcf6ef}',
	'.tc3 .warn{color:#874706;background:#fff2d7}',
	'.tc3 .tc-metrics{margin-top:12px;display:grid;grid-template-columns:repeat(auto-fit,minmax(110px,1fr));gap:10px}',
	'.tc3 .tc-metrics b{font:600 1.28em/1.6 ui-monospace,monospace}',
	'.tc3 .tc-job{border-left:4px solid var(--tc-accent);padding:6px 14px}',
	'.tc3 .tc-job.err{border-color:#cc4949}',
	'.tc3 .tc-head .tc-actions{margin:0}',
	'.tc3 .tc-head .btn{background:#fff;color:#163a46;border-color:transparent}',
	'.tc3 .tc-head .tc-main{background:#96edda;color:#15323d}',
	'.tc3 .tc-head .tc-danger{background:#a83131;color:#fff}',
	'.tc3 .tc-line .btn{margin:0}',
	'.tc3 .tc-line .tc-actions{margin:0}',
	'.tc3 .tc-source{border-top:1px solid var(--tc-border);margin-top:10px;padding-top:10px}',
	'.tc3 .tc-source strong{min-width:0;max-width:100%;overflow-wrap:anywhere}',
	'.tc3 .tc-alert{color:#ab332e;font-weight:600}',
	'.tc3 .tc-path{display:grid;gap:12px;grid-template-columns:repeat(auto-fit,minmax(min(100%,285px),1fr))}',
	'.tc3 .tc-path .tc-metrics{margin:0;align-content:center;grid-template-columns:repeat(2,minmax(0,1fr))}',
	'.tc3 .tc-path .tc-metrics b{overflow-wrap:anywhere}',
	'.tc3 .tc-path>div{min-width:0}',
	'.tc3 .tc-actions .btn:focus-visible{outline:2px solid currentColor;outline-offset:2px}',
	'.tc3.tc-dialog input,.tc3.tc-dialog select{display:block;margin-top:5px;width:100%;max-width:none}',
	'.tc3.tc-dialog .tc-actions{margin-top:0;justify-content:flex-end}',
	'@media(prefers-color-scheme:dark){.tc3 .tc-alert{color:#df655e}}',
].join('\n');

const names = { mosdns: 'MosDNS', adg: 'AdGuard Home', mihomo: 'Mihomo' };
const roles = { mosdns: '真实 IP · 双栈分流 · 5335', adg: '广告过滤 · DNS 6053', mihomo: 'SOCKS 17891 · TProxy 17893' };
const t = value => document.createTextNode(String(value ?? ''));
const el = (cls, children) => E('div', { 'class': cls }, children);
const sub = value => el('tc-sub', t(value));
const badge = (label, kind = '') => E('span', { 'class': 'tc-badge ' + kind }, t(label));
const row = (title, right) => el('tc-row', [el('tc-name', t(title)), right]);
const group = buttons => el('tc-actions', buttons.filter(Boolean));
const card = children => el('tc-box', children.filter(Boolean));
const metric = (key, value) => el('', [sub(key), E('b', {}, t(value === '' || value == null ? '—' : value))]);
const when = n => Number(n) ? new Date(Number(n) * 1000).toLocaleString() : '暂无';
const field = (s, key) => (s || '').split(/\s+/).find(k => k.startsWith(key+'='))?.split('=')[1];
const readOnly = () => !L.hasViewPermission || !L.hasViewPermission();
const sensitive = /:\/\/|(?:token|secret|password|passwd|authorization|api[_-]?key)\s*[:=]|bearer\s+/i;
const safe = (text, fallback = '内容已隐藏') => typeof text === 'string' && text && !sensitive.test(text) ? text : fallback;
const notify = (message, ok = false) => ui.addNotification(null, E('p', {}, t(message)), ok ? 'info' : 'error');
const dialog = (title, children) => ui.showModal(title, [el('tc3 tc-dialog', children.filter(Boolean))]);
const input = (name, secret = false) => E('input', { type: secret ? 'password' : 'text', 'aria-label': name,
	placeholder: name, autocomplete: secret ? 'new-password' : 'off', spellcheck: 'false', autocapitalize: 'none' });
const labeled = (label, control) => E('label', {}, [t(label), control]);
const pathNames = { direct: '未接管 LAN', takeover: '接管中', degraded: '接管路径异常', orphan: '检测到残留接管链' };
const hasCapture = state => !!state.attached || !!state.tc_lan || ['takeover', 'degraded', 'orphan'].includes(state.path_state);

function capacity(kib) {
	if (!/^\d+$/.test(kib)) return '未知';
	return Number(kib) < 1024 ? kib + ' KiB' : Math.floor(Number(kib) * 10 / 1024) / 10 + ' MiB';
}

function button(label, handler, cls = '', disabled = false) {
	return E('button', { 'class': 'btn ' + cls, type: 'button', disabled: disabled || null,
		click: ev => { ev.preventDefault(); if (!disabled) return handler(); } }, t(label));
}

return view.extend({
	handleSave: null, handleSaveApply: null, handleReset: null,
	load: function() {
		return Promise.all([statusCall().catch(() => null), sourceCall.status().catch(() => null)]);
	},

	update: function([data, sources]) {
		if (!data?.mihomo || !data?.mosdns || !data?.adg) {
			this.state = null;
			this.root.replaceChildren(el('tc3', [card([row('无法读取分流状态', badge('未连接', 'warn')),
				sub('已暂停操作，请检查会话和访问权限后重试。'), group([button('重新连接', () => this.refresh())])])]));
			return;
		}
		this.state = data;
		this.root.replaceChildren(this.panel(data, sources));
	},

	refresh: function() {
		if (this.sending) return Promise.resolve();
		if (!this.pending) this.pending = this.load().then(state => {
			if (!this.sending) this.update(state);
		}).finally(() => { this.pending = null; });
		return this.pending;
	},

	submit: async function(request, options = {}) {
		if (this.sending) return;
		ui.hideModal();
		const state = this.state;
		if (readOnly() || !state || state.busy || (options.detached && hasCapture(state)) ||
			(options.node && (state.profile_stale || state.mihomo.active !== 1)))
			return notify('权限或运行状态已变化，请刷新后重试。');
		this.sending = true;
		this.root.setAttribute('aria-busy', 'true');
		this.progress.textContent = '正在提交，请稍候…';
		this.root.querySelectorAll('button').forEach(b => { b.disabled = true; });
		try {
			const result = await request();
			const ok = result?.ok === 1;
			const fallback = ok ? '操作已提交。' : '操作失败，请检查输入和运行状态。';
			notify(options.secret ? fallback : safe(result?.message, fallback), ok);
		} catch (_) {
			notify('请求失败，请检查会话、权限与运行状态。');
		} finally {
			await this.pending;
			this.sending = false;
			this.progress.textContent = '';
			this.root.removeAttribute('aria-busy');
			await this.refresh();
		}
	},

	nodes: async function() {
		try {
			const { now, all } = await getNodes();
			if (!Array.isArray(all) || !all.length) return notify('未找到可选节点，请确认 Mihomo 托管运行。');
			const select = E('select', {}, all.map((name, i) => E('option', { value: String(i) }, t(safe(name, '节点 ' + (i + 1))))));
			select.value = String(Math.max(0, all.indexOf(now)));
			dialog('选择 Gateway 节点', [sub('当前：' + safe(now, '未知') + '。切换仅影响新连接。'), labeled('节点', select),
				group([button('取消', () => ui.hideModal()), button('切换节点', () =>
					this.submit(() => chooseNode(all[select.value]), { node: true }), 'cbi-button-positive')])]);
		} catch (_) {
			notify('无法读取节点列表，请检查 Mihomo 和控制器状态。');
		}
	},

	credentials: function() {
		const login = input('ADG 用户名'), password = input('ADG 密码', true);
		dialog('设置 ADG 本机刷新凭据', [sub('仅通过可信的 LuCI 连接提交。凭据保存在路由器本地，仅用于刷新拦截列表。'),
			labeled('用户名', login), labeled('密码', password), group([
				button('取消', () => { password.value = ''; ui.hideModal(); }),
				button('保存凭据', () => {
					if (!login.value || !password.value) return notify('请填写用户名和密码。');
					const value = password.value;
					password.value = '';
					return this.submit(() => saveCall('adg', login.value, value), { detached: true, secret: true });
				}, 'cbi-button-positive')])]);
	},

	editSource: function(item) {
		const label = input('例如：备用线路'), secret = input('https://…', true);
		if (item) label.value = safe(item.label, '');
		dialog(item ? '重命名来源' : '添加订阅来源', [
			sub('名称将在列表中显示，请勿填写订阅地址或凭据。'), labeled('来源名称', label),
			!item && labeled('HTTPS 订阅地址', secret),
			!item && sub('仅通过可信的 LuCI 连接提交节点提供器地址，不导入远程完整配置。地址仅保存在本机，添加后需手动切换。'),
			group([button('取消', () => { secret.value = ''; ui.hideModal(); }), button('保存来源', () => {
				const name = label.value.trim();
				if (!name || Array.from(name).length > 64 || /[\x00-\x1f\x7f"'\\]/.test(name) || sensitive.test(name))
					return notify('请使用 1–64 个字符的名称，不含地址、凭据、引号、反斜杠或控制字符。');
				if (item) return this.submit(() => sourceCall.rename(item.id, name), { detached: true });
				const url = secret.value;
				if (url.length > 4096 || !/^https:\/\/[A-Za-z0-9.-]+(:\d{1,5})?\/.+/.test(url) || /[\s\x00-\x1f\x7f"'\\]/.test(url))
					return notify('请输入带路径的 HTTPS 订阅地址，不能包含空格、引号或反斜杠。');
				secret.value = '';
				return this.submit(() => sourceCall.add(name, url), { detached: true });
			}, 'cbi-button-positive')])]);
	},

	sourceCard: function(sources, data, attached, locked) {
		if (!Array.isArray(sources?.items) || typeof sources.current !== 'string')
			return card([row('订阅来源', badge('暂不可用', 'warn')), sub('无法读取来源，已暂停来源操作。请检查权限后刷新状态。')]);
		const editable = !locked && !attached;
		const items = sources.items.filter(item => typeof item?.id === 'string' && item.id && typeof item.label === 'string');
		const rows = items.map(item => {
			const current = sources.current === item.id, name = safe(item.label, '未命名来源');
			const switchSource = () => {
				if (window.confirm('切换到“' + name + '”？切换只更改已选来源，不会自动应用。请停止 Mihomo 和 MosDNS，重新生成配置并启动。'))
					return this.submit(() => sourceCall.activate(item.id), { detached: true });
			};
			const remove = () => {
				if (window.confirm('删除“' + name + '”及本机保存的订阅地址？此操作不可撤销。'))
					return this.submit(() => sourceCall.remove(item.id), { detached: true });
			};
			return E('div', { 'class': 'tc-line tc-source', role: 'group', 'aria-label': name }, [
				el('tc-line', [E('strong', {}, t(name)), current && badge(data.profile_stale ? '当前 · 待生成配置' : '当前来源',
					data.profile_stale ? 'warn' : 'good')].filter(Boolean)),
				group([current ? button('刷新来源', () => this.submit(() => sourceCall.refresh(item.id)), '',
						locked || !!data.profile_stale || data.mihomo.active !== 1) : button('切换来源', switchSource, '', !editable),
					button('重命名', () => this.editSource(item), '', !editable), button('删除', remove, 'tc-alert', !editable || current)])
			]);
		});
		return card([el('tc-line', [el('tc-name', t('订阅来源 · ' + items.length)),
			button('添加来源', () => this.editSource(), 'tc-main', !editable || items.length >= 32)]),
			attached ? sub('接管中仅可刷新当前来源。更改来源前请先撤销接管。') :
				sub('地址不回显。切换后请停止 Mihomo 和 MosDNS，重新生成配置并启动。当前来源不能删除。'),
			items.length >= 32 && sub('已达 32 个来源上限，请先删除不用的来源。'),
			!items.length && sub(data.has_nodes ? '正在使用本地节点，无需添加订阅。' : '暂无订阅来源。添加后请手动切换。'),
			...rows]);
	},

	panel: function(data, sources) {
		const path = data.path_state;
		const attached = hasCapture(data);
		const locked = !!data.busy || readOnly();
		const stale = data.profile_stale === 1;
		const auto = data.auto_takeover === 1, armed = data.armed === 1;
		const task = (label, action, target = 'system', disabled = false, hint = '', cls = '') => button(label, () => {
			if (hint && !window.confirm(hint)) return;
			return this.submit(() => runCall(target, action));
		}, cls, locked || disabled);
		const system = (label, action, disabled, hint, cls) => task(label, action, 'system', disabled, hint, cls);
		const serviceCards = Object.keys(names).map(id => {
			const c = data[id], running = c.active === 1, other = c.active === 2;
			const state = other ? '外部实例' : running ? '运行中' : c.installed ? '已停止' : '未安装';
			const current = c.version || '未托管';
			const canUpdate = c.latest && current !== c.latest;
			const needsConf = id !== 'adg' && (!data['has_' + id] || stale);
			return card([row(names[id], badge(state, other ? 'warn' : running ? 'good' : '')), sub(roles[id]),
				sub(current + (c.latest ? ' · 上游 ' + c.latest : '') + (c.enabled ? ' · 随系统启动' : '')),
				c.external && sub('检测到外部路径：' + c.external + '（不覆盖）'),
				group([task(!c.installed ? '下载核心' : canUpdate ? '升级核心' : '检查并更新', 'install', id, running || attached || other || !data.arm64,
					'从官方 GitHub 发布页获取 ' + names[id] + ' ARM64 二进制，核验 SHA-256 后写入独立目录。继续？', 'tc-main'),
					c.installed && task(running ? '停止' : '启动', running ? 'stop' : 'start', id, other || attached || (!running && needsConf)),
					running && task('重启', 'restart', id, attached || needsConf),
					c.installed && task(c.enabled ? '取消自启' : '开启自启', c.enabled ? 'disable' : 'enable', id, attached || other || (!c.enabled && needsConf)),
					c.backup && task('回退', 'rollback', id, attached || !!c.active, '仅回退核心，不回退其数据，确认配置兼容？')])]);
		});
		const ready = Object.keys(names).every(k => data[k].active === 1);
		const missing = ['nft', 'curl', 'jsonfilter', 'sha256sum', 'gzip', 'tar', 'sort', 'flock', 'hexdump', 'ip'].filter(k => !data[k]);
		const n = data.natc, h = data.hardware;
		const title = Object.prototype.hasOwnProperty.call(pathNames, path) ? pathNames[path] : '接管状态未知';
		const activeText = path === 'takeover' && data.attached ? title + ' · ' + safe(data.attached) : title;
		const canTakeover = path === 'direct' && !stale && ready && data.loaded && data.acl_entry && data.nft;
		const takeoverHint = '将接管所选 LAN 的 DNS 和双栈 TCP/UDP 分流。请先核对名单、ADG 6053 监听、节点 UDP 与管理回退路径。' +
			(auto ? '成功后将授权重启时自动恢复接管。' : '仅本次启动有效。') + '确认启用？';
		const release = system(attached ? '撤销接管' : '取消恢复授权', 'release', false,
			'撤销本中心的 LAN DNS 和透明代理接管，并清除重启恢复授权。不会停止核心或修改设置。继续？', 'tc-danger');
		const restore = auto ? (armed ? '已授权' : '待手动接管') : (armed ? '已关闭 · 授权保留' : '已关闭');
		const restoreHint = auto ? (armed ? '重启或健康检查回退后，将尝试恢复。撤销接管会清除授权。' :
			'手动启用接管并成功后，才会在重启或健康检查回退后尝试恢复。') :
			(armed ? '仍有旧授权。重新开启恢复前，建议先撤销接管或取消恢复授权。' : '默认仅本次启动有效。可在“接管与更新设置”开启恢复。');
		const job = data.busy ? '执行中' : data.result === '0' ? '已完成' : data.result === 'running' ? '上次中断' : data.result ? '未完成' : '就绪';
		const link = /^\d+\.\d+\.\d+\.\d+$/.test(data.lan_ip) && /^\d+$/.test(data.adg_port) ?
			E('a', { href: 'http://' + data.lan_ip + ':' + data.adg_port + '/', target: '_blank', rel: 'noopener noreferrer' }, t('打开 ADG 管理页 ↗')) : null;
		return el('tc3', [
			el('tc-head', [el('', [el('tc-kicker', t('TEWA 1108V   /   ' + data.arch + '   ·   Linux ' + data.kernel)),
				el('tc-title', t(activeText)), sub('可用内存 ' + capacity(data.memory) + '　核心分区剩余 ' + capacity(data.free))]),
				group([button('刷新状态', () => this.refresh()), system('预检', 'check', attached || !data.nft || stale),
					(attached || armed) && release, !attached && system('启用接管', 'takeover', !canTakeover, takeoverHint, 'tc-main')])]),
			readOnly() && badge('只读模式 · 当前会话没有修改权限', 'warn'),
			card([el('tc-path', [
				el('', [row('分流路径', badge(data.loaded && data.acl_entry ? 'ACL 已加载' : 'ACL 未就绪', data.loaded && data.acl_entry ? 'good' : 'warn')),
					sub(safe(data.path_reason, '暂无路径诊断。')),
					sub('DNS → ADG → MosDNS'), sub('TCP / UDP → ACL → 直连或 Mihomo')]),
				el('', [row('重启恢复', badge(restore, armed ? (auto ? 'good' : 'warn') : '')), sub(restoreHint)]),
				el('tc-metrics', [metric('DNS 命中', data.dns_hits), metric('透明代理命中', data.proxy_hits)])
			]), stale && badge('来源已切换，当前配置已过期，请先重新生成。', 'warn'),
				!attached && !stale && !canTakeover && sub('启用前请启动三个托管核心，加载规则和名单，确认 nft 可用并预检。')]),
			el('tc-job' + (data.result && data.result !== '0' && !data.busy ? ' err' : ''), [
				row(job + (data.task ? ' · ' + safe(data.task) : ''), t(data.busy ? '' : when(data.finished))),
				sub(safe(data.message, '首次使用：安装三个核心，同步规则，设置 ECS 和节点，再生成配置、启动服务。安装与启动不会自动接管。'))]),
			this.sourceCard(sources, data, attached, locked),
			el('tc-grid', [card([row('节点与 DNS 配置', badge(stale ? '待重新生成' : data.has_subscription ? '订阅已保存' : data.has_nodes ? '本地节点' : '缺少节点',
				!stale && (data.has_subscription || data.has_nodes) ? 'good' : 'warn')),
				sub(data.ecs ? 'ECS · 已设置 /24 前缀　真实 IP 模式' : '请先在设置中填写国内 ECS 地址。'),
				sub('启动 ADG 后配置 LAN 双栈 DNS 端口 6053，公网唯一上游 127.0.0.1:5335，关闭前置缓存。'),
				group([system('生成配置', 'generate', attached || !data.rules || !data.mihomo.installed || !data.ecs ||
						!(data.has_subscription || data.has_nodes) || data.mihomo.active === 1 || data.mosdns.active === 1,
						'仅改写中心自己的 Mihomo 和 MosDNS 配置，确认继续？'),
					button('选择节点', () => this.nodes(), '', locked || stale || data.mihomo.active !== 1),
					system('刷新节点', 'nodes', stale || data.mihomo.active !== 1)])]),
			card([row('AdGuard Home 过滤器', badge(data.has_adg ? '已存凭据' : '未存凭据')),
				sub('最近刷新：' + when(data.filters)), link,
				group([button('保存本机凭据', () => this.credentials(), '', locked || attached), system('更新拦截列表', 'filters', data.adg.active !== 1)])])]),
			row('核心管理', group([system('检查上游版本', 'versions'), system('启动全部', 'start', attached || stale || !data.has_mihomo || !data.has_mosdns),
				system('停止全部', 'stop', attached, '停止三个托管进程，外部实例不受影响。')])),
			el('tc-grid', serviceCards),
			card([row('分流规则库', badge(data.auto ? '每 ' + data.interval + ' 小时' : '手动更新')),
				sub('同步：' + when(data.sync) + '　当前快照：' + when(data.rules) + '　回退点：' + when(data.previous)),
				el('tc-metrics', [metric('国内域名', data.direct), metric('代理域名', data.proxy), metric('大陆 IPv4', data.cn4), metric('大陆 IPv6', data.cn6)]),
				sub('Loyalsoldier · china-operator-ip　更新时保留本地名单和 DNS 动态集合。内容变化会重启托管的解析与代理核心。'),
				group([system('立即同步', 'rules', !data.nft, '下载并检查四份规则，变更会短暂中断运行中的核心。继续？', 'tc-main'),
					system('回退规则', 'previous', !data.previous, '恢复上一份规则快照并重载正在运行的托管核心？'),
					system('重载本地规则与名单', 'apply', !data.rules || !data.nft)])]),
			card([row('nftables 与 BCM Runner', badge(data.loaded && data.acl_entry ? '集合及名单已加载' : '未就绪', data.loaded && data.acl_entry ? 'good' : 'warn')),
				sub((data.nft_version || '未发现 nft') + '　系统工具：' + (missing.length ? '缺少 ' + missing.join(' / ') : '齐全') + '　nft_tproxy：' + (data.nft_tproxy ? '已发现' : '未发现') + '　nft_socket：' + (data.nft_socket ? '已发现' : '未发现')),
				el('tc-metrics', [metric('活跃流', field(n, 'active_flows')), metric('IPv4 命中', field(h, 'hits')), metric('IPv6 命中', field(h, 'v6_hits')), metric('PPPoE', field(h, 'pppoe'))]),
				sub('硬件计数是整机累积，不代表单条连接已卸载。未发现模块时以 nft 预检为准；中心不安装或升级内核模块。'),
				sub('核心 /usr/libexec/tewa-cores　·　配置 /etc/tewa-center　·　运行状态 /var/run/tewa-center')])
		].filter(Boolean));
	},

	render: function(state) {
		this.progress = E('div', { role: 'status' });
		this.root = E('div');
		this.update(state);
		poll.add(() => this.refresh(), 8);
		return E('div', {}, [E('style', {}, t(css)), this.progress, this.root]);
	}
});
