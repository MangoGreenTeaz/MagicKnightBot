# -*- coding: utf-8 -*-
"""Cocos H5 游戏运行时注入 JS 脚本（从 bot.py 拆分独立维护）。"""

# ---------------- 注入的走位 bot ----------------
# 策略：出现即拾取（用户要求：经验宝石绿/红出现就立刻去吃，血瓶/磁铁同吃）
#   1) 找 800 内最近的掉落物(dropProp)作为目标，全力奔袭
#   2) 仅被贴身(<150)或近(<330)敌人威胁时叠加逃逸向量，避免撞怪掉血
#   3) 升级/其它弹窗打开（游戏暂停）时停走
MOVE_BOT_JS = r"""(opt) => { if (window.__BOT__) clearInterval(window.__BOT__); const G = window.__BOT_STATE = {dir:{x:0,y:0}, smooth:{x:0,y:0}, battles:0, notes:[], bprev:{}, bullets:[], lastBulletScan:0, god: !!(opt && opt.god)};
const find = (pred) => { const r=[]; const w=n=>{ if(!n||!n.components) return; for(const c of n.components) if(pred(c)) r.push(c); for(const ch of (n.children||[])) w(ch); };
const s=cc.director.getScene(); if(s) w(s); return r; }; const getFight = () => find(c=>c.__classname__==='fight')[0] || null; window.__BOT_HELPERS = {find, getFight};
const SKIP_CLS = {'enemy':1, 'player':1, 'fight':1, 'dropProp':1, 'gameAnimation':1, 'animExt':1, 'colliderExt':1, 'rvo':1}; const RE_CHEST  = /box|chest/i; const RE_MAGNET = /pickup|magnet/i;
const RE_HEAL   = /healpotion|heal_potion/i; const RE_RARE   = /firejet|fire_jet|chip|buff/i; window.__BOT__ = setInterval(() => { try {
const f = getFight(); if (!f) { G.dir.x=0; G.dir.y=0; G.smooth.x=0; G.smooth.y=0; G.fight=false; return; } G.fight = true; const now = Date.now(); const pp = f.player.node.worldPosition; const pUid2 = f.player.uid;
const scanBullets = !G.god && (now - G.lastBulletScan > 100 || !G.bullets); if (scanBullets) G.lastBulletScan = now; let popOpen = false; const enemies = []; const drops = []; const nextBullets = scanBullets ? [] : null;
const seenCls = G.threatSeen = G.threatSeen || {}; (function scanScene(n){ if (!n) return; if (n.name === 'popupParent') { for (const c of (n.children || [])) {
if (c.activeInHierarchy && c.name !== 'mask') { popOpen = true; break; } } return; } const comps = n.components; if (comps) { for (const c of comps) { const cls = c.__classname__; if (!cls) continue;
if (cls === 'enemy') { if (c.isInit && n.activeInHierarchy
&& !(c.state && c.state.lose)
&& !(c.data && typeof c.data.HP === 'number' && c.data.HP <= 0)) { enemies.push(c); } } else if (cls === 'dropProp') { if (c.isInit !== false) drops.push(c);
} else if (scanBullets && !SKIP_CLS[cls] && c.roleUid && c.roleUid !== pUid2 && n.activeInHierarchy) { seenCls[cls] = (seenCls[cls] || 0) + 1; const q = n.worldPosition;
nextBullets.push({uid:c.roleUid, cls:cls, x:q.x, y:q.y, node:n}); } } } const chs = n.children; if (chs) for (const ch of chs) scanScene(ch); })(cc.director.getScene()); if (nextBullets) G.bullets = nextBullets;
if (G.god) { G.bullets = []; G.threats = []; G.bprev = {}; } G.evBullets = G.bullets.length; const isBossLike = (e) => (e.data && (e.data.bossLevel || 0) > 0)
|| e.isChallengeBoss || !!e.finalBossDash; let bx=0, by=0, bThreat=0; if (!G.god) { const prevMap = G.bprev; G.threats = []; for (const b of G.bullets) { const dx = b.x-pp.x, dy = b.y-pp.y, d = Math.hypot(dx,dy)||1;
const pr = prevMap[b.uid]; let vx=0, vy=0; if (pr) { vx = (b.x-pr.x)/0.10; vy = (b.y-pr.y)/0.10; } G.threats.push({cls:b.cls, x:Math.round(b.x), y:Math.round(b.y), vx:Math.round(vx), vy:Math.round(vy), d:Math.round(d)});
if (d > 300) continue; const closing = (vx*dx + vy*dy)/d > 40 || !pr; if (!closing) continue; const w = (300-d)/300; const len = Math.hypot(vx,vy)||1; let tx=-vy/len, ty=vx/len; if (tx*dx + ty*dy < 0) { tx=-tx; ty=-ty; }
bx += tx * w * w * 2.6; by += ty * w * w * 2.6; if (d < 260) bThreat = Math.max(bThreat, (260-d)/260); } G.bprev = {}; for (const b of G.bullets) G.bprev[b.uid] = {x:b.x, y:b.y}; } let ex=0, ey=0, nearEnemy=1e9;
const elites = []; for (const e of enemies) { const p = e.node.worldPosition; const dx=pp.x-p.x, dy=pp.y-p.y, d=Math.hypot(dx,dy)||1; if (d < nearEnemy) nearEnemy = d; const isBoss = isBossLike(e);
const isChal = e.isChallengeBoss; if (isBoss) elites.push(e); if (G.god) continue; let k=0; if (isChal && d < 520) { k = 3.2 * (520-d)/520; } else if (!isBoss && d < 90) { k = 0.9 * (90-d)/90; } else continue;
ex += dx/d*k; ey += dy/d*k; } const dropTypes = G.dropTypes = G.dropTypes || {}; const DZ = 40; const nearMap = G.nearMap = G.nearMap || {}; const skipMap = G.skipMap = G.skipMap || {};
const reachable = (type, x, y, d) => { const k = type + ':' + Math.round(x/60) + ',' + Math.round(y/60); if (skipMap[k] && now < skipMap[k]) return false; if (d > 70) { delete nearMap[k]; return true; }
const s = nearMap[k] || (nearMap[k] = now); if (now - s > 900) { skipMap[k] = now + 3000; delete nearMap[k]; return false; } return true; }; let cd=1e9, cx=0, cy=0;                 // 宝箱
let md=1e9, mx=0, my=0;                 // 磁铁（全屏吸经验，高优）
let rd=1e9, rx=0, ry=0;                 // 其他稀有 buff（火喷/碎片等）
let ggD=1e9, ggx=0, ggy=0;              // 经验/金币
for (const dr of drops) { const p=dr.node.worldPosition; const ddx=p.x-pp.x, ddy=p.y-pp.y, d=Math.hypot(ddx,ddy); const t = String(dr.type || (dr.node && dr.node.name) || '?'); dropTypes[t] = (dropTypes[t]||0) + 1;
if (!(d > DZ)) continue; const ux = ddx/d, uy = ddy/d; if (RE_CHEST.test(t)) { if (reachable('chest', p.x, p.y, d) && d < cd) { cd=d; cx=ux; cy=uy; } } else if (RE_MAGNET.test(t)) {
if (reachable('magnet', p.x, p.y, d) && d < md) { md=d; mx=ux; my=uy; } } else if (RE_HEAL.test(t)) { if (!G.god && reachable('heal', p.x, p.y, d) && d < rd) { rd=d; rx=ux; ry=uy; } } else if (RE_RARE.test(t)) {
if (reachable('rare', p.x, p.y, d) && d < rd) { rd=d; rx=ux; ry=uy; } } else { if (reachable('exp', p.x, p.y, d) && d < ggD) { ggD=d; ggx=ux; ggy=uy; } } } G.chest = cd < 1e9 ? Math.round(cd) : 0;
G.rare  = Math.min(md, rd) < 1e9 ? Math.round(Math.min(md, rd)) : 0; G.buff  = G.rare; G.nearestDrop = ggD < 1e9 ? Math.round(ggD) : 0; if (Object.keys(skipMap).length > 300) {
for (const k in skipMap) if (skipMap[k] < now) delete skipMap[k]; } const hasChest = cd < 1e9, hasMagnet = md < 1e9, hasRare = rd < 1e9, hasExp = ggD < 1e9; const near = (d) => Math.min(1, d / 160);
const goalDir = (type, ux, uy, d) => { const gx0 = pp.x + ux*d, gy0 = pp.y + uy*d; const prev = G.goal; let g; if (prev && prev.type === type && now < prev.until
&& Math.hypot(prev.x - gx0, prev.y - gy0) < 240) g = prev; else { g = {type: type, x: gx0, y: gy0, until: now + 800}; G.goal = g; } const vx = g.x - pp.x, vy = g.y - pp.y, vd = Math.hypot(vx, vy) || 1;
return {ux: vx/vd, uy: vy/vd, d: vd}; }; let mdx=0, mdy=0, eliteMode=false, eliteD=1e9; if (!G.god && elites.length && !popOpen) { let e0=null, ed=1e9; for (const e of elites) { const p=e.node.worldPosition;
const d=Math.hypot(p.x-pp.x, p.y-pp.y)||1; if (d<ed) { ed=d; e0=p; } } if (e0) { eliteMode = true; eliteD = ed; const rx=pp.x-e0.x, ry=pp.y-e0.y; const rd0=Math.hypot(rx,ry)||1; const ux=rx/rd0, uy=ry/rd0;
const tx=-uy, tyy=ux; if (ed > 300)      { mdx = -ux*1.6 + tx*0.8; mdy = -uy*1.6 + tyy*0.8; } else if (ed < 170) { mdx = ux*1.8 + tx*0.6;  mdy = uy*1.8 + tyy*0.6; }
else               { mdx = tx*2.0 - ux*0.25; mdy = tyy*2.0 - uy*0.25; } if (bThreat > 0.42 || nearEnemy < 120) { mdx *= 0.3; mdy *= 0.3; } } } G.eliteMode = eliteMode; G.eliteD = Math.round(eliteD);
let dx=0, dy=0, closeDropD=1e9; if (popOpen) { dx=0; dy=0; } else if (G.god) { let bx2=0, by2=0, bd=1e9, bosses=0; for (const e of elites) { bosses++; const p = e.node.worldPosition;
const d = Math.hypot(p.x-pp.x, p.y-pp.y)||1; if (d < bd) { bd = d; bx2 = p.x; by2 = p.y; } } G.bosses = bosses; G.bossD = bd < 1e9 ? Math.round(bd) : 0; G.elites = bosses; if (bosses) {
const rx = pp.x-bx2, ry = pp.y-by2, rd0 = Math.hypot(rx,ry)||1; const ux = rx/rd0, uy = ry/rd0; if (bd > 240)      { dx = -ux*1.8 - uy*0.9; dy = -uy*1.8 + ux*0.9; }
else if (bd < 130) { dx =  ux*1.3 - uy*0.7; dy =  uy*1.3 + ux*0.7; } else               { dx = -uy*1.6 - ux*0.2; dy =  ux*1.6 - uy*0.2; } } const gW = bosses ? 1.0 : 2.8; let hunt = 'idle'; if (hasChest) {
const g = goalDir('chest', cx, cy, cd), k = 2.6*near(g.d); dx += g.ux*k; dy += g.uy*k; hunt = 'chest'; closeDropD = g.d; } else if (hasMagnet && md < 2200) {
const g = goalDir('magnet', mx, my, md), k = (bosses ? 2.0 : 2.8)*near(g.d); dx += g.ux*k; dy += g.uy*k; hunt = 'magnet'; closeDropD = g.d; } else if (hasRare && rd < (bosses ? 800 : 1600)) {
const g = goalDir('rare', rx, ry, rd), k = gW*near(g.d); dx += g.ux*k; dy += g.uy*k; hunt = 'rare'; closeDropD = g.d; } else if (hasExp && ggD < (bosses ? 500 : 4000)) {
const g = goalDir('exp', ggx, ggy, ggD), k = (bosses ? 0.8 : 2.8)*near(g.d); dx += g.ux*k; dy += g.uy*k; hunt = 'exp'; closeDropD = g.d; } if (bosses) hunt = 'boss+' + hunt;
G.hunt = {enemies: enemies.length, nearest: Math.round(nearEnemy), bosses: bosses, bossD: G.bossD, chest: G.chest, rare: G.rare, exp: G.nearestDrop, target: hunt}; } else if (bThreat > 0.42) {
dx = bx*1.1 + ex*0.3; dy = by*1.1 + ey*0.3; } else if (eliteMode) { dx = mdx + ex*0.2 + bx*0.3; dy = mdy + ey*0.2 + by*0.3; } else if (hasChest) { const g = goalDir('chest', cx, cy, cd); closeDropD = g.d;
dx = g.ux*3.0*near(g.d) + ex*0.3; dy = g.uy*3.0*near(g.d) + ey*0.3; } else if (hasMagnet && md < 2000) { const g = goalDir('magnet', mx, my, md); closeDropD = g.d; dx = g.ux*2.9*near(g.d) + ex*0.3 + bx*0.4;
dy = g.uy*2.9*near(g.d) + ey*0.3 + by*0.4; } else if (hasRare && rd < 1600) { const g = goalDir('rare', rx, ry, rd); closeDropD = g.d; dx = g.ux*2.6*near(g.d) + ex*0.3 + bx*0.5; dy = g.uy*2.6*near(g.d) + ey*0.3 + by*0.5;
} else if (hasExp && ggD < 1100) { const g = goalDir('exp', ggx, ggy, ggD); closeDropD = g.d; dx = g.ux*2.8*near(g.d) + ex*0.3 + bx*0.4; dy = g.uy*2.8*near(g.d) + ey*0.3 + by*0.4; } else { dx = ex + bx; dy = ey + by; }
const m = Math.hypot(dx, dy); if (m > 0.001 && !popOpen) { const tx = dx / m, ty = dy / m; const alpha = (!G.god && bThreat > 0.42) ? 0.65 : 0.38; const sx = G.smooth.x * (1 - alpha) + tx * alpha;
const sy = G.smooth.y * (1 - alpha) + ty * alpha; const sm = Math.hypot(sx, sy); if (sm > 0.001) { G.smooth.x = sx / sm; G.smooth.y = sy / sm; } else { G.smooth.x = tx; G.smooth.y = ty; } let speedScale = 1.0;
if (!G.bosses && bThreat <= 0.42 && closeDropD < 100) { speedScale = Math.max(0.35, Math.min(1.0, closeDropD / 95)); } G.dir.x = G.smooth.x * speedScale; G.dir.y = G.smooth.y * speedScale; } else { G.smooth.x *= 0.5;
G.smooth.y *= 0.5; if (Math.hypot(G.smooth.x, G.smooth.y) < 0.05) { G.smooth.x = 0; G.smooth.y = 0; } G.dir.x = 0; G.dir.y = 0; } if (f.keyboardInput) { f.keyboardInput.dir.x=G.dir.x; f.keyboardInput.dir.y=G.dir.y; }
G.enemies=enemies.length; G.nearest=Math.round(nearEnemy); G.minute=f.minute; G.battleId=f.launchData && f.launchData.battleId; G.leftReviveNum=f.launchData && f.launchData.leftReviveNum;
} catch(e) { G.err=String(e).slice(0,120); } }, 60); return 'ok'; }"""

# ---------------- 注入的无敌模式 ----------------
# 机制（2026-09-09 逆向 player 原型链源码确认）：
#   setInvincible(t){ state.invincibleUntil = max(state.invincibleUntil||0, Date.now()+1000*t) }
#   isInvincible(){ return state.invincibleUntil > Date.now() }
#   setHP() 内首行判定：if (减血 && target.isInvincible()) return 0;   -> 伤害被完全吞掉
# 因此持续维持 state.invincibleUntil 即可真免伤（不是改血量，HP 条仍是正常数值）。
# 实测：5.5 分钟、敌人贴脸 8 距离，HP 恒定不掉，未死亡；可越过原本 4-5 分钟的暴毙点。
GOD_INTERVAL_MS = 300
GOD_MODE_JS = r"""
(opt) => {
  const on = !(opt && opt.god === false);
  if (window.__GOD_T__) { clearInterval(window.__GOD_T__); window.__GOD_T__ = null; }
  window.__GOD = null;
  if (!on) return 'off';
  const findFight = () => { let r=null; const w=n=>{ if(r||!n) return;
      for(const c of (n.components||[])) if(c.__classname__==='fight'){r=c;return;}
      for(const ch of (n.children||[])) w(ch); };
    w(cc.director.getScene()); return r; };
  const G = window.__GOD = {on:false, calls:0, hpMin:null, diedTicks:0, err:null};
  if (window.__GOD_T__) clearInterval(window.__GOD_T__);
  window.__GOD_T__ = setInterval(() => {
    try {
      const f = findFight(); if (!f || !f.player) return;
      const p = f.player;
      if (typeof p.setInvincible === 'function') p.setInvincible(60);
      else if (p.state) p.state.invincibleUntil = Date.now() + 60000;
      G.on = true; G.calls++;
      const hp = p.data && p.data.HP;
      if (typeof hp === 'number' && (G.hpMin === null || hp < G.hpMin)) G.hpMin = hp;
      if (p.state && p.state.lose) G.diedTicks++;
    } catch(e) { G.err = String(e).slice(0,120); }
  }, %d);
  return 'ok';
}
""" % GOD_INTERVAL_MS

# 限伤模式：每次受到的伤害固定为「总血量的 5%~10%」（随机），血量低于 20% 立刻回满。
# ⚠️ 关键机制（源码实测）：
#   setHP(target, opt, mode) 挂在**共享的 role 原型**上，由**攻击方**调用
#   （敌人打玩家展开为 enemy.setHP(player)），所以必须包装原型并判断 target === 玩家。
#   mode 省略时函数内部按阵营推断：this.group === target.group ? '+' : '-'。
#   伤害调用不传 value（默认 0），真实伤害在函数内部按 ATK/hurtPercent 算 ——
#   因此拦到伤害调用后直接塞一个 value（>0 会跳过内部 ATK 计算），即可精确控制伤害量。
LIMIT_DAMAGE_JS = r"""(opt) => { const o = opt || {}; const LO = 0.05, HI = 0.10, REFILL_BELOW = 0.20; const S = window.__LIMIT_DMG = window.__LIMIT_DMG ||
{on: false, hits: 0, refills: 0, minRatio: 1, player: null, log: [], err: null}; if (o.on === false) { S.on = false; S.player = null; return 'off'; } S.on = true; let fc = null; const w = n => { if (fc || !n) return;
for (const c of (n.components || [])) if (c.__classname__ === 'fight') { fc = c; return; } for (const ch of (n.children || [])) w(ch); }; const sc = cc.director.getScene(); if (sc) w(sc);
if (!fc || !fc.player) return 'no player'; S.player = fc.player; const seen = window.__LIMIT_PROTOS = window.__LIMIT_PROTOS || []; let patched = 0; const scan = n => { if (!n) return;
for (const c of (n.components || [])) { if (!c || typeof c.setHP !== 'function') continue; let pr = Object.getPrototypeOf(c), d = 0; while (pr && d < 6) { if (Object.prototype.hasOwnProperty.call(pr, 'setHP')) break;
pr = Object.getPrototypeOf(pr); d++; } if (!pr || seen.indexOf(pr) >= 0) continue; seen.push(pr); const orig = pr.setHP; pr.setHP = function (target, e, i) { const st = window.__LIMIT_DMG;
const self = st && st.on ? st.player : null; if (self && target === self && self.state && !self.state.lose
&& self.data && self.data.default) { let mode = i; if (!mode) mode = (this.group === target.group) ? '+' : '-'; if (mode === '-') { const max = self.data.default.HP; if (max > 0) {
const dmg = max * (LO + Math.random() * (HI - LO)); st.hits++; if (st.log.length < 60)
st.log.push({t: Date.now(), dmg: Math.round(dmg), hp0: Math.round(self.data.HP)}); const r = orig.call(this, target, Object.assign({}, e, {value: dmg}), '-'); const ratio = self.data.HP / max;
if (ratio < st.minRatio) st.minRatio = ratio; if (ratio < REFILL_BELOW) { orig.call(this, target, {value: max}, '+');   // 低于 20% 立刻回满
st.refills++; } return r; } } } return orig.apply(this, arguments); }; patched++; } for (const ch of (n.children || [])) scan(ch); }; scan(cc.director.getScene()); S.protos = seen.length;
S.playerCls = fc.player.__classname__ || '?'; return patched ? ('patched+' + patched) : 'on'; }"""

# 停服/活动公告浮层：它是**外层 H5 的 HTML 弹窗**（不是 Cocos 节点！），
# 所以 popupParent 那套完全看不到它 —— 它会盖住画布，导致「开始游戏」点不动、卡住不开下一把。
JS_NOTICE_INFO = r"""() => { const c = document.querySelector('div[class*="index-module_container"]'); if (!c) return null; const t = (c.innerText || ''); if (!/公告|停服|升级维护|亲爱的玩家/.test(t)) return null;
const b = c.querySelector('button[class*="index-module_close"]'); return {len: t.length, hasClose: !!b, head: t.slice(0, 60)}; }"""

JS_CLOSE_NOTICE = r"""() => { const c = document.querySelector('div[class*="index-module_container"]'); if (c) { const b = c.querySelector('button[class*="index-module_close"]')
|| [...c.querySelectorAll('button,div,span,i,a')].find(e => { const t = (e.innerText || '').trim(); return t === '关闭' || /^[×✕✖]$/.test(t); }); if (b) { try { b.click(); } catch (e) {} return 'clicked'; } }
for (const b of document.querySelectorAll('button,div,span,i,a')) { const t = (b.innerText || '').trim(); if (t !== '关闭' && !/^[×✕✖]$/.test(t)) continue; const r = b.getBoundingClientRect();
if (r.width < 10 || r.height < 10 || r.width > 160) continue; try { b.click(); } catch (e) {} return 'fallback'; } return 'none'; }"""

# 节点世界坐标 -> 页面 CSS 坐标（同时返回当前窗口宽高，便于判断是否超出可视区域）
JS_WORLD_TO_CSS = r"""(pos) => { const vis = cc.view.getVisibleSize(); const canvas = document.querySelector('canvas'); const r = canvas.getBoundingClientRect(); return [r.left + pos.x / vis.width * r.width,
r.top + (vis.height - pos.y) / vis.height * r.height, window.innerWidth || 0, window.innerHeight || 0]; }"""

# 兜底：当按钮坐标超出可视区域或常规鼠标点击无效时，直接触发 Cocos cc.Button 点击事件
JS_COCOS_BTN_CLICK = r"""(args) => { const s = cc.director.getScene(); let pp = null; (function w(n){ if(pp) return; if(n.name==='popupParent'){pp=n;return;} for(const c of (n.children||[])) w(c); })(s); if (!pp) return 'no-pp';
const pops = pp.children.filter(c=>c.activeInHierarchy); let node = pops.find(c=>c.name===args.popup) || pops[0]; if (!node) return 'no-pop'; let target = null; (function findBtn(n){ if (target) return;
if (n.name === args.btn && n.activeInHierarchy) { const btn = (n.components||[]).find(c=>c.__classname__==='cc.Button' || c instanceof cc.Button); if (btn) { target = {n, btn}; return; } }
for (const c of (n.children||[])) findBtn(c); })(node); if (!target) return 'no-btn'; const {n, btn} = target; if (btn.clickEvents && btn.clickEvents.length && cc.Component && cc.Component.EventHandler) {
cc.Component.EventHandler.emitEvents(btn.clickEvents, {target: n, currentTarget: n}); } if (typeof n.emit === 'function') n.emit('click', btn); return 'emitted'; }"""

# 列出弹窗内全部按钮（含文字），由 Python 决策，避免误点付费项
JS_POPUP_TARGET = r"""(args) => { const s = cc.director.getScene(); let pp = null; (function w(n){ if(pp) return; if(n.name==='popupParent'){pp=n;return;} for(const c of n.children) w(c); })(s); if (!pp) return null;
const pops = pp.children.filter(c=>c.activeInHierarchy); if (!pops.length) return null; let node = pops.find(c=>c.name===args.popup); if (!node) node = pops[0]; if (args.child) {
const dig=(n,d)=>{ if(!n.children||!n.children.length) return null; for(const c of n.children){ if(c.name===args.child && c.activeInHierarchy) return c; const r=dig(c,d+1); if(r) return r; } return null; };
const ch = dig(node,0); if (ch) node = ch; const wp = node.worldPosition; return {buttons:[{name:node.name, wp:{x:wp.x,y:wp.y}, label:childLabel(node)}]}; } const buttons = []; function childLabel(n){ let s='';
(function w3(m){for(const c of (m.components||[])) if(typeof c.string==='string') s+=c.string; for(const c of (m.children||[])) w3(c);})(n); return s.trim(); } (function w2(n){
const hasBtn=(n.components||[]).some(c=>c.__classname__==='cc.Button' || c instanceof cc.Button); if (hasBtn && n.activeInHierarchy) { const wp=n.worldPosition;
buttons.push({name:n.name, wp:{x:wp.x,y:wp.y}, label:childLabel(n)}); } for(const c of (n.children||[])) w2(c); })(node); return {buttons: buttons}; }"""

JS_ACTIVE_POPUPS = r"""() => { const s = cc.director.getScene(); let pp=null; (function w(n){ if(pp) return; if(n.name==='popupParent'){pp=n;return;} for(const c of n.children) w(c); })(s); if (!pp) return [];
return pp.children.filter(c=>c.activeInHierarchy).map(c=>c.name); }"""

# 战斗内关键节点世界坐标（stopBtn/finalSkillButton/击杀金币/计时）
JS_HUD = r"""() => { let fight=null;const w=n=>{if(fight)return;for(const c of(n.components||[]))
if(c.__classname__==='fight'){fight=n;return;} for(const ch of(n.children||[]))w(ch);};w(cc.director.getScene()); if(!fight) return null;
const find=(name)=>{let r=null;(function w2(n){if(r)return;if(n.name===name){r=n;return;} for(const c of (n.children||[])) w2(c);})(fight);return r;}; const labelStr=(n)=>{ if(!n) return ''; let s='';
(function w3(m){for(const c of (m.components||[])) if(typeof c.string==='string') s+=c.string; for(const c of (m.children||[])) w3(c);})(n); return s.trim(); };
const wp=(n)=>{ if(!n) return null; const p=n.worldPosition; return {x:p.x,y:p.y}; }; return { stopBtn: wp(find('stopBtn')), finalSkillButton: wp(find('finalSkillButton')), finalSkillCount: labelStr(find('countBadge')),
kills: labelStr(find('killCount')), gold: labelStr(find('goldCount')), timer: labelStr(find('secondLabel')), level: labelStr(find('levelLabel')), }; }"""

JS_HAS_FIGHT = """() => { if (!window.cc || !cc.director.getScene) return false; let found = false; const w = (n) => { if (found || !n) return;
for (const c of (n.components || [])) if (c.__classname__ === 'fight') { found = true; return; } for (const ch of (n.children || [])) w(ch); }; const s = cc.director.getScene(); if (s) w(s); return found; }"""

# 技能实时状态（技能档案抓取）：已拥有技能 + 本轮候选
JS_SKILLS_STATE = r"""() => { let fc=null; const w=n=>{if(fc)return;for(const c of(n.components||[]))
if(c.__classname__==='fight'){fc=c;return;}for(const ch of(n.children||[]))w(ch);}; w(cc.director.getScene()); if(!fc) return null;
return {active: (fc.serverActiveSkills||[]).map(a=>({type:a.skillType, name:a.skillName||null, level:a.level, num:a.num, max:a.max})), choices: (fc.serverSkillChoices||[]).map(c=>({type:c.skillType, num:c.num}))}; }"""

# 升级弹窗三张候选卡的文字
JS_SKILL_CARDS = r"""() => { const s = cc.director.getScene(); let pp = null; (function w(n){ if(pp) return; if(n.name==='popupParent'){pp=n;return;} for(const c of n.children) w(c); })(s); if (!pp) return null;
const pop = pp.children.find(c=>c.name==='fightUpLevel' && c.activeInHierarchy); if (!pop) return null; const textOf = (n) => { let t='';
(function w2(m){ for(const c of (m.components||[])) if(typeof c.string==='string') t+=c.string; for(const c of (m.children||[])) w2(c); })(n); return t.trim(); }; const bg = pop.getChildByName('bg');
const cards = bg && bg.getChildByName('cards'); if (!cards) return null; const badgeOf = (n) => { let badge = null, stars = 0; (function w3(m){ for (const c of (m.children||[])) { if (!c.activeInHierarchy) continue;
if (c.name === 'new' || c.name === 'statusNew') badge = badge || 'new'; else if (c.name === 'max' || c.name === 'statusMax') badge = 'max'; else if (/^star-?\d+$/.test(c.name)) stars++; w3(c); } })(n);
return {badge: badge, stars: stars}; }; const out = []; for (const card of ['skillCard0','skillCard1','skillCard2']) { const node = cards.getChildByName(card); if (node && node.activeInHierarchy) {
const wp = node.worldPosition; const b = badgeOf(node); out.push({idx: parseInt(card.slice(-1), 10), text: textOf(node), max: b.badge === 'max', badge: b.badge, stars: b.stars, wp: {x: wp.x, y: wp.y}}); } } return out; }"""

# 技能上下文：已有主动技能(名/等级) + 被动数量 + 本轮候选
# 用于把「卡片文本」映射到「该技能当前等级」——这是判定满级浪费/升6质变的关键
JS_CHOICES = r"""() => { let fc=null; const w=n=>{if(fc)return;for(const c of(n.components||[]))
if(c.__classname__==='fight'){fc=c;return;}for(const ch of(n.children||[]))w(ch);}; w(cc.director.getScene()); if(!fc) return null; const actives = (fc.serverActiveSkills||[]).map(a=>({
name: a.skillName || null, type: a.skillType, level: a.level || 0})); let passiveNum = 0; try { passiveNum = Object.keys(fc.player.passiveSkill||{}).length; } catch(e) {}
const chs = (fc.serverSkillChoices||[]).map(c => ({ type: c.skillType, num: c.num, have: actives.some(a=>a.type===c.skillType)})); return {choices: chs, actives: actives, passiveNum: passiveNum}; }"""

JS_SNAPSHOT = r"""() => { const G = window.__BOT_STATE || {}; const f = window.__BOT_HELPERS && __BOT_HELPERS.getFight(); const o = {ts: Date.now()/1000, enemies: G.enemies, nearest: G.nearest, nearestDrop: G.nearestDrop,
minute: G.minute, battleId: G.battleId, leftReviveNum: G.leftReviveNum, dir: G.dir, popups: [], fight: !!f, threats: (G.threats||[]).slice(0,20), threatSeen: G.threatSeen ? Object.assign({}, G.threatSeen) : {},
dropTypes: G.dropTypes ? Object.assign({}, G.dropTypes) : {}, eliteMode: !!G.eliteMode, eliteD: G.eliteD, elites: G.elites, chest: G.chest, buff: G.buff, rare: G.rare, bosses: G.bosses, bossD: G.bossD, hunt: G.hunt};
try { if (f) { const p = f.player.node.worldPosition; o.pos = [Math.round(p.x), Math.round(p.y)]; o.hp = f.player.data ? f.player.data.HP : null;
o.maxhp = (f.player.data && f.player.data.default) ? f.player.data.default.HP : null; try { o.inv = f.player.isInvincible ? f.player.isInvincible() : null; } catch(e) {}
if (window.__GOD) o.god = {on: window.__GOD.on, calls: window.__GOD.calls, hpMin: window.__GOD.hpMin, died: window.__GOD.diedTicks}; if (window.__LIMIT_DMG) o.limit = {on: window.__LIMIT_DMG.on,
hits: window.__LIMIT_DMG.hits, refills: window.__LIMIT_DMG.refills, minRatio: window.__LIMIT_DMG.minRatio, protos: window.__LIMIT_DMG.protos}; o.skills = f.activeSkills ? f.activeSkills.length : null;
o.stage = f.launchData ? f.launchData.stage : null; try { o.exp = f.expProgressBar ? Math.round((f.expProgressBar.progress || 0) * 100) : null; } catch(e) { o.exp = null; } try { o.upgradeRoundId = f.upgradeRoundId;
o.skillChoiceRoundId = f.skillChoiceRoundId; } catch(e) {} } const find2 = (pred) => { const r=[]; const w=n=>{ if(!n||!n.components) return; for(const c of n.components) if(pred(c)) r.push(c);
for(const ch of (n.children||[])) w(ch); }; const s=cc.director.getScene(); if(s) w(s); return r; }; const bis = find2(c=>c.__classname__==='bulletItem'); const sis = find2(c=>c.__classname__==='stonyItem');
o.bullets = {bi: bis.length, si: sis.length}; if (bis.length || sis.length) { const it = (bis[0] || sis[0]); const ch=[]; let e=it.node; while(e && ch.length<5){ ch.push(e.name); e=e.parent; }
const fd={}; for(const k of Object.keys(it)){ if(k.startsWith('_')) continue; const v=it[k]; if(typeof v==='number'||typeof v==='boolean'||typeof v==='string') fd[k]=v; } const q=it.node.worldPosition;
o.bulletSample = {cls: it.__classname__, chain: ch.join('>'), pos:[Math.round(q.x),Math.round(q.y)], f: JSON.stringify(fd).slice(0,200)}; } const s = cc.director.getScene(); let pp=null;
(function w(n){ if(pp) return; if(n.name==='popupParent'){pp=n;return;} for(const c of n.children) w(c); })(s); if (pp) o.popups = pp.children.filter(c=>c.activeInHierarchy).map(c=>c.name);
} catch(e) { o.err = String(e).slice(0,80); } return o; }"""

# 开始游戏按钮状态：免费 / 消耗体力 / 需付费或兑换（每日 30 体力用尽即止）
JS_START_INFO = r"""() => {
[...document.querySelectorAll('*')]
.filter(e=>e.scrollHeight>e.clientHeight+50 && e.clientHeight>200)
.forEach(e=>e.scrollTop=e.scrollHeight);
const items = [...document.querySelectorAll('button,a')].filter(e=>
/Action-module_item/.test(e.className||''));
if (!items.length) return null;
const btn = items.find(e => e.tagName === 'BUTTON') || items[items.length-1];
const t = (btn.innerText||'').replace(/\s+/g,'');
if (/免费/.test(t)) return {free: true};
if (/体力/.test(t)) {
const m = t.match(/(\d+)/);
return {free: true, stamina: m ? parseInt(m[1], 10) : 1, text: t.slice(0,20)};
}
const m = t.match(/(\d+)/);
if (m) return {free: false, cost: parseInt(m[1], 10), text: t.slice(0,20)};
return {free: false, cost: 0, text: t.slice(0,20)};
}"""

CLICK_START_JS = r"""() => { [...document.querySelectorAll('*')]
.filter(e=>e.scrollHeight>e.clientHeight+50 && e.clientHeight>200)
.forEach(e=>e.scrollTop=e.scrollHeight); const items = [...document.querySelectorAll('button,a')].filter(e=>
/Action-module_item/.test(e.className||'')); const btn = items.find(e => e.tagName === 'BUTTON') || (items.length ? items[items.length-1] : null); if (!btn) return 'nf'; btn.click(); return 'ok'; }"""

