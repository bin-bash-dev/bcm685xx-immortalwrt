'use strict';

// node test_luci.js — execute the real LuCI views with an offline DOM, UCI and RPC harness.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const read = name => fs.readFileSync(path.join(__dirname, 'files', name), 'utf8');
const menu = JSON.parse(read('usr/share/luci/menu.d/luci-app-tewa-acl.json'));
const rpcParams = {
	'tewa.center.status': [], 'tewa.center.nodes': [], 'tewa.center.switch': ['node'],
	'tewa.center.run': ['target', 'action'], 'tewa.center.save': ['kind', 'login', 'value'],
	'tewa.sources.status': [], 'tewa.sources.add': ['label', 'value'], 'tewa.sources.rename': ['id', 'label'],
	'tewa.sources.remove': ['id'], 'tewa.sources.activate': ['id'], 'tewa.sources.refresh': ['id']
};

function load(page, env) {
	const name = menu['admin/services/tewa-acl/' + page].action.path;
	const js = read('www/luci-static/resources/view/' + name + '.js');
	return vm.runInNewContext('(function() {\n' + js + '\n})()', { ...env, view: { extend: v => v } }, { filename: name + '.js' });
}

class Element {
	constructor(tag, attrs = {}, children = []) {
		this.tag = tag; this.attrs = attrs; this.value = attrs.value || ''; this.disabled = !!attrs.disabled;
		this.replaceChildren(...[].concat(children));
	}
	replaceChildren(...nodes) { this.children = nodes; }
	setAttribute(k, v) { this.attrs[k] = v; }
	removeAttribute(k) { delete this.attrs[k]; }
	get textContent() { return this.children.map(c => c.textContent).join(''); }
	set textContent(textContent) { this.replaceChildren({ textContent }); }
	querySelectorAll(tag) {
		return this.children.flatMap(c => c instanceof Element ? (c.tag === tag ? [c] : []).concat(c.querySelectorAll(tag)) : []);
	}
}
const E = (...args) => new Element(...args);
const document = { createTextNode: textContent => ({ textContent }) };
const find = (root, name, i = 0) => {
	const button = root.querySelectorAll('button').filter(b => b.textContent === name)[i];
	assert.ok(button, 'Missing button: ' + name);
	return button;
};
const click = (root, name, i) => {
	const b = find(root, name, i);
	assert.equal(b.disabled, false, 'Disabled: ' + name);
	return b.attrs.click({ preventDefault() {} });
};
const fixtureURL = 'https://example.invalid/mock';
const core = () => ({ active: 1, enabled: 1, installed: 1, version: 'test' });

async function mount() {
	const data = {
		arm64: 1, arch: 'aarch64', kernel: 'test', nft: 1, acl_entry: 1, loaded: 1, rules: '1', ecs: '192.0.2.0',
		memory: '1536', free: '768', mosdns: core(), mihomo: core(), adg: core(), has_mosdns: 1, has_mihomo: 1,
		has_subscription: 1, natc: 'active_flows=19', hardware: 'hits=101 v6_hits=202 pppoe=1',
		path_state: 'direct', path_reason: '未捕获 LAN 流量', dns_hits: 0, proxy_hits: 31, auto_takeover: 0, armed: 0
	};
	const sources = { current: 's1', items: [{ id: 's1', label: '主线路', value: fixtureURL }, { id: 's2', label: '备用线路' }] };
	const x = { data, sources, writes: [], prompts: [], notices: [], confirm: true, write: true };
	const poll = { add: (fn, seconds) => { x.poll = fn; assert.equal(seconds, 8); } };
	const window = { confirm: text => { x.prompts.push(text); return x.confirm; } };
	const ui = {
		showModal: (_, content) => { x.modal = E('dialog', {}, content); },
		hideModal: () => { x.modal = null; },
		addNotification: (_, text, kind) => x.notices.push([text.textContent, kind])
	};
	const rpc = { declare({ object, method, params = [] }) {
		const key = object + '.' + method;
		assert.deepEqual(Array.from(params), rpcParams[key]);
		return async (...args) => {
			assert.equal(args.length, params.length);
			if (key === x.failure) throw new Error(fixtureURL);
			if (key === 'tewa.center.status') return data;
			if (key === 'tewa.sources.status') return sources;
			if (key === 'tewa.center.nodes') return { now: 'A', all: ['A', 'B'] };
			x.writes.push([key, ...args]);
			return x.response || { ok: 1, message: '已提交' };
		};
	} };
	const view = load('overview', { L: { hasViewPermission: () => x.write }, E, document, window, ui, rpc, poll });
	x.page = view.render(await view.load());
	x.press = (name, index) => click(x.page, name, index);
	x.last = () => x.writes[x.writes.length - 1];
	return x;
}

async function pathStates() {
	const x = await mount();
	const text = () => x.page.textContent;
	for (const label of ['未接管 LAN', '未捕获 LAN 流量', '1.5 MiB', '768 KiB', 'DNS 命中0', '透明代理命中31',
		'BCM Runner', '活跃流19', 'IPv4 命中101', 'IPv6 命中202', 'PPPoE1', '重启恢复已关闭'])
		assert.ok(text().includes(label), label);
	assert.equal(x.writes.length, 0);
	x.confirm = false;
	await x.press('启用接管');
	assert.match(x.prompts.pop(), /仅本次启动/);
	Object.assign(x.data, { memory: '', free: '0', auto_takeover: 1 });
	await x.poll();
	assert.ok(text().includes('待手动接管') && text().includes('内存 未知') && text().includes('0 KiB'));
	assert.equal(x.writes.length, 0);
	x.confirm = true;
	await x.press('预检');
	assert.deepEqual(x.last(), ['tewa.center.run', 'system', 'check']);
	await x.press('启用接管');
	assert.match(x.prompts.pop(), /授权重启/);
	assert.deepEqual(x.last(), ['tewa.center.run', 'system', 'takeover']);
	Object.assign(x.data, { path_state: 'takeover', attached: 'br-lan', tc_lan: 1, armed: 1 });
	await x.poll();
	assert.ok(text().includes('接管中 · br-lan') && text().includes('已授权'));
	for (const name of ['添加来源', '切换来源', '重命名', '删除', '停止全部', '保存本机凭据']) assert.ok(find(x.page, name).disabled);
	assert.equal(find(x.page, '刷新来源').disabled, false);
	await x.press('撤销接管');
	assert.match(x.prompts.pop(), /清除重启恢复授权/);
	assert.deepEqual(x.last(), ['tewa.center.run', 'system', 'release']);
	x.data.profile_stale = 1;
	for (const [path_state, attached, tc_lan, title] of [['degraded', 'br-lan', 0, '路径异常'], ['orphan', '', 1, '残留接管链']]) {
		Object.assign(x.data, { path_state, attached, tc_lan });
		await x.poll();
		assert.ok(text().includes(title));
		assert.equal(find(x.page, '撤销接管').disabled, false);
	}
	Object.assign(x.data, { path_state: 'direct', tc_lan: 0 });
	await x.poll();
	assert.ok(find(x.page, '预检').disabled && find(x.page, '启用接管').disabled);
	await x.press('取消恢复授权');
	assert.deepEqual(x.last(), ['tewa.center.run', 'system', 'release']);
	x.data.auto_takeover = 0; await x.poll();
	assert.ok(text().includes('已关闭 · 授权保留'));
	assert.equal(find(x.page, '取消恢复授权').disabled, false);
	x.data.profile_stale = 0; x.data.armed = 0; x.data.mihomo.active = 2;
	await x.poll();
	assert.ok(find(x.page, '启用接管').disabled && text().includes('外部实例'));
}

async function manageSources() {
	const x = await mount();
	assert.ok(!x.page.textContent.includes(fixtureURL));
	assert.ok(find(x.page, '删除').disabled);
	await x.press('添加来源');
	const [label, secret] = x.modal.querySelectorAll('input');
	assert.equal(secret.attrs.type, 'password');
	label.value = '新来源';
	for (const bad of ['http://example.invalid/test', 'https://example.invalid/', fixtureURL + ' ', fixtureURL + 'x'.repeat(4096)]) {
		secret.value = bad;
		await click(x.modal, '保存来源');
	}
	secret.value = fixtureURL; label.value = fixtureURL;
	await click(x.modal, '保存来源');
	assert.equal(x.writes.length, 0);
	label.value = '线路 C';
	await x.poll();
	assert.equal(x.modal.querySelectorAll('input')[0], label);
	await click(x.modal, '保存来源');
	assert.deepEqual(x.last(), ['tewa.sources.add', '线路 C', fixtureURL]);
	assert.equal(secret.value, '');
	await x.press('重命名', 1);
	const [name] = x.modal.querySelectorAll('input');
	assert.equal(name.value, '备用线路');
	name.value = '线路 B';
	await click(x.modal, '保存来源');
	assert.deepEqual(x.last(), ['tewa.sources.rename', 's2', '线路 B']);
	x.confirm = false;
	await x.press('删除', 1); await x.press('切换来源');
	assert.equal(x.writes.length, 2);
	x.confirm = true;
	await x.press('删除', 1);
	assert.deepEqual(x.last(), ['tewa.sources.remove', 's2']);
	await x.press('刷新来源');
	assert.deepEqual(x.last(), ['tewa.sources.refresh', 's1']);
	await x.press('切换来源');
	assert.deepEqual(x.last(), ['tewa.sources.activate', 's2']);
	assert.match(x.prompts.pop(), /重新生成配置/);
	x.sources.current = 's2'; x.data.profile_stale = 1;
	await x.poll();
	assert.ok(x.page.textContent.includes('配置已过期'));
	for (const name of ['启用接管', '启动全部', '刷新来源', '刷新节点', '选择节点', '生成配置']) assert.ok(find(x.page, name).disabled);
	x.data.mihomo.active = x.data.mosdns.active = 0;
	await x.poll(); await x.press('生成配置');
	assert.deepEqual(x.last(), ['tewa.center.run', 'system', 'generate']);
	x.sources.current = ''; x.sources.items = []; x.data.has_nodes = 1; x.data.has_subscription = 0;
	await x.poll();
	assert.ok(x.page.textContent.includes('本地节点'));
}

async function nodesAndSecrets() {
	const x = await mount();
	await x.press('选择节点');
	const [select] = x.modal.querySelectorAll('select');
	select.value = '1';
	await click(x.modal, '切换节点');
	assert.deepEqual(x.last(), ['tewa.center.switch', 'B']);
	await x.press('选择节点');
	x.data.profile_stale = 1; await x.poll(); await click(x.modal, '切换节点');
	assert.equal(x.writes.length, 1);
	x.data.profile_stale = 0; await x.poll();
	await x.press('刷新节点');
	assert.deepEqual(x.last(), ['tewa.center.run', 'system', 'nodes']);
	await x.press('保存本机凭据');
	const [login, secret] = x.modal.querySelectorAll('input');
	assert.equal(secret.attrs.type, 'password');
	login.value = 'mock'; secret.value = 'dummy-only';
	x.response = { ok: 0, message: secret.value };
	await click(x.modal, '保存凭据');
	assert.deepEqual(x.last(), ['tewa.center.save', 'adg', 'mock', 'dummy-only']);
	assert.equal(secret.value, '');
	const notice = x.notices.pop(); assert.equal(notice[1], 'error'); assert.ok(!notice[0].includes('dummy-only'));
	x.sources.items[0].label = x.data.message = x.data.path_reason = fixtureURL;
	x.response = { ok: 0, message: fixtureURL };
	await x.press('刷新来源');
	x.failure = 'tewa.center.nodes'; await x.press('选择节点');
	assert.ok(!x.page.textContent.includes(fixtureURL));
	assert.ok(!JSON.stringify(x.notices).includes(fixtureURL));
}

async function guards() {
	const x = await mount();
	await x.press('重命名');
	x.data.path_state = 'orphan'; await x.poll(); await click(x.modal, '保存来源');
	assert.equal(x.writes.length, 0);
	x.data.path_state = 'direct'; await x.poll();
	await x.press('重命名');
	x.write = false; await x.poll();
	await click(x.modal, '保存来源');
	assert.equal(x.writes.length, 0);
	assert.ok(x.page.textContent.includes('只读模式'));
	for (const readOnly of [true, false]) {
		x.write = !readOnly; x.data.busy = Number(!readOnly); await x.poll();
		for (const b of x.page.querySelectorAll('button')) assert.equal(b.disabled, b.textContent !== '刷新状态');
	}
	x.data.busy = 0; x.failure = 'tewa.sources.status'; await x.poll();
	assert.ok(x.page.textContent.includes('无法读取来源') && x.page.textContent.includes('BCM Runner'));
	x.failure = 'tewa.center.status'; await x.poll();
	assert.ok(x.page.textContent.includes('无法读取分流状态'));
	x.failure = null; await x.press('重新连接');
	let resolve;
	x.response = new Promise(r => { resolve = r; });
	const button = find(x.page, '刷新来源');
	const pending = x.press('刷新来源');
	await button.attrs.click({ preventDefault() {} });
	await x.poll();
	assert.equal(x.writes.length, 1);
	assert.ok(button.disabled && x.page.textContent.includes('正在提交'));
	resolve({ ok: 1, message: '成功' }); await pending;
	assert.equal(find(x.page, '刷新来源').disabled, false);
	assert.ok(!x.page.textContent.includes('正在提交'));
}

function forms() {
	class Section {
		constructor(type) { this.type = type; this.options = {}; }
		tab() {}
		taboption(tab, ...args) { return this.option(...args); }
		option(type, key) {
			return this.options[key] = { type, values: [], value(id) { this.values.push(id); }, depends() {} };
		}
	}
	class Map {
		constructor(file) { this.file = file; this.sections = {}; }
		section(type, name) { return this.sections[name] = new Section(type); }
		render() { return this; }
	}
	const form = { Map, Flag: 'flag', GridSection: 'grid', DynamicList: 'list' };
	for (const writable of [true, false]) {
		const env = { form, L: { hasViewPermission: () => writable } };
		const settings = load('settings', env).render(), acl = load('access', env).render();
		assert.equal(settings.file, 'tewa_center'); assert.equal(acl.file, 'tewa_acl');
		assert.equal(!!settings.readonly, !writable); assert.equal(!!acl.readonly, !writable);
		const auto = settings.sections.main.options.auto_takeover;
		assert.equal(auto.type, 'flag'); assert.equal(auto.default, '0'); assert.equal(auto.rmempty, false);
		assert.notEqual(settings.sections.main.options.lan.validate('main', 'wan'), true);
		const global = acl.sections.main.options, profiles = acl.sections.profile;
		for (const key of ['src_mode', 'dst_mode', 'tcp_mode', 'udp_mode']) assert.equal(global[key].default, 'all');
		assert.equal(profiles.type, 'grid'); assert.equal(profiles.sortable, true);
		assert.equal(profiles.options.src.type, 'list');
		for (const proto of ['tcp', 'udp']) {
			const opt = profiles.options[proto + '_mode'];
			assert.equal(opt.default, 'inherit');
			assert.deepEqual(opt.values, ['inherit', 'all', 'whitelist', 'blacklist', 'bypass']);
			assert.equal(global[proto].validate('main', ['443', '8000-8100']), true);
			assert.notEqual(global[proto].validate('main', ['65536']), true);
		}
	}
}

(async () => {
	for (const test of [forms, pathStates, manageSources, nodesAndSecrets, guards]) {
		await test();
		console.log('ok - ' + test.name);
	}
})().catch(err => { console.error(err); process.exitCode = 1; });
