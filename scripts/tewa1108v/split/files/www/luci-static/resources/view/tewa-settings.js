'use strict';
'require view';
'require form';

return view.extend({
	render: function() {
		const m = new form.Map('tewa_center', '接管与更新设置',
			'首次启用 LAN 接管须手动确认。修改 ECS 后请重新生成配置；更换接管接口前先撤销接管，修改后重新预检。');
		if (!L.hasViewPermission || !L.hasViewPermission()) m.readonly = true;
		const s = m.section(form.NamedSection, 'main', 'manager');
		let o = s.option(form.Value, 'ecs_ip', '国内 ECS（IPv4）',
			'填写同地区、同运营商的公网地址，不填 CIDR。MosDNS 只发送 /24 前缀；支持 ECS 的解析器仍不保证返回大陆地址。');
		o.datatype = 'ip4addr(1)';
		o.placeholder = '公网 IPv4，生成配置前必填';
		o = s.option(form.Value, 'lan', '接管接口', '仅允许 br-lan 和它的子接口，不能选择 WAN、PON 或任意通配符。');
		o.default = 'br-lan';
		o.rmempty = false;
		o.validate = (sid, value) => /^br-lan(?:[.-][a-zA-Z0-9_.-]+)?$/.test(value) && value.length <= 15 || '请选择 br-lan 或有效子接口';
		o = s.option(form.Flag, 'auto_takeover', '重启后自动恢复接管',
			'默认关闭。首次使用请先勾选并保存应用，再到“运行与维护”手动启用接管。只有接管成功后，才会在重启或健康检查回退后尝试恢复。' +
			'关闭选项不会中断当前接管。若有旧授权，可在“运行与维护”撤销接管或取消恢复授权，这不会修改本选项。');
		o.default = '0'; o.rmempty = false;
		o = s.option(form.Value, 'adg_port', 'ADG 管理端口', '首次引导绑定 LAN IPv4；完成向导后需允许本机 127.0.0.1 访问此 HTTP 端口才能刷新过滤器。DNS 端口另设为 6053。');
		o.default = '3000'; o.datatype = 'range(1,65535)'; o.rmempty = false;
		o = s.option(form.Flag, 'auto_rules', '定时更新规则', '只更新静态域名和大陆双栈地址表，内容变更会重新载入运行中的托管进程。核心版本只手动更新。');
		o.default = '0'; o.rmempty = false;
		o = s.option(form.Value, 'interval', '间隔（小时）');
		o.default = '24'; o.datatype = 'range(1,168)'; o.rmempty = false;
		o.depends('auto_rules', '1'); o.retain = true;
		o = s.option(form.Flag, 'refresh_adg', '同时刷新 ADG 拦截列表');
		o.depends('auto_rules', '1'); o.default = '0'; o.rmempty = false; o.retain = true;
		return m.render();
	}
});
