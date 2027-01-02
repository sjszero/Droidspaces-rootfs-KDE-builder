import { call, definePlugin } from '@decky/api';
import { ButtonItem, DropdownItem, PanelSection, PanelSectionRow as Row, Router, SliderField, ToggleField } from '@decky/ui';
import { useEffect, useState } from 'react';

type Profile = { enabled: boolean; target: string; model: string; sharpness: number; gpuOnly: boolean };
type Profiles = Record<string, Profile>;
type Service = {
  status: 'available' | 'permission_denied' | 'unavailable' | 'timeout' | 'protocol_error' | 'probe_error';
  path: string | null; via: 'plugin' | 'session';
};
function serviceLabel(service: Service | undefined, profile: Profile): string {
  if (!profile.enabled) return 'PRISM 已关闭';
  if (profile.gpuOnly) return '已强制使用 GPU 光流';
  switch (service?.status) {
    case 'available': return '光流服务已响应 · 启动时优先 NPU';
    case 'permission_denied': return '插件权限受限 · 无法确认游戏会话状态';
    case 'unavailable': return '光流服务未连接 · 启动时将尝试 GPU 回退';
    case 'timeout': return '光流服务响应超时 · 启动时将尝试 GPU 回退';
    case 'protocol_error': return '光流服务协议异常 · 请检查 Android 助手';
    default: return '光流服务状态未知 · 请重新检测';
  }
}
type State = {
  profiles: Profiles; defaults: Profile; games: Record<string, string>; targets: string[];
  models: string[]; service: Service; socket: boolean; auto: boolean; ffx: boolean;
};
const targets: Record<string, string> = {
  inplace: '原分辨率 · 仅增强', '900p': '1600 × 900', '1080p': '1920 × 1080', '1440p': '2560 × 1440',
};
const networks: Record<string, string> = { off: '关闭 · 仅时域超分', k1: 'K1 Flash', '400k': 'Multi 400K', '1m': 'Multi 1M' };
const bridgeLabels = {
  unknown: '仅支持自带 FidelityFX 帧生成 DLL 的 Steam 游戏。',
  missing: '未找到可用的 DX12 FFX DLL。', original: '已找到游戏 DLL，未安装桥。',
  installed: '已安装 Track B 桥 · 可还原原版', conflict: '文件与备份不匹配，已阻止覆盖。',
};
type Bridge = keyof typeof bridgeLabels;

// Decky 重新挂载 QAM 面板时组件 state 会清零：之前选好的「配置范围」和刚打开
// 的「启用 PRISM」都会弹回去。作用域与最近一次 get_state 放在模块级，且每次
// 改动立刻写回后端，面板重开读到的就是真实保存值。
let scope = 'global';
let chosen = false;
let cache: State | undefined;
let sharpTimer: ReturnType<typeof setTimeout> | undefined;

function running() {
  return Router?.MainRunningApp || (window as any).Router?.MainRunningApp;
}

function Select({ label, value, values, change, disabled }: {
  label: string; value: string; values: Record<string, string>; change: (v: string) => void; disabled?: boolean;
}) {
  const choices = Object.entries(values).map(([data, label]) => ({ data, label }));
  if (values.global) choices.sort((a, b) => a.data === 'global' ? -1 : b.data === 'global' ? 1 : a.label.localeCompare(b.label));
  // Steam 给的是选项对象，但兼容裸值：以前拿到 undefined 会静默跳回全局。
  const pick = (item: any) => {
    const v = item && typeof item === 'object' ? item.data : item;
    if (typeof v === 'string' && v in values) change(v);
  };
  return <Row><DropdownItem layout="below" label={label} selectedOption={value} disabled={disabled}
    rgOptions={choices} onChange={pick} /></Row>;
}

function Panel() {
  const [state, setState] = useState<State | undefined>(cache);
  const [key, setKey] = useState(scope);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState('');
  const [bridge, setBridge] = useState<Bridge>('unknown');
  const [confirm, setConfirm] = useState(false);
  const [sharp, setSharp] = useState<number | null>(null);

  const remember = (next: State) => { cache = next; setState(next); };
  const applyProfiles = (profiles: Profiles) => {
    if (!cache) return;
    remember({ ...cache, profiles });
  };
  const current = (): Profile => {
    const s = cache ?? state;
    return s ? (s.profiles[key] ?? s.profiles.global ?? s.defaults) : {
      enabled: false, target: 'inplace', model: 'off', sharpness: 45, gpuOnly: false,
    };
  };

  async function run(task: () => Promise<void>) {
    setBusy(true); setMessage('');
    try { await task(); }
    catch (e) { setMessage(`操作失败：${String(e)}`); }
    finally { setBusy(false); }
  }
  function load() {
    void run(async () => {
      const data = await call<[], State>('get_state');
      const app = running();
      const running_id = app?.appid ? String(app.appid) : '';
      if (running_id) data.games[running_id] ||= app.display_name || `App ${running_id}`;
      for (const id in data.profiles) if (id !== 'global') data.games[id] ||= `App ${id}`;
      // 运行中的游戏只是默认范围，用户自己选过就不再改。
      if (!chosen && running_id) scope = running_id;
      if (scope !== 'global' && !data.games[scope]) { scope = 'global'; chosen = false; }
      setKey(scope); setSharp(null); remember(data); setBridge('unknown');
    });
  }
  const applyService = (service: Service) => {
    if (cache) remember({ ...cache, service, socket: service.status === 'available' });
  };
  const detect = () => run(async () => { applyService(await call<[], Service>('get_service')); });
  useEffect(load, []);
  useEffect(() => {
    let active = true;
    let timer: ReturnType<typeof setTimeout>;
    const refresh = async () => {
      try {
        const service = await call<[], Service>('get_service');
        if (active) applyService(service);
      } catch {
        if (active) applyService({ status: 'probe_error', path: null, via: 'plugin' });
      }
      // Only refresh service state: never reset scope, slider, bridge, or profiles.
      if (active) timer = setTimeout(refresh, 10000);
    };
    timer = setTimeout(refresh, 10000);
    return () => { active = false; clearTimeout(timer); };
  }, []);
  if (!state) return <PanelSection title="PRISM"><Row>{message || '正在读取配置…'}</Row>
    {!busy && <Row><ButtonItem onClick={load}>重试</ButtonItem></Row>}</PanelSection>;

  const base = state.profiles[key] ?? state.profiles.global ?? state.defaults;
  const perGame = key !== 'global';
  const merged = (fields: Partial<Profile>): Profile => {
    const cur = current();
    return {
      enabled: fields.enabled ?? cur.enabled,
      target: fields.target ?? cur.target,
      model: fields.model ?? cur.model,
      sharpness: fields.sharpness ?? cur.sharpness,
      gpuOnly: fields.gpuOnly ?? cur.gpuOnly,
    };
  };
  const save = (fields: Partial<Profile>) => run(async () => {
    const profiles = await call<[string, Profile | null], Profiles>('save_profile', key, merged(fields));
    applyProfiles(profiles);
    setMessage('已保存 · 下次启动游戏生效');
  });
  const reset = () => run(async () => {
    const profiles = await call<[string, Profile | null], Profiles>('save_profile', key, null);
    applyProfiles(profiles);
    setSharp(null);
    setMessage(perGame ? '已恢复跟随全局' : '已恢复默认设置');
  });
  const manage = (action: 'status' | 'install' | 'restore') => run(async () => {
    if (action !== 'status' && String(running()?.appid) === key) throw new Error('请先退出游戏');
    setBridge(await call<[string, string], Bridge>('bridge', key, action));
  });
  // 滑条拖动时会连发 onChange：先本地显示，停手 300ms 再落盘。
  const slide = (sharpness: number) => {
    setSharp(sharpness);
    if (sharpTimer) clearTimeout(sharpTimer);
    sharpTimer = setTimeout(() => {
      sharpTimer = undefined;
      const fields = { sharpness };
      void call<[string, Profile | null], Profiles>('save_profile', key, merged(fields))
        .then(profiles => { applyProfiles(profiles); setSharp(null); })
        .catch(e => { setSharp(null); setMessage(`操作失败：${String(e)}`); });
    }, 300);
  };
  const modelOptions = Object.fromEntries(['off', ...state.models].map(k => [k, networks[k]]));
  const modeOptions = Object.fromEntries(state.targets.map(k => [k, targets[k] || k.replace('x', ' × ')]));
  const hint = { fontSize: '0.86em', lineHeight: 1.45, color: '#b9cad8', overflowWrap: 'anywhere' } as const;
  return <>
    <PanelSection title="PRISM · 超分辨率">
      <Select label="配置范围" disabled={busy} value={key} values={{ global: '全局默认', ...state.games }}
        change={v => { scope = v; chosen = true; setKey(v); setSharp(null); setConfirm(false); setBridge('unknown'); setMessage(''); }} />
      <Row><div style={hint}>{perGame ? state.profiles[key] ? '独立配置' : '跟随全局 · 改动即独立' : '独立配置优先'}
        {' · '}{serviceLabel(state.service, base)}<br/>
        {state.service?.via === 'session' && <>已按游戏会话权限检测<br/></>}
        {state.service?.path && <>{state.service.path}<br/></>}
        {state.auto ? 'Armada 启动链自动应用' : '旧版启动项：armada-prism %command%'}<br/>
        服务探测不代表当前游戏已启用 NPU；设置在下次启动游戏生效。</div></Row>
      <Row><ButtonItem disabled={busy} onClick={detect}>重新检测光流服务</ButtonItem></Row>
      <Row><ToggleField label="启用 PRISM" checked={base.enabled} disabled={busy} onChange={enabled => save({ enabled })}/></Row>
      {base.enabled && <>
        <Select label="目标分辨率" value={base.target} disabled={busy} values={modeOptions} change={target => save({ target })}/>
        <Select label="神经网络增强" value={base.model} disabled={busy} values={modelOptions} change={model => save({ model })}/>
        {base.model === 'k1' && <Row><div style={hint}>K1 可能使暗部泛光。</div></Row>}
        <Row><SliderField label="锐度" value={sharp ?? base.sharpness} min={0} max={100} step={5} showValue disabled={busy}
          onChange={slide}/></Row>
        <Row><ToggleField label="优先使用 NPU 光流" checked={!base.gpuOnly} disabled={busy}
          description="需要 Android 端 Anland 助手；不可用时回退 GPU。" onChange={on => save({ gpuOnly: !on })}/></Row>
      </>}
      {state.profiles[key] && <Row><ButtonItem disabled={busy} onClick={reset}>
        {perGame ? '恢复跟随全局' : '恢复默认设置'}</ButtonItem></Row>}
      {message && <Row><div role="status" style={hint}>{message}</div></Row>}
    </PanelSection>
    <PanelSection title="DX12 插帧 · 实验性">
      <Row><div style={hint}>当前驱动未自动输出插帧。FFX 桥只传递运动矢量等数据，不等于开启倍帧。安装状态独立于超分开关。</div></Row>
      <Row><div style={hint}>{!state.ffx ? '未安装 FFX 工具。' : !perGame ? '请选择具体游戏。' : bridgeLabels[bridge]}</div></Row>
      {perGame && state.ffx && <>
        <Row><ButtonItem disabled={busy} onClick={() => manage('status')}>检测游戏 DLL</ButtonItem></Row>
        {(bridge === 'original' || bridge === 'installed') && <>
          {confirm && <Row><div style={hint}>请退出游戏。{bridge === 'original' ? '将备份并替换游戏 DLL。勿用于反作弊游戏。' : '将从 .orig 备份还原。'}</div></Row>}
          <Row><ButtonItem disabled={busy} onClick={() => confirm ? manage(bridge === 'original' ? 'install' : 'restore') : setConfirm(true)}>
            {confirm ? '确认' : ''}{bridge === 'original' ? '安装 FFX 桥' : '还原游戏 DLL'}</ButtonItem></Row>
          {confirm && <Row><ButtonItem onClick={() => setConfirm(false)}>取消</ButtonItem></Row>}
        </>}
      </>}
    </PanelSection>
  </>;
}

export default definePlugin(() => ({
  name: 'Armada PRISM', content: <Panel/>,
  icon: <svg viewBox="0 0 24 24" width="1em" height="1em" fill="none" stroke="currentColor" strokeWidth={1.8}>
    <path d="M2 20 12 3l10 17H2Zm0 0 10-7 10 7M12 3v10"/></svg>,
}));