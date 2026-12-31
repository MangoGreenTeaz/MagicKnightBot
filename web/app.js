(() => { "use strict"; const REWARD_ALIAS = { "个人额外亲密度buff": "亲密度加成", }; const CORE_REWARD_ORDER = [
"陪伴印章", "鱼丸", "个人额外亲密度buff", "英雄碎片", "装备宝箱", "骑士币", "鱼翅", "抽奖箱", ]; const GLOBAL_LABELS = { default: "默认", weekly_perm_optimal: "成就双修", custom: "自定义", }; const SKILL_LABELS = { default: "默认",
weekly_achievement: "周成就优先", weekly_perm_optimal: "周成就+永久接力", }; const HERO_LABELS = { default: "不切换", achievement_priority: "成就优先", }; const MODE_LABELS = { limit_dmg: "限伤", god: "无敌", }; const state = { config: {},
account: { logged_in: false, uid: "", nickname: "未登录", avatar_uri: "" }, stamp: { count: null, warn: false, refreshing: false, cooldownUntil: 0 }, run: { status: "idle", // idle | running | resting | error
statusText: "未运行", roundIdx: 0, roundsTotal: 0, stopAfterRequested: false, elapsedSec: 0, restRatio: 0, hud: { active: false, remaining: "--:--", kills: "0", coins: "0", hp: "0", maxHp: 0 }, },
stats: { battle_count: 0, rewards_total: {} }, icons: { logo: "", reward_icons: {} }, dataDir: "", summaryLogs: [], debugLogs: [], settingsTab: "strategy", hist: { date: "", dates: [], source: "all", data: null, },
claimingDaily: false, claimingAch: false, }; const $ = (id) => document.getElementById(id); function api() { return window.pywebview && window.pywebview.api ? window.pywebview.api : null; }
const _cselects = new Map(); let _openCs = null;
function closeCustomSelects() { if (!_openCs) return; _openCs.wrap.classList.remove("open"); _openCs.menu.classList.add("hidden"); _openCs = null; }
function syncCustomSelect(sel) {
  const cs = _cselects.get(sel); if (!cs) return;
  const opt = sel.options[sel.selectedIndex] || sel.options[0];
  cs.label.textContent = opt ? opt.textContent : "";
  cs.btn.disabled = Boolean(sel.disabled);
}
function syncAllCustomSelects() { _cselects.forEach((_, sel) => syncCustomSelect(sel)); }
function enhanceSelect(sel) {
  if (!sel || _cselects.has(sel)) return;
  const wrap = document.createElement("div");
  wrap.className = "cselect-wrap" + (sel.classList.contains("select-date") ? " compact date" : sel.classList.contains("select-sm") ? " compact sm" : "");
  const btn = document.createElement("button"); btn.type = "button"; btn.className = "cselect-trigger";
  const label = document.createElement("span"); label.className = "cselect-label";
  btn.appendChild(label);
  btn.insertAdjacentHTML("beforeend", '<svg class="cselect-arrow" width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><polyline points="6 9 12 15 18 9"/></svg>');
  const menu = document.createElement("div"); menu.className = "cselect-menu hidden" + (sel.classList.contains("mono") ? " mono" : "");
  document.body.appendChild(menu);
  sel.parentNode.insertBefore(wrap, sel);
  sel.classList.add("cselect-native");
  wrap.append(sel, btn);
  const cs = { sel, wrap, btn, label, menu };
  _cselects.set(sel, cs);
  const openMenu = () => {
    if (sel.disabled) return;
    if (_openCs === cs) { closeCustomSelects(); return; }
    closeCustomSelects();
    menu.innerHTML = "";
    [...sel.options].forEach((o) => {
      const item = document.createElement("button"); item.type = "button";
      item.className = "cselect-opt" + (o.value === sel.value ? " active" : "");
      item.innerHTML = `<span>${escapeHtml(o.textContent)}</span><svg class="cselect-check" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round"><polyline points="20 6 9 17 4 12"/></svg>`;
      item.onclick = (ev) => {
        ev.stopPropagation();
        const changed = sel.value !== o.value;
        sel.value = o.value; syncCustomSelect(sel); closeCustomSelects();
        if (changed) sel.dispatchEvent(new Event("change", { bubbles: true }));
      };
      menu.appendChild(item);
    });
    const r = btn.getBoundingClientRect();
    menu.style.minWidth = `${Math.max(110, Math.round(r.width))}px`;
    menu.classList.remove("hidden");
    const mh = menu.offsetHeight || 160;
    const top = (r.bottom + 6 + mh > window.innerHeight - 10) ? Math.max(10, r.top - mh - 6) : (r.bottom + 6);
    menu.style.left = `${Math.min(window.innerWidth - menu.offsetWidth - 10, Math.max(10, r.left))}px`;
    menu.style.top = `${top}px`;
    wrap.classList.add("open");
    _openCs = cs;
  };
  btn.onclick = (ev) => { ev.stopPropagation(); openMenu(); };
  syncCustomSelect(sel);
}
function initCustomSelects() {
  document.querySelectorAll("select.select-ctrl").forEach(enhanceSelect);
  document.addEventListener("click", closeCustomSelects);
  window.addEventListener("resize", closeCustomSelects);
}
function dispRewardName(name) { return REWARD_ALIAS[name] || name; } function fmtNumComma(val) { const num = Math.round((Number(val) || 0) * 100) / 100; if (Number.isInteger(num)) { return num.toLocaleString("en-US"); }
return num.toLocaleString("en-US", { minimumFractionDigits: 1, maximumFractionDigits: 2 }); } function fmtDur(sec) { const s = Math.max(0, Math.floor(Number(sec) || 0)); const m = Math.floor(s / 60); const ss = s % 60;
return `${m}分${ss}秒`; } function fmtElapsed(sec) { const s = Math.max(0, Math.floor(Number(sec) || 0)); const hh = String(Math.floor(s / 3600)).padStart(2, "0");
const mm = String(Math.floor((s % 3600) / 60)).padStart(2, "0"); const ss = String(s % 60).padStart(2, "0"); return `${hh}:${mm}:${ss}`; } let toastTimer = null; function showToast(msg, duration = 2200) {
const el = $("toast"); if (!el || !msg) return; el.textContent = msg; el.classList.remove("hidden"); if (toastTimer) clearTimeout(toastTimer); toastTimer = setTimeout(() => { el.classList.add("hidden"); }, duration); }
function showDialog({ title = "提示", message = "", confirmText = "确定", cancelText = "取消", showCancel = true }) { return new Promise((resolve) => { $("dialog-title").textContent = title;
$("dialog-message").textContent = message; $("btn-dialog-ok").textContent = confirmText; $("btn-dialog-cancel").textContent = cancelText; $("btn-dialog-cancel").classList.toggle("hidden", !showCancel);
$("dialog-backdrop").classList.remove("hidden"); const cleanup = (res) => { $("dialog-backdrop").classList.add("hidden"); $("btn-dialog-ok").onclick = null; $("btn-dialog-cancel").onclick = null;
$("btn-dialog-x").onclick = null; resolve(res); }; $("btn-dialog-ok").onclick = () => cleanup(true); $("btn-dialog-cancel").onclick = () => cleanup(false); $("btn-dialog-x").onclick = () => cleanup(false); }); }
function initTooltips() { const tip = $("floating-tooltip"); document.addEventListener("mouseover", (e) => { const target = e.target.closest("[data-tip]"); if (!target) return;
const text = target.getAttribute("data-tip"); if (!text) return; tip.textContent = text; tip.classList.remove("hidden"); positionTooltip(e, tip); }); document.addEventListener("mousemove", (e) => {
if (tip.classList.contains("hidden")) return; positionTooltip(e, tip); }); document.addEventListener("mouseout", (e) => { if (e.target.closest("[data-tip]")) { tip.classList.add("hidden"); } }); }
function positionTooltip(e, tip) { const pad = 12; const rect = tip.getBoundingClientRect(); let x = e.clientX + 12; let y = e.clientY + 14; if (x + rect.width > window.innerWidth - pad) {
x = Math.max(pad, e.clientX - rect.width - 10); } if (y + rect.height > window.innerHeight - pad) { y = Math.max(pad, e.clientY - rect.height - 10); } tip.style.left = `${x}px`; tip.style.top = `${y}px`; }
async function copyText(text, okMsg = "已复制到剪贴板") {
  if (!text) { showToast("暂无可复制的内容"); return; }
  if (navigator.clipboard && window.isSecureContext) {
    try { await navigator.clipboard.writeText(text); showToast(okMsg); return; } catch (_) {}
  }
  try {
    const ta = document.createElement("textarea");
    ta.value = text;
    ta.setAttribute("readonly", "");
    ta.style.cssText = "position:fixed;left:-9999px;top:0;opacity:0;";
    document.body.appendChild(ta);
    ta.select();
    ta.setSelectionRange(0, text.length);
    const ok = document.execCommand("copy");
    document.body.removeChild(ta);
    if (ok) { showToast(okMsg); return; }
  } catch (_) {}
  if (!window.__MK_WEB_MODE__) {
    const a = api();
    if (a) {
      try { await a.copy_to_clipboard(text); showToast(okMsg); return; } catch (_) {}
    }
  }
  showToast("复制失败，请检查浏览器权限或手动选中复制");
} const EYE_OPEN_SVG = '<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><path d="M1 12s4-7 11-7 11 7 11 7-4 7-11 7-11-7-11-7z"/><circle cx="12" cy="12" r="3"/></svg>';
const EYE_OFF_SVG = '<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><path d="M17.94 17.94A10.94 10.94 0 0 1 12 19c-7 0-11-7-11-7a21.77 21.77 0 0 1 5.06-5.94"/><path d="M9.9 4.24A9.12 9.12 0 0 1 12 4c7 0 11 7 11 7a21.8 21.8 0 0 1-2.16 3.19"/><line x1="1" y1="1" x2="23" y2="23"/></svg>';
function fmtNextScheduleTime() {
  const now = new Date();
  const next = new Date(now.getTime());
  if (now.getMinutes() >= 5) next.setHours(next.getHours() + 1);
  next.setMinutes(5, 0, 0);
  return `${String(next.getHours()).padStart(2, "0")}:05`;
}
function shortBattleStrategy(raw) {
  const s = String(raw || "默认配置").trim();
  return s.replace(/（[^）]*）/g, "").replace(/\([^)]*\)/g, "").replace(/\s*\/\s*/g, " · ").replace(/\s+/g, " ").trim() || s;
}
function renderHeader() { if (state.icons.logo) { const logoEl = $("app-logo"); if (logoEl) logoEl.src = state.icons.logo; const fav = $("app-favicon"); if (fav && fav.getAttribute("href") !== state.icons.logo) fav.setAttribute("href", state.icons.logo); } const stampIcon = state.icons.reward_icons["陪伴印章"]; if (stampIcon) {
$("header-stamp-icon").src = stampIcon; } const showStamp = Boolean(state.config.show_header_stamp) && state.account.logged_in; const pill = $("stamp-pill"); pill.classList.toggle("hidden", !showStamp);
const limitOn = Boolean(state.config.stamp_limit_enabled);
const thresh = Math.max(0, parseInt(state.config.stamp_limit_threshold, 10) || 2000);
const hasCnt = state.stamp.count !== null && state.stamp.count !== undefined;
const overLimit = Boolean(limitOn && hasCnt && Number(state.stamp.count) >= thresh);
pill.classList.toggle("warn", overLimit);
$("stamp-warn-badge").classList.toggle("hidden", !overLimit);
const capEl = $("stamp-limit-cap");
if (limitOn && !overLimit) {
  capEl.textContent = `/ ${fmtNumComma(thresh)}`;
  capEl.classList.remove("hidden");
  pill.setAttribute("data-tip", `成就自动领取正常进行中（达到 ${fmtNumComma(thresh)} 枚后暂停领成就）`);
} else if (overLimit) {
  capEl.classList.add("hidden");
  pill.setAttribute("data-tip", `当前印章已达上限（${fmtNumComma(thresh)} 枚），已暂停自动领取成就`);
} else {
  capEl.classList.add("hidden");
  pill.setAttribute("data-tip", "点击调整印章控领阈值");
}
if (state.stamp.refreshing) { $("stamp-count").textContent = "…";
$("btn-refresh-stamp").classList.add("spinning"); } else { $("stamp-count").textContent = hasCnt ? fmtNumComma(state.stamp.count) : "--"; $("btn-refresh-stamp").classList.remove("spinning"); } const acc = state.account; $("account-name").textContent = acc.logged_in ? (acc.nickname || "已登录") : "未登录";
$("account-online-dot").classList.toggle("hidden", !acc.logged_in); $("menu-logout").classList.toggle("hidden", !acc.logged_in); if (acc.logged_in && acc.avatar_uri) { $("account-avatar").src = acc.avatar_uri;
$("account-avatar").classList.remove("hidden"); $("account-avatar-fallback").classList.add("hidden"); } else { $("account-avatar").classList.add("hidden"); $("account-avatar-fallback").classList.remove("hidden");
$("account-avatar-fallback").textContent = acc.logged_in ? (acc.nickname || "U")[0] : "?"; } } const CHECK_SVG = '<svg class="act-check-svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round"><polyline points="20 6 9 17 4 12"/></svg>';
function _setActStateSlot(el, mode) {
  if (!el) return;
  if (mode === "running") {
    el.classList.remove("hidden");
    el.innerHTML = '<span class="act-dot-run"></span>';
  } else if (mode === "done") {
    el.classList.remove("hidden");
    el.innerHTML = CHECK_SVG;
  } else {
    el.classList.add("hidden");
    el.innerHTML = "";
  }
}
function renderConsole() { const cfg = state.config; const run = state.run;
const activeTask = run.activeTask || "";
const isWaiting = activeTask === "qmx_waiting";
const isQmx = activeTask === "qmx";
const isMk = activeTask === "magic_knight" || (!activeTask && (run.status === "running" || run.status === "resting"));
const active = isMk || isQmx || isWaiting;
const roundSelect = $("round-mode-select"); const customInput = $("custom-rounds-input"); roundSelect.value = cfg.round_mode || "unlimited_free";
roundSelect.disabled = active; customInput.value = cfg.custom_rounds || 1; customInput.disabled = active; $("custom-rounds-wrap").classList.toggle("hidden", roundSelect.value !== "custom"); syncCustomSelect(roundSelect);
const pillsEl = $("strategy-pills"); const modeLabel = MODE_LABELS[cfg.combat_mode] || "限伤"; let stratLabel = GLOBAL_LABELS[cfg.global_strategy] || "默认"; if (cfg.global_strategy === "custom") {
const sk = SKILL_LABELS[cfg.skill_strategy] || "默认"; const hr = HERO_LABELS[cfg.hero_strategy] || "不切换"; stratLabel = `${sk} · ${hr}`; } const ridVal = cfg.rid ? String(cfg.rid) : "84452"; pillsEl.innerHTML = "";
[modeLabel, stratLabel, `房间 ${ridVal}`].forEach((txt, idx) => { const sp = document.createElement("span"); sp.className = idx === 2 ? "strategy-pill mono" : "strategy-pill"; sp.textContent = txt;
sp.onclick = () => openSettings("strategy"); pillsEl.appendChild(sp); }); const badge = $("run-status-badge"); badge.className = "status-badge";
if (isWaiting) { badge.classList.add("badge-resting"); $("run-status-text").textContent = run.statusText || "夜间休眠 · 预计 10:00 启动全明星"; }
else if (isQmx) { badge.classList.add("badge-running"); $("run-status-text").textContent = run.statusText || "全明星推荐运行中"; }
else if (run.status === "running") { badge.classList.add("badge-running"); $("run-status-text").textContent = run.statusText || (run.roundIdx > 0 ? `运行中 · 第 ${run.roundIdx} 局` : "运行中"); }
else if (run.status === "resting") { badge.classList.add("badge-resting"); $("run-status-text").textContent = run.statusText || "休息中"; }
else if (run.status === "error") { badge.classList.add("badge-error"); $("run-status-text").textContent = run.statusText || "核验失败"; }
else { badge.classList.add("badge-idle"); $("run-status-text").textContent = "未运行"; }
const pendEl = $("pending-task-badge");
if (pendEl) {
  const showPend = isMk && run.pendingTask === "qmx";
  pendEl.classList.toggle("hidden", !showPend);
  if (showPend) pendEl.textContent = "待执行：全明星";
}
const schBadge = $("schedule-badge");
if (schBadge) {
  const showSch = !active && Boolean(cfg.auto_schedule_enabled);
  schBadge.classList.toggle("hidden", !showSch);
  if (showSch) {
    $("schedule-badge-text").textContent = state.scheduleDoneToday
      ? "今日已完成 · 明日 00:05"
      : `定时值守 · 下次 ${fmtNextScheduleTime()}`;
  }
}
$("elapsed-time").textContent = fmtElapsed(run.elapsedSec); const track = $("rest-progress-track"); const fill = $("rest-progress-fill");
if (run.status === "resting" || isWaiting) { track.classList.remove("hidden"); const pct = Math.max(0, Math.min(100, (run.restRatio || 0) * 100)); fill.style.width = `${pct.toFixed(1)}%`; } else { track.classList.add("hidden");
fill.style.width = "0%"; } const actionsEl = $("console-actions"); actionsEl.innerHTML = "";
if (isQmx || isWaiting) {
  const btnStopQmx = document.createElement("button");
  btnStopQmx.className = "btn btn-danger flex-1";
  btnStopQmx.textContent = "停止";
  btnStopQmx.onclick = async () => { btnStopQmx.disabled = true; await api()?.stop_qmx(); };
  actionsEl.append(btnStopQmx);
} else if (isMk && run.status === "resting") {
  const btnSkip = document.createElement("button"); btnSkip.className = "btn btn-secondary flex-1"; btnSkip.textContent = "跳过休息（立即开局）"; btnSkip.onclick = async () => { btnSkip.disabled = true; await api()?.skip_rest(); };
  const btnStop = document.createElement("button"); btnStop.className = "btn btn-danger flex-1"; btnStop.textContent = "强制停止"; btnStop.onclick = async () => { btnStop.disabled = true; await api()?.force_stop(); };
  actionsEl.append(btnSkip, btnStop);
} else if (isMk) {
  const btnAfter = document.createElement("button"); btnAfter.className = "btn btn-secondary flex-1"; btnAfter.textContent = run.stopAfterRequested ? "等待本局结束..." : "本局后停";
  btnAfter.disabled = Boolean(run.stopAfterRequested); btnAfter.onclick = async () => { state.run.stopAfterRequested = true; renderConsole(); await api()?.stop_after_match(); };
  const btnStop = document.createElement("button"); btnStop.className = "btn btn-danger flex-1"; btnStop.textContent = "强制停止"; btnStop.onclick = async () => { btnStop.disabled = true; await api()?.force_stop(); };
  actionsEl.append(btnAfter, btnStop);
} else {
  const runMk = cfg.run_magic_knight !== false;
  const runQmx = Boolean(cfg.run_qmx);
  const noneSelected = !runMk && !runQmx;
  const chkWrap = document.createElement("div"); chkWrap.className = "run-checks-inline";
  const lblMk = document.createElement("label"); lblMk.className = "checkbox-label";
  const inpMk = document.createElement("input"); inpMk.type = "checkbox"; inpMk.id = "chk-run-mk"; inpMk.checked = runMk;
  lblMk.append(inpMk, Object.assign(document.createElement("span"), { textContent: "魔法骑士" }));
  const lblQmx = document.createElement("label"); lblQmx.className = "checkbox-label";
  const inpQmx = document.createElement("input"); inpQmx.type = "checkbox"; inpQmx.id = "chk-run-qmx"; inpQmx.checked = runQmx;
  lblQmx.append(inpQmx, Object.assign(document.createElement("span"), { textContent: "全明星推荐" }));
  const _onToggle = async () => {
    state.config.run_magic_knight = inpMk.checked;
    state.config.run_qmx = inpQmx.checked;
    renderConsole();
    renderRewards();
    await api()?.save_run_selection(inpMk.checked, inpQmx.checked);
  };
  inpMk.onchange = _onToggle;
  inpQmx.onchange = _onToggle;
  chkWrap.append(lblMk, lblQmx);
  const btnStart = document.createElement("button");
  btnStart.className = noneSelected ? "btn btn-disabled flex-1" : "btn btn-primary flex-1";
  btnStart.disabled = noneSelected;
  btnStart.textContent = "开始挂机";
  if (noneSelected) btnStart.title = "请至少选择一项活动";
  btnStart.onclick = handleStartBot;
  actionsEl.append(chkWrap, btnStart);
} } function renderRewards() {
const cfg = state.config || {};
const run = state.run || {};
const activeTask = run.activeTask || "";
const isMkRun = activeTask === "magic_knight" || (!activeTask && (run.status === "running" || run.status === "resting"));
const isQmxRun = activeTask === "qmx";
const isQmxWait = activeTask === "qmx_waiting";
const mkChecked = cfg.run_magic_knight !== false;
const qmxChecked = Boolean(cfg.run_qmx);
const rowMk = $("reward-row-mk"); if (rowMk) rowMk.classList.toggle("dimmed", !mkChecked && !isMkRun);
const rowQmx = $("reward-row-qmx"); if (rowQmx) rowQmx.classList.toggle("dimmed", !qmxChecked && !isQmxRun && !isQmxWait);
const mkDone = Boolean(run.mkExhausted || state.mkExhaustedToday);
_setActStateSlot($("mk-state-dot"), isMkRun ? "running" : (mkDone ? "done" : ""));
$("battle-count").textContent = String(state.stats.battle_count || 0); const flow = $("rewards-flow"); flow.innerHTML = ""; const tot = state.stats.rewards_total || {}; const items = [];
CORE_REWARD_ORDER.forEach((k) => { if ((Number(tot[k]) || 0) > 0) items.push([k, tot[k]]); }); Object.keys(tot)
.sort()
.forEach((k) => { if (!CORE_REWARD_ORDER.includes(k) && (Number(tot[k]) || 0) > 0) { items.push([k, tot[k]]); } }); if (items.length === 0) { const empty = document.createElement("span");
empty.className = "rewards-empty"; empty.textContent = "今日暂无收益"; flow.appendChild(empty); } else { items.forEach(([name, val]) => { const pill = document.createElement("div"); pill.className = "reward-pill";
const formatted = `+${fmtNumComma(val)}`; pill.setAttribute("data-tip", `${name} · 今日新增 ${formatted}`); const iconUri = state.icons.reward_icons[name]; if (iconUri) { const img = document.createElement("img");
img.className = "reward-ico-18"; img.src = iconUri; img.alt = dispRewardName(name); pill.appendChild(img); } else { const lbl = document.createElement("span"); lbl.style.fontSize = "12px";
lbl.style.color = "var(--text-sub)"; lbl.textContent = dispRewardName(name); pill.appendChild(lbl); } const valEl = document.createElement("span"); const rCls = rewardBadgeClass(name); if (rCls) pill.classList.add(rCls); valEl.className = rCls ? `reward-val mono ${rCls}` : "reward-val mono"; valEl.textContent = formatted; pill.appendChild(valEl); flow.appendChild(pill); }); }
// 全明星推荐行
const q = state.qmxState || {};
const maxOk = q.max_success || 20, maxSw = q.max_switches || 15;
const okN = Number(q.ok) || 0, swN = Number(q.switches) || 0;
const qmxDone = Boolean(q.limit_hit || okN >= maxOk || swN >= maxSw);
_setActStateSlot($("qmx-state-dot"), isQmxRun ? "running" : (qmxDone ? "done" : ""));
if ($("qmx-progress-mini")) $("qmx-progress-mini").textContent = `${okN}/${maxOk}`;
if ($("qmx-switch-mini")) $("qmx-switch-mini").textContent = `切房 ${swN}/${maxSw}`;
if ($("qmx-quiet-tag")) $("qmx-quiet-tag").classList.toggle("hidden", !isQmxWait);
const qFlow = $("qmx-rewards-flow");
if (qFlow) {
  qFlow.innerHTML = "";
  const qItems = [];
  if ((Number(q.coins) || 0) > 0) qItems.push(["金币", q.coins, "gold"]);
  if ((Number(q.sticks) || 0) > 0) qItems.push(["星光棒", q.sticks, "star"]);
  if (qItems.length === 0) {
    const empty = document.createElement("span"); empty.className = "rewards-empty"; empty.textContent = "今日暂无收益"; qFlow.appendChild(empty);
  } else {
    qItems.forEach(([name, val, cls]) => {
      const pill = document.createElement("div"); pill.className = `reward-pill ${cls}`;
      const formatted = `+${fmtNumComma(val)}`;
      pill.setAttribute("data-tip", `${name} · 今日新增 ${formatted}`);
      const iconUri = state.icons.reward_icons[name];
      if (iconUri) {
        const img = document.createElement("img"); img.className = "reward-ico-18"; img.src = iconUri; img.alt = name; pill.appendChild(img);
      } else {
        const lbl = document.createElement("span"); lbl.style.fontSize = "12px"; lbl.textContent = name; pill.appendChild(lbl);
      }
      const valEl = document.createElement("span"); valEl.className = `reward-val mono ${cls}`; valEl.textContent = formatted;
      pill.appendChild(valEl); qFlow.appendChild(pill);
    });
  }
} } function renderHudLeft() {
const el = $("hud-left"); const run = state.run; const qh = state.qmxHud || {};
if (run.activeTask === "qmx" && qh.active) {
  const wSec = Math.max(0, parseInt(qh.wait_sec, 10) || 0);
  const wTxt = qh.phase === "snatching" ? "抢包中" : (qh.phase === "loading" ? "切房中" : `${wSec}s`);
  el.innerHTML = `
<div class="hud-metrics">
<div class="hud-item"><span class="hud-lbl">房间</span><span class="hud-val mono">${escapeHtml(qh.rid || "--")}</span></div>
<span class="hud-sep"></span>
<div class="hud-item"><span class="hud-lbl">倒计时</span><span class="hud-val mono">${escapeHtml(wTxt)}</span></div>
<span class="hud-sep"></span>
<div class="hud-item"><span class="hud-lbl">已领</span><span class="hud-val mono">${escapeHtml(`${qh.ok || 0}/${qh.max_success || 20}`)}</span></div>
</div>
`;
} else if (run.hud.active && run.status === "running") { const hpVal = parseFloat(String(run.hud.hp).replace(/[^\d.]/g, "")) || 0; const maxHp = run.hud.maxHp || hpVal;
const hpLow = maxHp > 0 && hpVal / maxHp < 0.3; el.innerHTML = `
<div class="hud-metrics">
<div class="hud-item"><span class="hud-lbl">剩余</span><span class="hud-val mono">${escapeHtml(run.hud.remaining)}</span></div>
<span class="hud-sep"></span>
<div class="hud-item"><span class="hud-lbl">击杀</span><span class="hud-val mono">${escapeHtml(run.hud.kills)}</span></div>
<span class="hud-sep"></span>
<div class="hud-item"><span class="hud-lbl">骑士币</span><span class="hud-val mono">${escapeHtml(run.hud.coins)}</span></div>
<span class="hud-sep"></span>
<div class="hud-item"><span class="hud-lbl">血量</span><span class="hud-val mono ${hpLow ? "hp-low" : "hp-ok"}">${escapeHtml(run.hud.hp)}</span></div>
</div>
`; } else { el.innerHTML = `
<span class="log-title">实时日志</span>
<span class="log-sub">共 ${state.summaryLogs.length} 条</span>
`; } } function escapeHtml(s) { return String(s ?? "")
.replace(/&/g, "&amp;")
.replace(/</g, "&lt;")
.replace(/>/g, "&gt;"); } function createLogLineEl(entry, showTsSeparate = true) { const div = document.createElement("div"); div.className = "log-line"; if (entry.tag) div.classList.add(`log-tag-${entry.tag}`);
if (showTsSeparate && entry.ts) { const tsSpan = document.createElement("span"); tsSpan.className = "log-ts"; tsSpan.textContent = entry.ts; div.appendChild(tsSpan); const bodySpan = document.createElement("span");
bodySpan.textContent = entry.text || ""; div.appendChild(bodySpan); return div; } const raw = entry.text || ""; const m = raw.match(/^(\[\d{2}:\d{2}:\d{2}\])\s*(.*)$/); if (m) {
const tsSpan = document.createElement("span"); tsSpan.className = "log-ts"; tsSpan.textContent = m[1]; div.appendChild(tsSpan); const bodySpan = document.createElement("span"); bodySpan.textContent = m[2];
div.appendChild(bodySpan); } else { div.textContent = raw; } return div; } function renderSummaryLogsFull() { const term = $("summary-terminal"); term.innerHTML = ""; const frag = document.createDocumentFragment();
state.summaryLogs.forEach((entry) => frag.appendChild(createLogLineEl(entry, true))); term.appendChild(frag); if ($("chk-auto-scroll").checked) { term.scrollTop = term.scrollHeight; } renderHudLeft(); }
function appendSummaryLogs(entries) { if (!entries || !entries.length) return; const term = $("summary-terminal"); const frag = document.createDocumentFragment(); entries.forEach((e) => { state.summaryLogs.push(e);
if (state.summaryLogs.length > 300) state.summaryLogs.shift(); frag.appendChild(createLogLineEl(e, true)); }); term.appendChild(frag); while (term.childElementCount > 300) { term.removeChild(term.firstElementChild); }
if ($("chk-auto-scroll").checked) { term.scrollTop = term.scrollHeight; } renderHudLeft(); } function detailMatches(entry) { const lvl = $("detail-level-filter").value;
const kw = ($("detail-search-input").value || "").trim().toLowerCase(); if (lvl !== "all") { if (lvl === "err" && entry.tag !== "err" && entry.tag !== "warn") return false;
if (lvl === "win" && entry.tag !== "win" && entry.tag !== "claim") return false; if (lvl === "pick" && entry.tag !== "pick") return false; if (lvl === "sys" && entry.tag !== "sys") return false;
if (lvl === "dim" && entry.tag !== "dim") return false; } if (kw && !(entry.text || "").toLowerCase().includes(kw)) return false; return true; } function renderDetailLogsFull() { const term = $("detail-terminal");
const kw = ($("detail-search-input").value || "").trim(); const lvl = $("detail-level-filter").value; $("btn-clear-search").classList.toggle("hidden", !kw); const filtered = state.debugLogs.filter(detailMatches);
if (kw || lvl !== "all") { $("detail-log-count").textContent = `匹配 ${filtered.length} / ${state.debugLogs.length} 条`; } else { $("detail-log-count").textContent = `共 ${state.debugLogs.length} / 1000 条`; }
term.innerHTML = ""; if (filtered.length === 0) { const empty = document.createElement("div"); empty.className = "detail-empty"; empty.textContent = "未找到匹配的调试日志"; term.appendChild(empty); return; }
const frag = document.createDocumentFragment(); filtered.forEach((entry) => frag.appendChild(createLogLineEl(entry, false))); term.appendChild(frag); term.scrollTop = term.scrollHeight; }
function appendDetailLogs(entries) { if (!entries || !entries.length) return; entries.forEach((e) => { state.debugLogs.push(e); if (state.debugLogs.length > 1000) state.debugLogs.shift(); });
const settingsOpen = !$("settings-backdrop").classList.contains("hidden"); if (settingsOpen && state.settingsTab === "logs") { const term = $("detail-terminal");
const atBottom = term.scrollHeight - term.scrollTop - term.clientHeight < 36; const frag = document.createDocumentFragment(); entries.forEach((e) => { if (detailMatches(e)) frag.appendChild(createLogLineEl(e, false));
}); term.appendChild(frag); while (term.childElementCount > 1000) { term.removeChild(term.firstElementChild); } const kw = ($("detail-search-input").value || "").trim(); const lvl = $("detail-level-filter").value;
if (!kw && lvl === "all") { $("detail-log-count").textContent = `共 ${state.debugLogs.length} / 1000 条`; } else { $("detail-log-count").textContent = `匹配 ${term.childElementCount} / ${state.debugLogs.length} 条`; }
if (atBottom) term.scrollTop = term.scrollHeight; } } async function handleStartBot() { const mode = $("round-mode-select").value; let customCount = parseInt($("custom-rounds-input").value, 10);
if (mode === "custom" && (!customCount || customCount < 1)) { customCount = 10; $("custom-rounds-input").value = "10"; } const res = await api()?.start_bot(mode, customCount || 1); if (res && !res.ok && res.message) {
await showDialog({ title: res.title || "无法启动", message: res.message, showCancel: false }); } } function syncRhythmControls() {
  const gOn = $("set-gap-enabled").checked, rOn = $("set-rest-enabled").checked;
  $("gap-inputs-wrap").classList.toggle("disabled", !gOn);
  $("rest-inputs-wrap").classList.toggle("disabled", !rOn);
  $("set-gap-min").disabled = !gOn; $("set-gap-max").disabled = !gOn;
  $("set-play-min").disabled = !rOn; $("set-play-max").disabled = !rOn;
  $("set-rest-min").disabled = !rOn; $("set-rest-max").disabled = !rOn;
}
function syncSettingsSubControls() { const g = $("set-global-strategy").value; const locked = g !== "custom";
$("set-skill-strategy").disabled = locked; $("set-hero-strategy").disabled = locked; $("skill-select-wrap").classList.toggle("locked", locked); $("hero-select-wrap").classList.toggle("locked", locked);
$("skill-strategy-label").classList.toggle("muted", locked); $("hero-strategy-label").classList.toggle("muted", locked); syncAllCustomSelects(); updateRulePreview(); } function updateRulePreview() { const g = $("set-global-strategy").value;
const s = $("set-skill-strategy").value; const h = $("set-hero-strategy").value; const mode = document.querySelector("#set-combat-mode .seg-opt.active")?.dataset.val || "limit_dmg";
const modeTxt = mode === "god" ? "无敌" : "限伤"; let text = ""; if (g === "default") { text = `${modeTxt} · 不切英雄，按默认强度选卡，优先稳过与效率。`; } else if (g === "weekly_perm_optimal") {
text = `${modeTxt} · 优先冲周成就 30 场，达标后自动接力永久成就。`; } else { text = `${modeTxt} · 自定义「${SKILL_LABELS[s] || s}」与「${HERO_LABELS[h] || h}」，定向刷成就。`; }
$("rule-preview-text").textContent = text; } function populateSettingsForm() { const cfg = state.config; $("set-rid").value = cfg.rid || ""; const mode = cfg.combat_mode || "limit_dmg";
document.querySelectorAll("#set-combat-mode .seg-opt").forEach((b) => { b.classList.toggle("active", b.dataset.val === mode); }); $("set-global-strategy").value = cfg.global_strategy || "default";
$("set-skill-strategy").value = cfg.skill_strategy || "default"; $("set-hero-strategy").value = cfg.hero_strategy || "default"; syncSettingsSubControls();
const gMin = parseFloat(cfg.gap_min ?? 1) || 0, gMax = parseFloat(cfg.gap_max ?? 3) || 0;
const pMin = parseFloat(cfg.play_min ?? 40) || 0, pMax = parseFloat(cfg.play_max ?? 60) || 0;
const rMin = parseFloat(cfg.rest_min ?? 5) || 0, rMax = parseFloat(cfg.rest_max ?? 20) || 0;
$("set-gap-enabled").checked = gMin > 0 || gMax > 0;
$("set-rest-enabled").checked = (pMin > 0 || pMax > 0) && (rMin > 0 || rMax > 0);
$("set-gap-min").value = gMin > 0 ? gMin : 1; $("set-gap-max").value = gMax > 0 ? gMax : 3;
$("set-play-min").value = pMin > 0 ? pMin : 40; $("set-play-max").value = pMax > 0 ? pMax : 60;
$("set-rest-min").value = rMin > 0 ? rMin : 5; $("set-rest-max").value = rMax > 0 ? rMax : 20;
syncRhythmControls();
$("set-auto-daily").checked = Boolean(cfg.auto_claim_daily); $("set-auto-week-ach").checked = Boolean(cfg.auto_claim_week_ach);
$("set-auto-perm-ach").checked = Boolean(cfg.auto_claim_perm_ach); $("set-stamp-limit").checked = Boolean(cfg.stamp_limit_enabled); $("set-stamp-threshold").value = cfg.stamp_limit_threshold ?? 2000;
$("set-headless").checked = Boolean(cfg.headless_mode); $("set-show-stamp").checked = cfg.show_header_stamp !== false;
$("set-auto-schedule").checked = Boolean(cfg.auto_schedule_enabled);
if ($("set-run-priority")) {
  $("set-run-priority").value = cfg.run_priority === "qmx" ? "qmx" : "magic_knight";
  syncCustomSelect($("set-run-priority"));
}
function syncNotifyProviderUI() {
  const prov = ($("set-notify-provider") && $("set-notify-provider").value) || "serverchan";
  const isQmsg = prov === "qmsg";
  const isPp = prov === "pushplus";
  $("notify-serverchan-fields").classList.toggle("hidden", isQmsg || isPp);
  $("notify-qmsg-fields").classList.toggle("hidden", !isQmsg);
  $("notify-pushplus-fields").classList.toggle("hidden", !isPp);
  $("notify-test-hint").textContent = isPp
    ? "cmcc 为中国移动 5G 消息 ClawBot"
    : (isQmsg ? "每日 500 条 · 每 3 秒最多 1 次" : "免费版每日 5 条额度");
  const enabled = Boolean($("set-notify-enabled").checked);
  $("notify-fields-wrap").classList.toggle("disabled", !enabled);
}
function syncStampLimitInline() {
  const on = Boolean($("set-stamp-limit").checked);
  $("stamp-limit-inline").classList.toggle("disabled", !on);
  $("set-stamp-threshold").disabled = !on;
}
$("set-notify-enabled").checked = cfg.notify_enabled !== false;
$("set-notify-provider").value = (cfg.notify_provider === "qmsg" || cfg.notify_provider === "pushplus") ? cfg.notify_provider : "serverchan";
$("set-notify-sendkey").value = cfg.notify_sendkey || "";
$("set-notify-qmsg-key").value = cfg.notify_qmsg_key || "";
$("set-notify-qmsg-group").value = cfg.notify_qmsg_group || "";
$("set-notify-pushplus-token").value = cfg.notify_pushplus_token || "";
$("set-notify-pushplus-channel").value = cfg.notify_pushplus_channel || "cmcc";
$("set-notify-detail-mode").value = cfg.notify_detail_mode === "brief" ? "brief" : "detail";
$("btn-toggle-sendkey").innerHTML = $("set-notify-sendkey").type === "password" ? EYE_OPEN_SVG : EYE_OFF_SVG;
$("btn-toggle-qmsg-key").innerHTML = $("set-notify-qmsg-key").type === "password" ? EYE_OPEN_SVG : EYE_OFF_SVG;
$("btn-toggle-pushplus-token").innerHTML = $("set-notify-pushplus-token").type === "password" ? EYE_OPEN_SVG : EYE_OFF_SVG;
syncNotifyProviderUI();
syncStampLimitInline();
syncCustomSelect($("set-notify-provider"));
syncCustomSelect($("set-notify-pushplus-channel"));
syncCustomSelect($("set-notify-detail-mode"));
$("set-notify-complete").checked = cfg.notify_on_complete !== false;
$("set-notify-error").checked = cfg.notify_on_error !== false;
const sOpts = cfg.sign_opts || {};
$("set-sign-enabled").checked = Boolean(cfg.sign_enabled);
["client", "yuba", "fanshome", "points", "watchpoints", "stardiscover", "leveltask"].forEach((k) => {
  if ($(`set-sign-${k}`)) $(`set-sign-${k}`).checked = sOpts[k] !== false;
});
function renderQmxStatsUI(qRaw) {
  const q = qRaw || state.qmxState || {};
  const maxOk = q.max_success || 20;
  const maxSw = q.max_switches || 15;
  const prog = $("qmx-stat-progress");
  if (prog) prog.textContent = `${q.ok || 0}/${maxOk} 次 · ${q.switches || 0}/${maxSw} 房`;
  const el = $("qmx-stats-hint");
  if (el) el.textContent = `金币 ${q.coins || 0} · 星光棒 ${q.sticks || 0}`;
  const stEl = $("qmx-status-hint");
  if (stEl) {
    stEl.textContent = q.running
      ? "正在执行切房抢包…"
      : (q.limit_hit ? "今日已达领取上限" : "每小时 05 分自动巡检");
  }
}
function syncQmxFields() {
  const on = Boolean($("set-qmx-enabled") && $("set-qmx-enabled").checked);
  const wrap = $("qmx-opts-wrap");
  if (wrap) wrap.classList.toggle("disabled", !on);
}
if ($("set-sign-star-follow")) $("set-sign-star-follow").checked = Boolean(cfg.sign_star_allow_follow);
if ($("set-qmx-enabled")) $("set-qmx-enabled").checked = Boolean(cfg.qmx_enabled);
const qOpts = cfg.qmx_opts || {};
if ($("set-qmx-max-wait")) $("set-qmx-max-wait").value = qOpts.max_wait_sec ?? 180;
if ($("set-qmx-max-success")) $("set-qmx-max-success").value = qOpts.max_success ?? 20;
if ($("set-qmx-max-switches")) $("set-qmx-max-switches").value = qOpts.max_switches ?? 15;
if ($("set-qmx-prefer-big")) $("set-qmx-prefer-big").checked = qOpts.prefer_big_reward !== false;
if ($("set-qmx-quiet")) $("set-qmx-quiet").checked = qOpts.quiet_enabled !== false;
syncQmxFields();
renderQmxStatsUI();
if ($("sign-status-hint") && state.signState) {
  $("sign-status-hint").textContent = state.signState.signed_today
    ? `今日已完成（${state.signState.last_date || ""}）`
    : "00:05~00:45 早签 · 22 点晚补";
}
const acc = state.account; $("sys-account-val").textContent = acc.logged_in
? `${acc.nickname || "已登录"}${acc.uid ? ` (UID: ${acc.uid})` : ""}`
: "未登录"; $("sys-stamp-val").textContent =
state.stamp.count !== null && state.stamp.count !== undefined
? `${fmtNumComma(state.stamp.count)} 枚`
: "--"; function renderUpdateBadge() {
  const info = state.updateInfo || {};
  const cur = state.appVersion || info.current || "v0.0.15";
  const hasUpd = Boolean(info.has_update && info.latest);
  const url = info.url || "https://github.com/MangoGreenTeaz/MagicKnightBot/releases/latest";
  ["app-version", "about-version"].forEach((id) => {
    const el = $(id);
    if (!el) return;
    el.textContent = hasUpd ? `可更新 ${info.latest}` : cur;
    el.classList.toggle("has-update", hasUpd);
    if (el.tagName === "A") {
      el.href = url;
      el.title = hasUpd
        ? `发现新版本 ${info.latest}（当前 ${cur}），点击前往 GitHub Release 下载`
        : `当前版本 ${cur}`;
    }
  });
  const stEl = $("about-update-status");
  if (stEl) {
    if (info.checking) stEl.textContent = "正在检查…";
    else if (hasUpd) stEl.textContent = `发现新版本 ${info.latest}`;
    else if (info.error) stEl.textContent = "检查失败";
    else if (info.checked_at) stEl.textContent = `已是最新 (${info.checked_at})`;
    else stEl.textContent = "每 30 分钟自动检测";
  }
  const btn = $("btn-check-update");
  if (btn) {
    btn.disabled = Boolean(info.checking);
    btn.textContent = info.checking ? "检查中…" : "检查新版本";
  }
}
const dirEl = $("sys-data-dir"); dirEl.textContent = state.dataDir || ""; dirEl.title = state.dataDir || ""; renderUpdateBadge(); } function switchSettingsTab(tab) { state.settingsTab = tab; document.querySelectorAll("#settings-tabs .seg-tab").forEach((b) => {
b.classList.toggle("active", b.dataset.tab === tab); }); ["strategy", "rhythm", "sign", "qmx", "notify", "system", "logs", "about"].forEach((t) => { const p = $(`tab-pane-${t}`); if (p) p.classList.toggle("active", t === tab); }); const isLogs = tab === "logs";
$("settings-footer-config").classList.toggle("hidden", isLogs); $("settings-footer-logs").classList.toggle("hidden", !isLogs); if (isLogs) { renderDetailLogsFull(); } } function openSettings(defaultTab = "strategy") {
populateSettingsForm(); switchSettingsTab(defaultTab); $("settings-backdrop").classList.remove("hidden"); } function closeSettings() { $("settings-backdrop").classList.add("hidden"); } async function saveSettings() {
const ridRaw = ($("set-rid").value || "").trim(); const isRidValid = !ridRaw || /^[A-Za-z0-9_-]{1,64}$/.test(ridRaw) || /^(?:https?:\/\/)?(?:www\.|m\.)?douyu\.com\/[A-Za-z0-9_-]+/i.test(ridRaw); if (!isRidValid) { await showDialog({ title: "输入错误", message: "请输入纯数字房间号、靓号或 douyu.com 链接（留空则使用默认 84452）", showCancel: false });
return; } const mode = document.querySelector("#set-combat-mode .seg-opt.active")?.dataset.val || "limit_dmg"; const gStrat = $("set-global-strategy").value; let skStrat = $("set-skill-strategy").value;
let hrStrat = $("set-hero-strategy").value; if (gStrat === "default") { skStrat = "default"; hrStrat = "default"; } else if (gStrat === "weekly_perm_optimal") { skStrat = "weekly_perm_optimal";
hrStrat = "achievement_priority"; }
const gOn = $("set-gap-enabled").checked, rOn = $("set-rest-enabled").checked;
const payload = { rid: ridRaw, combat_mode: mode, global_strategy: gStrat, skill_strategy: skStrat, hero_strategy: hrStrat,
gap_min: gOn ? (parseFloat($("set-gap-min").value) || 1) : 0, gap_max: gOn ? (parseFloat($("set-gap-max").value) || 3) : 0,
play_min: rOn ? (parseFloat($("set-play-min").value) || 40) : 0, play_max: rOn ? (parseFloat($("set-play-max").value) || 60) : 0,
rest_min: rOn ? (parseFloat($("set-rest-min").value) || 5) : 0, rest_max: rOn ? (parseFloat($("set-rest-max").value) || 20) : 0, auto_claim_daily: $("set-auto-daily").checked, auto_claim_week_ach: $("set-auto-week-ach").checked, auto_claim_perm_ach: $("set-auto-perm-ach").checked,
stamp_limit_enabled: $("set-stamp-limit").checked, stamp_limit_threshold: Math.max(0, parseInt($("set-stamp-threshold").value, 10) || 0), headless_mode: $("set-headless").checked,
show_header_stamp: $("set-show-stamp").checked, minimize_to_tray: Boolean(state.config.minimize_to_tray), notify_on_stop: Boolean(state.config.notify_on_stop),
notify_enabled: $("set-notify-enabled").checked,
notify_provider: $("set-notify-provider").value || "serverchan",
notify_sendkey: ($("set-notify-sendkey").value || "").trim(),
notify_qmsg_key: ($("set-notify-qmsg-key").value || "").trim(),
notify_qmsg_group: ($("set-notify-qmsg-group").value || "").trim(),
notify_pushplus_token: ($("set-notify-pushplus-token").value || "").trim(),
notify_pushplus_channel: $("set-notify-pushplus-channel").value || "cmcc",
notify_detail_mode: $("set-notify-detail-mode").value === "brief" ? "brief" : "detail",
notify_on_complete: $("set-notify-complete").checked, notify_on_error: $("set-notify-error").checked, auto_schedule_enabled: $("set-auto-schedule").checked,
sign_enabled: Boolean($("set-sign-enabled") && $("set-sign-enabled").checked),
sign_opts: {
  client: Boolean($("set-sign-client") && $("set-sign-client").checked),
  yuba: Boolean($("set-sign-yuba") && $("set-sign-yuba").checked),
  fanshome: Boolean($("set-sign-fanshome") && $("set-sign-fanshome").checked),
  points: Boolean($("set-sign-points") && $("set-sign-points").checked),
  watchpoints: Boolean($("set-sign-watchpoints") && $("set-sign-watchpoints").checked),
  stardiscover: Boolean($("set-sign-stardiscover") && $("set-sign-stardiscover").checked),
  leveltask: Boolean($("set-sign-leveltask") && $("set-sign-leveltask").checked),
},
sign_star_allow_follow: Boolean($("set-sign-star-follow") && $("set-sign-star-follow").checked),
qmx_enabled: Boolean($("set-qmx-enabled") && $("set-qmx-enabled").checked),
run_magic_knight: state.config.run_magic_knight !== false,
run_qmx: Boolean(state.config.run_qmx),
run_priority: ($("set-run-priority") && $("set-run-priority").value === "qmx") ? "qmx" : "magic_knight",
qmx_opts: {
  max_wait_sec: Math.max(30, Math.min(600, parseInt($("set-qmx-max-wait") && $("set-qmx-max-wait").value, 10) || 180)),
  max_success: Math.max(1, Math.min(100, parseInt($("set-qmx-max-success") && $("set-qmx-max-success").value, 10) || 20)),
  max_switches: Math.max(1, Math.min(100, parseInt($("set-qmx-max-switches") && $("set-qmx-max-switches").value, 10) || 15)),
  prefer_big_reward: Boolean($("set-qmx-prefer-big") && $("set-qmx-prefer-big").checked),
  quiet_enabled: Boolean($("set-qmx-quiet") && $("set-qmx-quiet").checked),
}, };
const res = await api()?.save_config(payload); if (res && res.ok === false && res.message) { await showDialog({ title: res.title || "保存失败", message: res.message, showCancel: false }); return; } if (res && res.config) { state.config = res.config; if (typeof res.stamp_warn === "boolean") state.stamp.warn = res.stamp_warn; renderHeader(); renderConsole();
closeSettings(); showToast(res.toast || "设置已保存"); } } function rewardBadgeClass(name) { if (name === "陪伴印章") return "stamp"; if (name === "鱼丸") return "orange"; if (name === "个人额外亲密度buff") return "rose"; return ""; }
function renderRewardFlowBadges(container, rewDict, small = false) { container.innerHTML = ""; const entries = Object.entries(rewDict || {}).filter(([, v]) => (Number(v) || 0) > 0); if (entries.length === 0) {
const empty = document.createElement("span"); empty.style.fontSize = "12px"; empty.style.color = "var(--text-dim)"; empty.textContent = small ? "无奖励" : "暂无收益"; container.appendChild(empty); return; }
entries.sort((a, b) => { const ia = CORE_REWARD_ORDER.indexOf(a[0]); const ib = CORE_REWARD_ORDER.indexOf(b[0]); if (ia !== -1 && ib !== -1) return ia - ib; if (ia !== -1) return -1; if (ib !== -1) return 1;
return a[0].localeCompare(b[0]); }); entries.forEach(([name, val]) => { const badge = document.createElement("span"); badge.className = `${small ? "hist-badge-sm" : "hist-pill"} ${rewardBadgeClass(name)}`.trim();
if (name !== dispRewardName(name)) { badge.setAttribute("data-tip", name); } const ico = state.icons.reward_icons[name]; if (ico) { const img = document.createElement("img"); img.className = "hist-ico-14"; img.src = ico;
img.alt = ""; badge.appendChild(img); } const txt = document.createElement("span"); txt.className = "mono"; txt.textContent = `${dispRewardName(name)} ×${fmtNumComma(val)}`; badge.appendChild(txt);
container.appendChild(badge); }); } function renderHistoryContent() { const st = state.hist.data; if (!st) return; const nick = state.account.logged_in ? state.account.nickname : "当前账号"; const battles = st.battles || [];
const cnt = battles.length; const avgSec = cnt > 0 ? Math.round(battles.reduce((acc, b) => acc + (Number(b.duration_sec) || 0), 0) / cnt) : 0;
$("hist-subtitle").textContent = cnt > 0 ? `${nick} · 共 ${cnt} 场 · 场均 ${fmtDur(avgSec)}` : `${nick} · 共 0 场`; const sel = $("hist-date-select"); sel.innerHTML = ""; (state.hist.dates || []).forEach((d) => {
const opt = document.createElement("option"); opt.value = d; opt.textContent = d; sel.appendChild(opt); }); sel.value = state.hist.date; syncCustomSelect(sel); const idx = state.hist.dates.indexOf(state.hist.date);
$("btn-hist-prev").disabled = idx === -1 || idx >= state.hist.dates.length - 1; $("btn-hist-next").disabled = idx <= 0; const src = state.hist.source; let sumDict = {}; if (src === "all") {
sumDict = st.rewards_total || {}; } else { sumDict = (st.rewards_by_source || {})[src] || {}; } renderRewardFlowBadges($("hist-summary-flow"), sumDict, false); const hdr = $("hist-table-header");
const body = $("hist-table-body"); body.innerHTML = ""; const isClaimView = src === "daily_task" || src === "achievement"; if (isClaimView) { hdr.innerHTML = `
<span class="col-span-2">时间</span>
<span class="col-span-2">来源</span>
<span class="col-span-3">方式</span>
<span class="col-span-5">获得奖励</span>
`; const srcTitle = src === "daily_task" ? "每日任务" : "成就奖励"; const claims = (st.claim_records || []).filter((c) => c.source === src).slice().reverse(); if (claims.length === 0) {
const hasSum = Object.values(sumDict).some((v) => (Number(v) || 0) > 0); const empty = document.createElement("div"); empty.className = "hist-empty"; empty.textContent = hasSum
? `当日已有${srcTitle}累计收益（旧版数据未记录单条流水），请查看上方汇总`
: `${st.is_today ? "今日" : "该日"}暂无${srcTitle}领取记录`; body.appendChild(empty); return; } claims.forEach((rec) => { const row = document.createElement("div"); row.className = "hist-row"; row.innerHTML = `
<span class="col-span-2 mono" style="color:var(--text-body)">${escapeHtml(rec.time || "-")}</span>
<span class="col-span-2" style="font-weight:500;color:var(--text-body)">${srcTitle}</span>
<span class="col-span-3" style="font-size:12px;color:var(--text-muted)">${escapeHtml(rec.trigger || "自动领奖")}</span>
<div class="col-span-5 hist-row-rewards"></div>
`; renderRewardFlowBadges(row.querySelector(".hist-row-rewards"), rec.rewards || {}, true); body.appendChild(row); }); } else { hdr.innerHTML = `
<span class="col-span-1 text-center">序号</span>
<span class="col-span-2">开始</span>
<span class="col-span-2">时长</span>
<span class="col-span-2">策略</span>
<span class="col-span-5">结算奖励</span>
`; if (battles.length === 0) { const empty = document.createElement("div"); empty.className = "hist-empty"; empty.textContent = st.is_today ? "今日暂无对局记录" : "该日暂无对局记录"; body.appendChild(empty); return; }
const total = battles.length; battles.slice().reverse().forEach((b, revIdx) => { const seq = total - revIdx; const row = document.createElement("div"); row.className = "hist-row"; row.innerHTML = `
<span class="col-span-1 text-center mono" style="color:var(--text-dim)">${seq}</span>
<span class="col-span-2 mono" style="color:var(--text-body)">${escapeHtml(b.start_time || "-")}</span>
<span class="col-span-2 mono" style="color:var(--text-body)">${fmtDur(b.duration_sec)}</span>
<span class="col-span-2 hist-strat-cell" title="${escapeHtml(b.config || "默认配置")}">${escapeHtml(shortBattleStrategy(b.config))}</span>
<div class="col-span-5 hist-row-rewards"></div>
`; renderRewardFlowBadges(row.querySelector(".hist-row-rewards"), b.rewards || {}, true); body.appendChild(row); }); } } async function loadBattleHistory(dateStr = "") {
const res = await api()?.get_battle_history(dateStr); if (!res) return; state.hist.dates = res.dates || []; state.hist.date = res.date || ""; state.hist.data = res.stats || {}; renderHistoryContent(); }
async function openBattleHistory() { state.hist.source = "all"; document.querySelectorAll("#hist-source-tabs .seg-opt").forEach((b) => { b.classList.toggle("active", b.dataset.src === "all"); });
await loadBattleHistory(""); $("history-backdrop").classList.remove("hidden"); } window.__onBackendBatch = function (batch) { if (!batch) return; if (batch.clear_stamp_warn) { state.stamp.warn = false;
state.summaryLogs = state.summaryLogs.filter((e) => !(e.text || "").includes("[印章控领] ⚠️")); renderSummaryLogsFull(); renderHeader(); } if (batch.summary_logs && batch.summary_logs.length) {
const hasWarn = batch.summary_logs.some((e) => (e.text || "").includes("[印章控领] ⚠️")); if (hasWarn) { state.stamp.warn = true; renderHeader(); } if (batch.summary_logs.some((e) => (e.text || "").includes("每日体力已用完"))) { state.mkExhaustedToday = true; state.run.mkExhausted = true; renderRewards(); } appendSummaryLogs(batch.summary_logs); }
if (batch.debug_logs && batch.debug_logs.length) { appendDetailLogs(batch.debug_logs); } if (batch.status) { Object.assign(state.run, batch.status); if (typeof batch.status.mkExhausted === "boolean") state.mkExhaustedToday = batch.status.mkExhausted; renderConsole(); renderRewards(); renderHudLeft(); } if (batch.stats) {
const prevStamp = state.stamp.count; state.stats = batch.stats.stats || state.stats; if (batch.stats.stamp_count !== undefined) { state.stamp.count = batch.stats.stamp_count; }
if (typeof batch.stats.stamp_warn === "boolean") { state.stamp.warn = batch.stats.stamp_warn; } state.stamp.refreshing = false; renderHeader(); renderRewards();
if (prevStamp !== null && state.stamp.count !== null && prevStamp !== state.stamp.count) { const el = $("stamp-count"); el.classList.add("flash"); setTimeout(() => el.classList.remove("flash"), 1400); } }
if (batch.account) { state.account = batch.account; renderHeader(); } if (typeof batch.schedule_done_today === "boolean") { state.scheduleDoneToday = batch.schedule_done_today; renderConsole(); } if (batch.qr_login) { renderQrLoginState(batch.qr_login); } if (batch.claim_done === "daily") { state.claimingDaily = false; const btn = $("btn-claim-daily"); btn.disabled = false;
btn.querySelector("span").textContent = "领取每日任务"; } else if (batch.claim_done === "ach") { state.claimingAch = false; const btn = $("btn-claim-ach"); btn.disabled = false;
btn.querySelector("span").textContent = "领取成就奖励"; } if (batch.sign_state) { state.signState = batch.sign_state; } if (batch.update_info) { state.updateInfo = batch.update_info; const info = state.updateInfo; const cur = state.appVersion || info.current || "v0.0.15"; const hasUpd = Boolean(info.has_update && info.latest); const url = info.url || "https://github.com/MangoGreenTeaz/MagicKnightBot/releases/latest"; ["app-version", "about-version"].forEach((id) => { const el = $(id); if (!el) return; el.textContent = hasUpd ? `可更新 ${info.latest}` : cur; el.classList.toggle("has-update", hasUpd); if (el.tagName === "A") { el.href = url; el.title = hasUpd ? `发现新版本 ${info.latest}（当前 ${cur}），点击前往 GitHub Release 下载` : `当前版本 ${cur}`; } }); const stEl = $("about-update-status"); if (stEl) { if (info.checking) stEl.textContent = "正在检查…"; else if (hasUpd) stEl.textContent = `发现新版本 ${info.latest}`; else if (info.error) stEl.textContent = "检查失败"; else if (info.checked_at) stEl.textContent = `已是最新 (${info.checked_at})`; else stEl.textContent = "每 30 分钟自动检测"; } const btn = $("btn-check-update"); if (btn) { btn.disabled = Boolean(info.checking); btn.textContent = info.checking ? "检查中…" : "检查新版本"; } } if (batch.qmx_hud) { state.qmxHud = batch.qmx_hud; renderHudLeft(); } if (batch.qmx_state) { state.qmxState = batch.qmx_state; const q = batch.qmx_state; const qp = $("qmx-stat-progress"); if (qp) qp.textContent = `${q.ok || 0}/${q.max_success || 20} 次 · ${q.switches || 0}/${q.max_switches || 15} 房`; const qe = $("qmx-stats-hint"); if (qe) qe.textContent = `金币 ${q.coins || 0} · 星光棒 ${q.sticks || 0}`; const qs = $("qmx-status-hint"); if (qs) qs.textContent = q.running ? "正在执行切房抢包…" : (q.limit_hit ? "今日已达领取上限" : "每小时 05 分自动巡检"); renderRewards(); } if (batch.push_test_done) { resetTestPushButtons(); } if (batch.sign_state) { state.signState = batch.sign_state; if ($("sign-status-hint")) { $("sign-status-hint").textContent = state.signState.signed_today ? `今日已完成（${state.signState.last_date || ""}）` : "每日首次定时检查时自动执行"; } } if (batch.sign_done) { ["btn-quick-sign", "btn-run-sign-now"].forEach((id) => { const b = $(id); if (!b) return; b.disabled = false; const sp = b.querySelector("span"); if (sp) sp.textContent = id === "btn-quick-sign" ? "一键签到" : "立即签到"; }); } if (batch.toast) { showToast(batch.toast); } if (batch.dialog) {
showDialog({ title: batch.dialog.title || "提示", message: batch.dialog.message || "", showCancel: false }); } }; let _welcomeManual = false;
function openWelcomeModal(manual = false) {
  _welcomeManual = Boolean(manual);
  const vw = $("welcome-version");
  if (vw) vw.textContent = state.appVersion || "v0.0.15";
  const bx = $("btn-welcome-x");
  if (bx) bx.classList.toggle("hidden", !_welcomeManual);
  const bd = $("welcome-backdrop");
  if (bd) bd.classList.remove("hidden");
}
async function closeWelcomeModal(ack = false) {
  const bd = $("welcome-backdrop");
  if (bd) bd.classList.add("hidden");
  if (ack && !_welcomeManual) {
    try { await api()?.ack_welcome(); } catch (_) {}
  }
}
function bindEvents() { initTooltips(); initCustomSelects(); $("btn-account").onclick = (e) => { e.stopPropagation();
$("account-menu").classList.toggle("hidden"); }; document.addEventListener("click", () => { $("account-menu").classList.add("hidden"); }); let _qrPollTimer = null;
function stopQrPoll() { if (_qrPollTimer) { clearInterval(_qrPollTimer); _qrPollTimer = null; } }
function closeQrModal() { stopQrPoll(); $("qr-backdrop").classList.add("hidden"); }
function renderQrLoginState(st) {
  if (!st || !$("qr-backdrop")) return;
  const img = $("qr-img"), ph = $("qr-placeholder"), pill = $("qr-status-pill");
  if (st.image_uri) { img.src = st.image_uri; img.classList.remove("hidden"); ph.classList.add("hidden"); }
  else { img.classList.add("hidden"); ph.classList.remove("hidden"); }
  pill.textContent = st.message || "正在等待扫码…";
  pill.className = "qr-status-pill";
  if (st.status === "success") {
    pill.classList.add("ok");
    showToast(`登录成功：${st.nickname || st.uid || ""}`);
    stopQrPoll();
    setTimeout(() => $("qr-backdrop").classList.add("hidden"), 900);
  } else if (st.status === "scanned") {
    pill.classList.add("ok");
  } else if (st.status === "expired") {
    pill.classList.add("warn");
  } else if (st.status === "error") {
    pill.classList.add("err");
    stopQrPoll();
  } else if (st.status === "cancelled") {
    closeQrModal();
  }
}
function openQrModal(initSt) {
  $("qr-backdrop").classList.remove("hidden");
  renderQrLoginState(initSt || { status: "starting", message: "正在启动无头浏览器并加载斗鱼登录页…", image_uri: "" });
  stopQrPoll();
  _qrPollTimer = setInterval(async () => {
    if ($("qr-backdrop").classList.contains("hidden")) { stopQrPoll(); return; }
    try {
      const st = await api()?.get_qr_login_state();
      if (st && st.status && st.status !== "idle") renderQrLoginState(st);
    } catch (_) {}
  }, 1500);
}
$("btn-qr-x").onclick = async () => { closeQrModal(); await api()?.cancel_qr_login(); };
$("btn-qr-cancel").onclick = async () => { closeQrModal(); await api()?.cancel_qr_login(); };
$("btn-qr-refresh").onclick = async () => {
  renderQrLoginState({ status: "starting", message: "正在刷新登录二维码…", image_uri: "" });
  const res = await api()?.refresh_qr_login();
  if (res && !res.ok && res.message) renderQrLoginState({ status: "error", message: res.message, image_uri: "" });
};
$("menu-login").onclick = async () => {
  $("account-menu").classList.add("hidden");
  const res = await api()?.trigger_douyu_login();
  if (res && res.mode === "qr") { openQrModal(res.state); return; }
  if (res && res.message) showToast(res.message);
}; $("menu-logout").onclick = async () => {
$("account-menu").classList.add("hidden"); const ok = await showDialog({ title: "退出登录", message: "确定退出当前斗鱼账号并清除本机登录态吗？" }); if (!ok) return; const res = await api()?.logout_account(); if (res && res.account) {
state.account = res.account; state.stamp.count = null; state.stamp.warn = false; renderHeader(); if (res.stats) { state.stats = res.stats; renderRewards(); } showToast("已退出登录"); } else if (res && res.message) {
await showDialog({ title: "提示", message: res.message, showCancel: false }); } }; $("stamp-pill-main").onclick = () => openSettings("rhythm"); $("btn-refresh-stamp").onclick = async (e) => { e.stopPropagation();
const now = Date.now(); if (state.stamp.refreshing || now < state.stamp.cooldownUntil) { showToast("刷新太频繁，请稍候再试"); return; } state.stamp.refreshing = true; state.stamp.cooldownUntil = now + 3000; renderHeader();
await api()?.refresh_stamp_balance(); }; const _runSignNow = async () => {
  const btns = ["btn-quick-sign", "btn-run-sign-now"].map((id) => $(id)).filter(Boolean);
  btns.forEach((b) => { b.disabled = true; const sp = b.querySelector("span"); if (sp) sp.textContent = "签到中..."; });
  try {
    const res = await api()?.run_daily_sign();
    if (res && !res.async) {
      btns.forEach((b) => { b.disabled = false; const sp = b.querySelector("span"); if (sp) sp.textContent = b.id === "btn-quick-sign" ? "一键签到" : "立即签到"; });
      showToast((res && res.message) || "签到未启动");
    }
  } catch (e) {
    btns.forEach((b) => { b.disabled = false; const sp = b.querySelector("span"); if (sp) sp.textContent = b.id === "btn-quick-sign" ? "一键签到" : "立即签到"; });
    showToast("签到请求异常");
  }
};
if ($("btn-quick-sign")) $("btn-quick-sign").onclick = _runSignNow;
if ($("btn-run-sign-now")) $("btn-run-sign-now").onclick = _runSignNow;
if ($("btn-check-update")) {
  $("btn-check-update").onclick = async () => {
    const btn = $("btn-check-update");
    btn.disabled = true; btn.textContent = "检查中…";
    if ($("about-update-status")) $("about-update-status").textContent = "正在检查…";
    try { await api()?.check_for_update(); } catch (_) { btn.disabled = false; btn.textContent = "检查新版本"; }
  };
}
["app-version", "about-version"].forEach((id) => {
  const el = $(id);
  if (el && el.tagName === "A") {
    el.addEventListener("click", (e) => {
      if (!el.classList.contains("has-update")) e.preventDefault();
    });
  }
});
$("btn-open-settings").onclick = () => openSettings("strategy"); $("round-mode-select").onchange = async () => { const mode = $("round-mode-select").value;
state.config.round_mode = mode; renderConsole(); await api()?.save_round_config(mode, parseInt($("custom-rounds-input").value, 10) || 1); }; $("custom-rounds-input").onchange = async () => {
const cnt = Math.max(1, parseInt($("custom-rounds-input").value, 10) || 1); $("custom-rounds-input").value = cnt; state.config.custom_rounds = cnt; await api()?.save_round_config($("round-mode-select").value, cnt); };
$("btn-battle-history").onclick = openBattleHistory; if ($("btn-qmx-summary")) $("btn-qmx-summary").onclick = () => openSettings("qmx"); $("btn-copy-summary").onclick = () => { const txt = state.summaryLogs.map((e) => (e.ts ? `${e.ts}  ${e.text}` : e.text)).join("\n"); copyText(txt, "已复制主界面运行日志"); };
$("btn-detail-logs").onclick = () => openSettings("logs"); $("btn-clear-summary").onclick = async () => { state.summaryLogs = []; renderSummaryLogsFull(); await api()?.clear_summary_logs(); };
$("btn-close-settings").onclick = closeSettings; $("btn-cancel-settings").onclick = closeSettings; $("btn-close-detail-logs").onclick = closeSettings; $("btn-save-settings").onclick = saveSettings;
$("btn-reset-defaults").onclick = async () => { const ok = await showDialog({ title: "恢复默认设置", message: "确定将全部配置恢复为出厂默认值吗？" }); if (!ok) return; const res = await api()?.reset_default_config(); if (res && res.config) {
state.config = res.config; populateSettingsForm(); renderHeader(); renderConsole(); showToast("已恢复默认设置"); } }; document.querySelectorAll("#settings-tabs .seg-tab").forEach((b) => {
b.onclick = () => switchSettingsTab(b.dataset.tab); }); document.querySelectorAll("#set-combat-mode .seg-opt").forEach((b) => { b.onclick = () => {
document.querySelectorAll("#set-combat-mode .seg-opt").forEach((x) => x.classList.remove("active")); b.classList.add("active"); updateRulePreview(); }; }); $("set-global-strategy").onchange = () => {
const g = $("set-global-strategy").value; if (g === "default") { $("set-skill-strategy").value = "default"; $("set-hero-strategy").value = "default"; } else if (g === "weekly_perm_optimal") {
$("set-skill-strategy").value = "weekly_perm_optimal"; $("set-hero-strategy").value = "achievement_priority"; } syncSettingsSubControls(); }; $("set-skill-strategy").onchange = updateRulePreview;
$("set-hero-strategy").onchange = updateRulePreview; $("set-gap-enabled").onchange = syncRhythmControls; $("set-rest-enabled").onchange = syncRhythmControls; const warnCustomLock = (wrapId) => { $(wrapId).onclick = async () => { if ($("set-global-strategy").value !== "custom") { await showDialog({ title: "策略已锁定",
message: "请先将「全局策略」切换为「自定义」，再单独调整下方选项。", showCancel: false, }); } }; }; warnCustomLock("skill-select-wrap"); warnCustomLock("hero-select-wrap"); const fmtRewardSummary = (rew) => {
  const parts = Object.entries(rew || {}).filter(([, v]) => Number(v) > 0).map(([k, v]) => `${dispRewardName(k)} ×${fmtNumComma(v)}`);
  return parts.length ? parts.join("、") : "奖励";
};
const handleClaimWithPreview = async (kind) => {
  const isDaily = kind === "daily";
  const flagKey = isDaily ? "claimingDaily" : "claimingAch";
  const btn = $(isDaily ? "btn-claim-daily" : "btn-claim-ach");
  const defaultTxt = isDaily ? "领取每日任务" : "领取成就奖励";
  const titleTxt = isDaily ? "确认领取每日任务奖励" : "确认领取成就奖励";
  if (state[flagKey]) return;
  state[flagKey] = true; btn.disabled = true; btn.querySelector("span").textContent = "查询中...";
  const resetBtn = () => { state[flagKey] = false; btn.disabled = false; btn.querySelector("span").textContent = defaultTxt; };
  try {
    const prev = await api()?.preview_claimable_rewards(kind);
    if (!prev || !prev.ok) { resetBtn(); showToast((prev && prev.message) || "查询可领奖励失败"); return; }
    if (!prev.count) { resetBtn(); showToast(isDaily ? "当前无未领取的任务奖励" : "当前无未领取的成就奖励"); return; }
    const lines = [`检测到 ${prev.count} 项可领取奖励：`, `预计总计：${fmtRewardSummary(prev.total_rewards)}`, ""];
    (prev.items || []).slice(0, 8).forEach((it) => { lines.push(`• ${it.title}：${fmtRewardSummary(it.rewards)}`); });
    if ((prev.items || []).length > 8) lines.push(`… 其余 ${prev.items.length - 8} 项`);
    const confirmed = await showDialog({ title: titleTxt, message: lines.join("\n"), confirmText: "确认领取", cancelText: "取消" });
    if (!confirmed) { resetBtn(); return; }
    btn.querySelector("span").textContent = "领取中...";
    const res = isDaily ? await api()?.claim_daily_tasks() : await api()?.claim_achievements();
    if (res && res.immediate_done) { resetBtn(); if (res.message) showToast(res.message); }
  } catch (_) { resetBtn(); showToast("查询或领取失败，请重试"); }
};
$("btn-claim-daily").onclick = () => handleClaimWithPreview("daily");
$("btn-claim-ach").onclick = () => handleClaimWithPreview("ach");
if ($("btn-welcome-ack")) $("btn-welcome-ack").onclick = () => closeWelcomeModal(true);
if ($("btn-welcome-x")) $("btn-welcome-x").onclick = () => closeWelcomeModal(false);
if ($("btn-welcome-star")) $("btn-welcome-star").onclick = () => api()?.open_github_repo();
if ($("welcome-backdrop")) {
  $("welcome-backdrop").addEventListener("click", (e) => {
    if (_welcomeManual && e.target === $("welcome-backdrop")) closeWelcomeModal(false);
  });
}
if ($("btn-open-welcome")) $("btn-open-welcome").onclick = () => openWelcomeModal(true);
$("btn-open-dir").onclick = () => api()?.open_data_dir();
$("schedule-badge").onclick = () => openSettings("system");
$("set-stamp-limit").onchange = () => {
  const on = Boolean($("set-stamp-limit").checked);
  $("stamp-limit-inline").classList.toggle("disabled", !on);
  $("set-stamp-threshold").disabled = !on;
};
$("set-notify-enabled").onchange = () => {
  $("notify-fields-wrap").classList.toggle("disabled", !$("set-notify-enabled").checked);
};
if ($("set-qmx-enabled")) {
  $("set-qmx-enabled").onchange = () => {
    const wrap = $("qmx-opts-wrap");
    if (wrap) wrap.classList.toggle("disabled", !$("set-qmx-enabled").checked);
  };
}
$("set-notify-provider").onchange = () => {
  const prov = $("set-notify-provider").value || "serverchan";
  const isQmsg = prov === "qmsg";
  const isPp = prov === "pushplus";
  $("notify-serverchan-fields").classList.toggle("hidden", isQmsg || isPp);
  $("notify-qmsg-fields").classList.toggle("hidden", !isQmsg);
  $("notify-pushplus-fields").classList.toggle("hidden", !isPp);
  $("notify-test-hint").textContent = isPp
    ? "cmcc 为中国移动 5G 消息 ClawBot"
    : (isQmsg ? "每日 500 条 · 每 3 秒最多 1 次" : "免费版每日 5 条额度");
};
$("btn-toggle-sendkey").onclick = () => {
  const inp = $("set-notify-sendkey"); const show = inp.type === "password";
  inp.type = show ? "text" : "password";
  $("btn-toggle-sendkey").innerHTML = show ? EYE_OFF_SVG : EYE_OPEN_SVG;
};
$("btn-toggle-qmsg-key").onclick = () => {
  const inp = $("set-notify-qmsg-key"); const show = inp.type === "password";
  inp.type = show ? "text" : "password";
  $("btn-toggle-qmsg-key").innerHTML = show ? EYE_OFF_SVG : EYE_OPEN_SVG;
};
$("btn-toggle-pushplus-token").onclick = () => {
  const inp = $("set-notify-pushplus-token"); const show = inp.type === "password";
  inp.type = show ? "text" : "password";
  $("btn-toggle-pushplus-token").innerHTML = show ? EYE_OFF_SVG : EYE_OPEN_SVG;
};
const _setTestPushBusy = (busy) => {
  ["btn-test-notify-sc", "btn-test-notify-qmsg", "btn-test-notify-pp"].forEach((id) => {
    const b = $(id); if (!b) return;
    b.disabled = busy;
    const sp = b.querySelector("span");
    if (sp) sp.textContent = busy ? "发送中..." : "测试推送";
  });
};
let _testPushTimer = null;
window.resetTestPushButtons = () => {
  if (_testPushTimer) { clearTimeout(_testPushTimer); _testPushTimer = null; }
  _setTestPushBusy(false);
};
const _handleTestPush = async () => {
  const prov = $("set-notify-provider").value || "serverchan";
  const isQmsg = prov === "qmsg";
  const isPp = prov === "pushplus";
  const tip = isPp
    ? "将通过 PushPlus 发送 1 条测试消息，确定继续吗？"
    : (isQmsg
      ? "将通过 Qmsg酱向你的 QQ 发送 1 条测试消息（每日 500 条额度），确定继续吗？"
      : "将通过 Server酱发送 1 条测试消息（消耗当日 1 条免费额度），确定继续吗？");
  const ok = await showDialog({ title: "确认发送测试通知", message: tip, confirmText: "发送测试", cancelText: "取消" });
  if (!ok) return;
  _setTestPushBusy(true);
  if (_testPushTimer) clearTimeout(_testPushTimer);
  _testPushTimer = setTimeout(() => _setTestPushBusy(false), 15000);
  try {
    const res = await api()?.test_push_notification(
      ($("set-notify-sendkey").value || "").trim(),
      prov,
      ($("set-notify-qmsg-key").value || "").trim(),
      ($("set-notify-qmsg-group").value || "").trim(),
      ($("set-notify-pushplus-token").value || "").trim(),
      $("set-notify-pushplus-channel").value || "cmcc",
    );
    if (res && !res.async) {
      window.resetTestPushButtons();
      const ppCh = ($("set-notify-pushplus-channel") && $("set-notify-pushplus-channel").value) || "cmcc";
      const okTip = isPp
        ? (ppCh === "cmcc" ? "测试通知已发送，请查收 5G 消息" : "测试通知已发送，请查收微信")
        : (isQmsg ? "测试通知已发送，请查收 QQ" : "测试通知已发送，请查收微信");
      if (res.ok) showToast(okTip);
      else showToast((res && res.message) || "发送失败，请检查密钥配置");
    }
  } catch (_) {
    window.resetTestPushButtons();
    showToast("测试推送调用失败");
  }
};
$("btn-test-notify-sc").onclick = _handleTestPush;
$("btn-test-notify-qmsg").onclick = _handleTestPush;
$("btn-test-notify-pp").onclick = _handleTestPush;
$("btn-shot-x").onclick = () => $("shot-backdrop").classList.add("hidden");
$("btn-shot-close").onclick = () => $("shot-backdrop").classList.add("hidden");
$("btn-view-timeout-shot").onclick = async () => {
  const res = await api()?.get_timeout_screenshot();
  if (!res || !res.ok) { showToast((res && res.message) || "读取诊断截图失败"); return; }
  if (!res.exists || !res.image_uri) { showToast("暂无超时诊断截图（logs/open_panel_timeout.png）"); return; }
  $("shot-img").src = res.image_uri;
  const kb = Math.max(1, Math.round((Number(res.size_bytes) || 0) / 1024));
  $("shot-meta").textContent = `${res.updated_at || ""} · ${kb} KB`;
  $("shot-backdrop").classList.remove("hidden");
};
$("detail-level-filter").onchange = renderDetailLogsFull; $("detail-search-input").oninput = renderDetailLogsFull;
$("btn-clear-search").onclick = () => { $("detail-search-input").value = ""; renderDetailLogsFull(); }; $("btn-clear-detail-logs").onclick = async () => { state.debugLogs = []; renderDetailLogsFull();
await api()?.clear_debug_logs(); showToast("已清空详细调试日志"); }; $("btn-copy-detail-logs").onclick = () => { const txt = state.debugLogs.filter(detailMatches).map((e) => e.text).join("\n"); copyText(txt, "已复制当前筛选的调试日志"); };
$("btn-export-detail-logs").onclick = async () => { const txt = state.debugLogs.filter(detailMatches).map((e) => e.text).join("\n"); const res = await api()?.export_debug_logs(txt);
if (res && res.ok) showToast(`已导出日志：${res.path}`); }; $("btn-close-history").onclick = () => $("history-backdrop").classList.add("hidden");
$("btn-hist-close-bottom").onclick = () => $("history-backdrop").classList.add("hidden"); $("hist-date-select").onchange = () => loadBattleHistory($("hist-date-select").value); $("btn-hist-prev").onclick = async () => {
const idx = state.hist.dates.indexOf(state.hist.date); if (idx !== -1 && idx < state.hist.dates.length - 1) { const d = state.hist.dates[idx + 1]; await loadBattleHistory(d); showToast(`已切换至 ${d} 的战报记录`); } };
$("btn-hist-next").onclick = async () => { const idx = state.hist.dates.indexOf(state.hist.date); if (idx > 0) { const d = state.hist.dates[idx - 1]; await loadBattleHistory(d); showToast(`已切换至 ${d} 的战报记录`); } };
document.querySelectorAll("#hist-source-tabs .seg-opt").forEach((b) => { b.onclick = () => { state.hist.source = b.dataset.src; document.querySelectorAll("#hist-source-tabs .seg-opt").forEach((x) => {
x.classList.toggle("active", x === b); }); renderHistoryContent(); }; }); document.addEventListener("keydown", (e) => { if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "l") { e.preventDefault();
openSettings("logs"); } else if (e.key === "Escape") { if (_openCs) { closeCustomSelects(); } else if (!$("welcome-backdrop").classList.contains("hidden")) { if (_welcomeManual) closeWelcomeModal(false); } else if (!$("dialog-backdrop").classList.contains("hidden")) { $("btn-dialog-cancel").click(); } else if (!$("settings-backdrop").classList.contains("hidden")) {
closeSettings(); } else if (!$("history-backdrop").classList.contains("hidden")) { $("history-backdrop").classList.add("hidden"); } else if (!$("shot-backdrop").classList.contains("hidden")) { $("shot-backdrop").classList.add("hidden"); } else if (!$("qr-backdrop").classList.contains("hidden")) { $("btn-qr-cancel").click(); } } }); } async function init() { bindEvents(); const a = api(); if (!a) return;
const initData = await a.get_init_state(); if (!initData) return; if (initData.version) state.appVersion = initData.version; if (initData.update_info) state.updateInfo = initData.update_info; if (initData.version && $("app-version")) $("app-version").textContent = initData.version; state.config = initData.config || {}; state.account = initData.account || state.account; state.stamp.count = initData.stamp_count;
state.stamp.warn = Boolean(initData.stamp_warn); state.scheduleDoneToday = Boolean(initData.schedule_done_today); state.signState = initData.sign_state || null; state.qmxState = initData.qmx_state || null; state.stats = initData.stats || state.stats; state.icons = initData.icons || state.icons; state.dataDir = initData.data_dir || "";
state.summaryLogs = initData.summary_logs || []; state.debugLogs = initData.debug_logs || [];
state.qmxHud = initData.qmx_hud || null;
state.mkExhaustedToday = Boolean(initData.mk_exhausted_today);
if (state.updateInfo && state.updateInfo.has_update && state.updateInfo.latest) {
  const el = $("app-version");
  if (el) { el.textContent = `可更新 ${state.updateInfo.latest}`; el.classList.add("has-update"); el.href = state.updateInfo.url || "https://github.com/MangoGreenTeaz/MagicKnightBot/releases/latest"; el.title = `发现新版本 ${state.updateInfo.latest}（当前 ${state.appVersion || "v0.0.15"}），点击前往 GitHub Release 下载`; }
}
if (window.__MK_WEB_MODE__) {
  const hlRow = $("set-headless") && $("set-headless").closest(".pref-row");
  if (hlRow) hlRow.classList.add("hidden");
  if ($("btn-open-dir")) $("btn-open-dir").classList.add("hidden");
}
renderHeader(); renderConsole(); renderRewards(); renderSummaryLogsFull();
if (initData.show_welcome) openWelcomeModal(false); }
if (window.pywebview && window.pywebview.api) {
  init();
} else if (window.__MK_WEB_MODE__) {
  let _evSeq = 0;
  const _httpApi = new Proxy({}, {
    get: (_, prop) => async (...args) => {
      const r = await fetch(`/api/${String(prop)}`, {
        method: "POST", credentials: "same-origin",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ args }),
      });
      if (!r.ok) return { ok: false, message: `HTTP ${r.status}` };
      const j = await r.json();
      return j.result;
    },
  });
  window.pywebview = { api: _httpApi };
  const _pollEvents = async () => {
    try {
      const r = await fetch(`/api/events?since=${_evSeq}`, { credentials: "same-origin" });
      if (r.ok) {
        const j = await r.json();
        if (typeof j.seq === "number") _evSeq = j.seq;
        (j.batches || []).forEach((b) => window.__onBackendBatch && window.__onBackendBatch(b));
      }
    } catch (_) {}
    setTimeout(_pollEvents, 500);
  };
  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", () => { init(); _pollEvents(); });
  } else {
    init(); _pollEvents();
  }
} else {
  window.addEventListener("pywebviewready", init);
}
})();
