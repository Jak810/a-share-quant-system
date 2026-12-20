// Variables used by Scriptable.
// These must be at the very top of the file. Do not edit.
// icon-color: brown; icon-glyph: sf:wand.and.stars;

/* ================= FileManager Polyfill (Operit/Android) =================
   本机运行环境不是 Scriptable，没有 FileManager。
   用 java.io.* 复刻 Scriptable FileManager 的常用方法，原业务代码零改动。
   数据目录: /sdcard/Download/stock/qiyun/data/
   回到真 iOS Scriptable 时，下面 typeof 判断会让原生 FileManager 优先。 */
(function(){
  try { if (typeof FileManager !== "undefined" && FileManager) return; } catch (e0) {}
  /* [SYNC-1] 目录策略: 写仍落在 data/ 子目录(兼容既有持仓/资金文件), 读则双目录都试。
     扫描器 qy_run_scan.js 是 Node 脚本, 它写 .../qiyun/qiyun_scan.json(没有 data/ 这一层),
     两边路径本来就不同 —— 由 scanAltPaths() 的绝对路径列表负责跨目录找回, 此处仅补注释。 */
  var DATA_DIR = "/sdcard/Download/stock/qiyun/data/";
  var DATA_DIR_ALT = "/sdcard/Download/stock/qiyun/";   /* 扫描器真实落盘目录, 只读不写 */
  var P1, P2, P3, P4, P5, P6, P7;
  try {
    P1 = Java.type("java.io.File");
    P2 = Java.type("java.io.FileOutputStream");
    P3 = Java.type("java.io.OutputStreamWriter");
    P4 = Java.type("java.io.BufferedWriter");
    P5 = Java.type("java.io.BufferedReader");
    P6 = Java.type("java.io.InputStreamReader");
    P7 = Java.type("java.io.FileInputStream");
  } catch (eJ) { console.log("FM_POLY_JAVA_FAIL " + eJ); return; }
  function _mk(p) { try { var d = new P1(p); if (!d.exists()) d.mkdirs(); } catch (e) {} }
  function _fm() { return {
    documentsDirectory: function () { _mk(DATA_DIR); return DATA_DIR; },
    joinPath: function (a, b) { var s = String(a); if (s.slice(-1) !== "/") s += "/"; return s + String(b); },
    altDirectories: function () { return [DATA_DIR_ALT, "/sdcard/Download/", "/storage/emulated/0/Download/stock/qiyun/"]; },
    fileExists: function (p) { try { return new P1(String(p)).exists(); } catch (e) { return false; } },
    isDirectory: function (p) { try { return new P1(String(p)).isDirectory(); } catch (e) { return false; } },
    readString: function (p) {
      /* [FIX-EXISTS-1] 本机实测: java.io.File.exists() 对 /sdcard 绝对路径会误报 false,
         使 readString 永远 return null, 全部读盘失效。改为直接开流读, 抛异常才返回 null。 */
      var f = new P1(String(p));
      try { if (f.isDirectory()) return null; } catch (eD) { }
      var rd = new P5(new P6(new P7(f), "UTF-8"));
      var sb = [], ln;
      while ((ln = rd.readLine()) !== null) sb.push(ln);
      rd.close();
      return sb.join("\n");
    },
    writeString: function (p, s) {
      var f = new P1(String(p));
      /* [FIX-EXISTS-3] exists() 不可信 -> 不再判存在, 直接 mkdirs()(已存在时返回 false 无副作用) */
      try { var par = f.getParentFile(); if (par) par.mkdirs(); } catch (eP) {}
      var wr = new P4(new P3(new P2(f), "UTF-8"));
      wr.write(String(s));
      wr.flush(); wr.close();
    },
    remove: function (p) { try { return new P1(String(p)).delete(); } catch (e) { return false; } }
  }; }
  globalThis.FileManager = { local: _fm, iCloud: _fm };
})();
/* ================= Polyfill 结束，以下为原脚本内容 ================= */
// Scriptable 参数来源有多个: 脚本内填的参数在 plainTexts, 快捷指令传参在 shortcutParameter/parameter
var _ARGV = "";
if (typeof args !== "undefined" && args) {
  var _src = null;
  if (args.plainTexts && args.plainTexts.length) _src = args.plainTexts[0];
  else if (args.shortcutParameter) _src = args.shortcutParameter;
  else if (args.parameter) _src = args.parameter;
  if (_src != null) {
    try { _ARGV = String(_src).trim(); } catch (e) { _ARGV = ""; }
  }
}
const _AP = _ARGV ? _ARGV.split(/\s+/) : [];
/* ============================================================
   [FIX-BUILTIN] 内置默认看盘代码
   作用: 当 Alert 输入框读不到值 且 本地文件也空的时候,
         用这里的代码直接进看盘, 避免"没填代码"死锁。
   ★ 要改自选股, 直接改下面这一行里的数字即可, 用英文逗号隔开,
     最多写 3 个, 每个必须是 6 位数字。
   ============================================================ */
var QY_BUILTIN_CODES = ["601212"];
var _CODE = null;   /* 启运首屏填什么就看什么, 不再读脚本参数 */
var switchCode = null;   // 换股时 set 为新代码, main 检测后重跑
var _SWITCHED = false;   // 已经过换股重跑, 用于抑制重复弹窗
/* [FIX-P0-7] 去 30000 写死: 首屏/缓存未就绪时总资金与现金均为未知(0), 系统不给股数 */
var _CASH = 0;   /* 启运首屏填入后覆盖, 本地记忆 huansu_capital.json */
var _TOTAL = 0;   /* 同上, 由启运首屏读入 */

// ================= 第1层: 数据 =================
var UA = 'Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15';

function secid(code) {
  var c = String(code).trim();
  if (/^6|^9/.test(c)) return 'sh' + c;
  if (/^0|^2|^3/.test(c)) return 'sz' + c;
  if (/^4|^8/.test(c)) return 'bj' + c;
  return 'sh' + c;
}

async function reqJSON(url) {
  var r = new Request(url);
  r.timeoutInterval = 25;   // 改G2: 15s 提到 25s; 前端兜底窗口已缩到 8s(改H3), 看门狗 42s 不变
  r.headers = { 'User-Agent': UA, 'Referer': 'https://gu.qq.com/' };
  // 改F1: 真机取证结论 —— iPhone Safari 能正常打开该地址并返回完整 JSON,
  // 但脚本内 await loadString() 永久挂住, timeoutInterval=15 完全不生效,
  // 主线程 catch 一次都没进(看门狗静默), 说明卡死在 loadString 内部而非网络。
  // 对策: 主路径改用 loadJSON()。它走 Scriptable 的响应体自动解析路径,
  // 与 loadString 不是同一条内部通道, timeoutInterval 对它可靠;
  // 且腾讯本接口天然返回 JSON, 不存在解析风险。loadString 降为兜底。
  var _t0 = Date.now();
  var txt = null, _jobj = null, _useJSON = false;
  try {
    _jobj = await r.loadJSON();
    _useJSON = true;
    tr('reqJSON.loadJSON.ok', (Date.now() - _t0) + 'ms');
  } catch (eJ) {
    var _jm = String((eJ && eJ.message) || eJ || '').trim();
    tr('reqJSON.loadJSON.FAIL', (Date.now() - _t0) + 'ms :: ' + _jm.slice(0, 80));
    // loadJSON 失败后降级到 loadString 再试一次(仅此一次, 不再叠加等待)
    try {
      txt = await r.loadString();
      tr('reqJSON.loadString.fallback.ok', (Date.now() - _t0) + 'ms');
    } catch (eNet) {
      var _nm = String((eNet && eNet.message) || eNet || '').trim();
      if (!_nm) _nm = '无报错信息(可能超时或被拦截)';
      throw new Error('网络 ' + _nm.slice(0, 60));
    }
  }
  if (_useJSON) {
    // loadJSON 已直接返回对象, 只需校验结构
    if (_jobj === null || _jobj === undefined) throw new Error('空响应(loadJSON)');
    if (typeof _jobj === 'object' && typeof _jobj.code !== 'undefined') return _jobj;
    // 极少数情况下 loadJSON 返回字符串(接口 Content-Type 不规范), 转回字符串分支
    txt = String(_jobj);
  }
  if (txt === null || txt === undefined) throw new Error('空响应');
  var isStr = (typeof txt === 'string');
  if (!isStr) {
    // 已经是对象(被 Scriptable 自动解析), 直接用
    if (txt && typeof txt.code !== "undefined") return txt;
    // 其他非字符串类型, 转成字符串再试
    txt = String(txt);
  }
  var t = String(txt).replace(/^\uFEFF/, '').trim();
  if (!t) throw new Error('空响应(0字节)');
  if (t.charAt(0) !== '{' && t.charAt(0) !== '[') {
    throw new Error('非JSON: ' + t.slice(0, 150));
  }
  try {
    return JSON.parse(t);
  } catch (eP) {
    throw new Error('解析失败: ' + t.slice(0, 150));
  }
}

// 腾讯日K: qfqday = [日期,开,收,高,低,量(手)]
// 成交额: 历史用 收盘*量*100 估, 当日用 qt[37](万元) 精确
async function loadDay(code, n) {
  n = n || 120;
  var s = secid(code);
  var u = 'https://ifzq.gtimg.cn/appstock/app/fqkline/get?param=' + s + ',day,,,' + n + ',qfq';
  tr('loadDay.enter', code + ' n=' + n);
  var _ld0 = Date.now();
  var j;
  try {
    j = await reqJSON(u);
  } catch (eLD) {
    tr('loadDay.FAIL', code + ' ' + (Date.now() - _ld0) + 'ms :: ' + String(eLD && eLD.message || eLD).slice(0, 120));
    throw eLD;
  }
  tr('loadDay.reqOk', code + ' ' + (Date.now() - _ld0) + 'ms code=' + j.code);
  if (j.code !== 0 || !j.data || !j.data[s]) throw new Error('日K取数失败 code=' + j.code);
  var k = j.data[s];
  var rows = k.qfqday || k.day;
  if (!rows || !rows.length) throw new Error('日K无数据');
  var qt = (k.qt && k.qt[s]) ? k.qt[s] : null;
  var todayAmtWan = qt ? parseFloat(qt[37]) : 0;
  var bars = [], lastIdx = rows.length - 1;
  for (var i = 0; i < rows.length; i++) {
    var r = rows[i];
    var o = parseFloat(r[1]), c = parseFloat(r[2]), h = parseFloat(r[3]), l = parseFloat(r[4]);
    var v = parseFloat(r[5]);
    var amt;
    if (i === lastIdx && todayAmtWan > 0) amt = todayAmtWan * 10000;
    else amt = c * v * 100;
    bars.push({ d: r[0], o: o, h: h, l: l, c: c, v: v, amt: amt });
  }
  /* [FIX-P0-5] 复权口径: bars 全部是 qfq 前复权价, qt[3] 是除权后的实时价。
     两者在刚除权的票上会差一大截(如 10 送 10, qfq 历史价腰斩, 实时价未腰斩),
     直接混用会让「现价 5.18 但 bars 最后一根收 10.36」, 止损位/盈亏比全错。
     处理: 只有实时价与前复权末日收盘相差 <=8% 时才采信 qt[3]; 相差过大视为
     复权断点, 不猜倍数, 直接用前复权末日收盘, 保证 bars 与 price 同一坐标系。 */
  var _ldC = bars[lastIdx].c;
  var _ldQ = qt ? parseFloat(qt[3]) : 0;
  var _ldP = _ldC;
  if (_ldQ > 0 && _ldC > 0) {
    var _ldDev = Math.abs(_ldQ - _ldC) / _ldC;
    _ldP = (_ldDev <= 0.08) ? _ldQ : _ldC;
  } else if (_ldQ > 0) { _ldP = _ldQ; }
  var info = { name: qt ? qt[1] : code, price: _ldP, priceSrc: (_ldP === _ldQ ? "实时" : "前复权末日"),
               todayAmt: todayAmtWan * 10000 };
  return { bars: bars, info: info };
}

// 腾讯分时K: m30/m15 = [时间,开,收,高,低,量(手),{},换手]
async function loadMin(code, per, n) {
  n = n || 320;
  var s = secid(code);
  var u = 'https://ifzq.gtimg.cn/appstock/app/kline/mkline?param=' + s + ',' + per + ',,' + n;
  var j = await reqJSON(u);
  if (j.code !== 0 || !j.data || !j.data[s]) throw new Error(per + '取数失败 code=' + j.code);
  var rows = j.data[s][per];
  if (!rows || !rows.length) throw new Error(per + '无数据');
  var bars = [];
  for (var i = 0; i < rows.length; i++) {
    var r = rows[i];
    var o = parseFloat(r[1]), c = parseFloat(r[2]), h = parseFloat(r[3]), l = parseFloat(r[4]);
    var v = parseFloat(r[5]);
    bars.push({ d: r[0], o: o, h: h, l: l, c: c, v: v, amt: c * v * 100 });
  }
  return bars;
}
// ===== huansu core (JS port of huansu.py math layer) =====

// CPython 3.12 builtin sum() float path: Neumaier compensated summation.
// Must match exactly, otherwise sma/avg differ in last bits vs Python.
function pysum(arr) {
  let s = 0.0;
  let c = 0.0; // compensation
  for (let i = 0; i < arr.length; i++) {
    const x = arr[i];
    const t = s + x;
    if (Math.abs(s) >= Math.abs(x)) {
      c += (s - t) + x;
    } else {
      c += (x - t) + s;
    }
    s = t;
  }
  if (c !== 0.0) s += c;
  return s;
}
function sma(xs, n) {
  if (xs.length < n || n <= 0) return null;
  return pysum(xs.slice(xs.length - n)) / n;
}

function avg(vals, n) {
  if (!vals || vals.length === 0) return null;
  const k = Math.min(n, vals.length);
  return pysum(vals.slice(vals.length - k)) / k;
}

function atr(bars, n) {
  n = n || 20;
  if (bars.length < n + 1) return null;
  const trs = [];
  for (let i = 1; i < bars.length; i++) {
    const h = bars[i].h, l = bars[i].l, pc = bars[i - 1].c;
    trs.push(Math.max(h - l, Math.abs(h - pc), Math.abs(l - pc)));
  }
  return sma(trs, n);
}

function find_bi(bars, min_span) {
  min_span = min_span === undefined ? 4 : min_span;
  const n = bars.length;
  if (n < 10) return [];
  const piv = [];
  for (let i = 2; i < n - 2; i++) {
    const h = bars[i].h, l = bars[i].l;
    let is_h = true, is_l = true;
    for (const j of [i - 2, i - 1, i + 1, i + 2]) {
      if (bars[j].h >= h) is_h = false;
      if (bars[j].l <= l) is_l = false;
    }
    if (is_h && is_l) continue;
    if (is_h) piv.push([i, "H", h]);
    else if (is_l) piv.push([i, "L", l]);
  }
  const merged = [];
  for (const p of piv) {
    if (merged.length && merged[merged.length - 1][1] === p[1]) {
      const m = merged[merged.length - 1];
      if (p[1] === "H" && p[2] >= m[2]) merged[merged.length - 1] = p;
      else if (p[1] === "L" && p[2] <= m[2]) merged[merged.length - 1] = p;
    } else {
      merged.push(p);
    }
  }
  const out = [];
  for (const p of merged) {
    if (!out.length) { out.push(p); continue; }
    const last = out[out.length - 1];
    if (last[1] === p[1]) {
      if (p[1] === "H" && p[2] >= last[2]) out[out.length - 1] = p;
      else if (p[1] === "L" && p[2] <= last[2]) out[out.length - 1] = p;
      continue;
    }
    if (p[0] - last[0] < min_span) continue;
    out.push(p);
  }
  if (!out.length) return [];
  const last_i = out[out.length - 1][0];
  if (last_i < n - 1) {
    let seg_h = last_i + 1, seg_l = last_i + 1;
    for (let k = last_i + 1; k < n; k++) {
      if (bars[k].h > bars[seg_h].h) seg_h = k;
      if (bars[k].l < bars[seg_l].l) seg_l = k;
    }
    const tail = out[out.length - 1];
    if (tail[1] === "H") {
      if (bars[seg_l].l < tail[2]) out.push([seg_l, "L", bars[seg_l].l]);
    } else {
      if (bars[seg_h].h > tail[2]) out.push([seg_h, "H", bars[seg_h].h]);
    }
  }
  return out;
}

function find_zhongshu(bis, n_bar, price) {
  if (bis.length < 5) return null;
  const cands = [];
  /* [ZS-3BI] 原来取连续 4 个笔端点, 每次 4 笔取 min(高)/max(低) 算重叠区。
     问题: 4 笔里 min(高)/max(低) 把一段单边行情也当成震荡。实例 601212:
     高 7.68 → 低 5.35 → 高 5.78 → 低 4.69, 算出 zg=5.78 zd=5.35,
     但 08-28至 10-23 一路下跌, 没有任何一段真在 5.35~5.78 横盘 → 画出来是个假中枢。
     标准缠论中枢是「连续三笔重叠」, 故改为严格取 3 笔。 */
  for (let i = 0; i <= bis.length - 3; i++) {
    const seg = bis.slice(i, i + 3);
    const lows = seg.filter(function(x){ return x[1] === "L"; }).map(function(x){ return x[2]; });
    const highs = seg.filter(function(x){ return x[1] === "H"; }).map(function(x){ return x[2]; });
    if (!lows.length || !highs.length) continue;
    const zg = Math.min.apply(null, highs);
    const zd = Math.max.apply(null, lows);
    if (zg > zd) cands.push({ zg: zg, zd: zd, start: seg[0][0], end: seg[seg.length - 1][0] });
  }
  if (!cands.length) return null;
  let last = cands[cands.length - 1];
  const mark = bis.length ? bis[bis.length - 1][0] : 0;
  for (let i = cands.length - 1; i >= 0; i--) {
    if (mark - cands[i].end <= 20) { last = cands[i]; break; }
  }
  /* [C方案] 有效性判定: 中枢只描述震荡区间, 价格远离后即失去参考意义。
     保留 zg/zd 供计算层使用(止损位/买点1-2/状态A-C 依赖它), 只加标记供展示层决定怎么说。 */
  var _zsP = (typeof price === "number" && isFinite(price)) ? price : 0;
  var _valid = true, _distPct = 0, _zsState = "in";
  if (_zsP > 0 && last.zg > 0 && last.zd > 0) {
    if (_zsP > last.zg) {
      _distPct = (_zsP - last.zg) / last.zg;
      _zsState = (_distPct <= 0.15) ? "in" : "up";
    } else if (_zsP < last.zd) {
      _distPct = (last.zd - _zsP) / last.zd;
      _zsState = (_distPct <= 0.10) ? "in" : "down";
    } else {
      _distPct = 0;
      _zsState = "in";
    }
    _valid = (_zsState === "in");
  }
  return { zg: last.zg, zd: last.zd, start: last.start, end: last.end,
           valid: _valid, distPct: _distPct, zsState: _zsState };
}



// ===== 启运 v6 规则内核 (2026-11 定稿: L1/L2 两层 + 决策层 + 账户层) =====
// ============================================================
// 启运 v6 规则核心 (JS port, 2026-11 定稿)
// [P20-FIX] 原文此处写四基础件 gap_check / limit_check / zone_tag / trail_stop,
//   经全文核对这四项均无实现、无调用, 属 v0.6 早期规划残留, 不作为本文件职责声明。
// 本文件实际结构见下方三层分工(信号层/决策层/账户层), 以三层为准。
// 口径与 /sdcard/Download/启运.md v0.6 完全一致, 不得擅自改动阈值
// ============================================================

var QY_STOP_MIN_PCT = 0;   /* [V05-REPLACE] v05 不设止损距离下限 */
/* [V05-REPLACE] 止损上限与盈亏比门槛(v05 口径):
   v05 不设止损距离下限、不设盈亏比下限;
   止损距离不再设上限阈值(原先 >10% 仅警告, 该常量已随 v0.6 内核清理删除);
   盈亏比只在 QY_RR_MIN > 0 时才过滤, 当前为 0 即永不触发。 */
var QY_RR_MIN = 0;            /* [V05-REPLACE] v05 不设盈亏比下限 */
var QY_RISK_PCT = 0.02;         /* [V05-REPLACE] 单笔风险 = 当前总资产 x 2% (qiyun_v05.js 原文) */

/* ===== [2pct] 当前总资产 / 单笔风险 计算链 (v0.6) =====
   口径(用户拍板): 单笔风险 = 当前总资产 x 2%
   当前总资产 = 现金 + 持仓市值(按现价算, 现价取不到则回退成本价)
   注意: 本段【只在宿主侧用】, 不得加进 buildCalcSource 的 refs —— 它引用
   FileManager / posLoadAll, 注入 WebView 会直接报错(与先前白屏同源)。
   WebView 侧仍读 __HSCFG.risk 一个数字, 由宿主算好下发。 */
var _QY_PX = {};   /* 现价缓存 {code: price}, 由主链取数后回填, 纯内存不落盘 */
function qySetPx(code, px) {
  try {
    var c = String(code || ''); var v = parseFloat(px);
    if (c && v > 0) _QY_PX[c] = v;
  } catch (e) { }
}
function qyPxOf(code, cost) {
  var c = String(code || '');
  var v = _QY_PX[c];
  if (v > 0) return v;
  var k = parseFloat(cost);
  return (k > 0) ? k : 0;   /* 现价没有 -> 回退成本价, 绝不用 0 把市值抹掉 */
}
/* [0.5pct-A] 由总资金反推可用现金: 现金 = 总资金 - 持仓成本合计
   为什么需要: 首屏录入的「总资金」曾同时赋给 _CASH 与 _TOTAL, 且买入后 _CASH 从不扣减。
   后果是买股票花掉的钱仍在现金里, 而 qyAssetNow 又把持仓市值加一遍 -> 同一笔钱算两遍。
   这里按持仓成本从总资金里扣出去, 使 _CASH 接近真实可用现金。
   (用成本而非现价: 总资金本身是「本金」概念, 持仓成本不影响本金总额; 用现价反而会把浮盈算进现金)
   仅在读取总资金/持仓文件后调用, 不联网、不落盘。 */
function qyCashDerive(total) {
  var T2 = parseFloat(total);
  if (!(T2 > 0)) return 0;
  var costSum = 0;
  try {
    var all = posLoadAll();
    for (var k in all) {
      if (!Object.prototype.hasOwnProperty.call(all, k)) continue;
      var p = all[k];
      if (!p || !(p.shares > 0)) continue;
      var c = parseFloat(p.cost);
      if (!(c > 0)) continue;     /* 成本缺失的持仓不计入扣除, 宁可高估现金也不误减 */
      costSum += c * p.shares;
    }
  } catch (e) { costSum = 0; }
  var cash = T2 - costSum;
  if (cash < 0) cash = 0;    /* 成本超过总资金(数据异常)时不出现负现金 */
  return Math.round(cash * 100) / 100;
}
function qyAssetNow() {
  var cash = 0, total = 0;
  try { cash = (typeof _CASH === 'number' && isFinite(_CASH)) ? _CASH : 0; } catch (e1) { cash = 0; }
  try { total = (typeof _TOTAL === 'number' && isFinite(_TOTAL)) ? _TOTAL : 0; } catch (e2) { total = 0; }
  if (!(cash > 0) && !(total > 0)) { try { var _c = capLoad(); if (_c > 0) { cash = _c; total = _c; } } catch (e3) { } }
  /* 修复: _CASH 实际存的是"总资金"(持仓后不与现金分离), 必须按成本扣减才算真现金;
     否则 asset = 总资金 + 现价市值, 浮盈被重复计算一次 */
  var _tot = (total > 0) ? total : cash;
  if (_tot > 0) { try { cash = qyCashDerive(_tot); } catch (e5) { } }
  var mv = 0, miss = [];
  try {
    var all = posLoadAll();
    for (var k in all) {
      if (!Object.prototype.hasOwnProperty.call(all, k)) continue;
      var p = all[k];
      if (!p || !(p.shares > 0)) continue;
      var px = qyPxOf(k, p.cost);
      if (!(px > 0)) { miss.push(k); continue; }
      if (!(_QY_PX[String(k)] > 0)) miss.push(k);
      mv += px * p.shares;
    }
  } catch (e4) { }
  return { cash: cash, total: cash + mv, mv: mv, asset: cash + mv, miss: miss };
}
function qyRiskAmt() {
  var a = null;
  try { a = qyAssetNow(); } catch (e) { a = null; }
  var base = a ? a.asset : 0;
  /* [FIX-P0-8] 资产算不出来时返回 0(风险未知), 不再回落写死的 500 */
  if (!(base > 0)) return 0;
  var amt = base * QY_RISK_PCT;
  if (!(amt > 0)) return 0;   /* [FIX-P0-8] 同上: 算不出来就是 0 */
  return Math.round(amt * 100) / 100;
}







// ===== huansu decision layer (JS port of state_L1 / pos_size / scan_buys / backtest) =====
/* core inlined above */



function secondary_pullback(bars, bi, v20) {
  const highs = bi.filter(p => p[1] === "H");
  if (highs.length < 2) {
    return { pb: null, prev_high: highs.length ? highs[highs.length - 1][2] : null };
  }
  const prev_high = highs[highs.length - 2][2];
  const last_high = highs[highs.length - 1];
  const broke = last_high[2] > prev_high && bars[last_high[0]].v >= 1.5 * v20;
  return { pb: !broke, prev_high, last_high: last_high[2] };
}



/* ===== [V05-REPLACE] 以下交易规则逐字取自 qiyun_v05.js, 2026-11 替换启运旧规则 ===== */
// 找上方前高：在最近 lookback 根内，取高于现价的局部最高点（按 5 根窗口找极值）
function prevHighs(bars, price, lookback){
  var n=bars.length;
  var seg=bars.slice(Math.max(0,n-lookback));
  var res=[];
  for(var i=2;i<seg.length-2;i++){
    var h=seg[i].h;
    if(h>price && h>=seg[i-1].h && h>=seg[i-2].h && h>=seg[i+1].h && h>=seg[i+2].h){
      var dup=false;
      for(var k=0;k<res.length;k++){ if(Math.abs(res[k]/h-1)<0.005 || Math.abs(res[k]-h)/h<0.005) dup=true; }
      if(!dup) res.push(h);
    }
  }
  res.sort(function(a,b){return a-b;});
  return res;
}

/* [QY-SCORE-LADDER] 评分价目表: 把 qyKeyLevel 的候选位拉平成 {key,score,kinds,side} 数组
   用途: 买点表重排 / 每档挂评分 / 止盈口径①取位。
   注意: score 是【相对强度】不是概率, 5.89 分 ≠ 58.9% 会到 5.72。 */
function qyScoreLadder(bars, price){
  var out = [];
  try{
    if (typeof qyKeyLevel !== "function" || !(price > 0)) return out;
    var kr = qyKeyLevel(bars, null, price, null);
    if (!kr) return out;
    var seen = {};
    function push(o){
      if (!o || !(o.key > 0)) return;
      var k = Math.round(o.key * 100) / 100;
      if (seen[k]) return;
      seen[k] = 1;
      out.push({ key: k, score: Number(o.score) || 0, kinds: o.kinds || o.cls || [], src: o.src || "" });
    }
    var arr = (kr.cands && kr.cands.length) ? kr.cands : [kr];
    for (var i = 0; i < arr.length; i++) push(arr[i]);
    push(kr);
  }catch(e){}
  return out;
}

/* ---------- qyResistLadder: 【阻力侧】关键位评分价目表 [RESIST-SIDE] ----------
   为何需要它: 原 qyKeyLevel 是买点侧专用, A前低/B密集区/C向下缺口/D分位/E整数
   五类候选项全都在内部硬编码 key < price, 结构上永远不产出上方阻力位。
   所以要挑「上方止盈位」必须另开一条对称的候选链, 打分公式完全沿用原口径:
     base:  A前高3.0  B密集2.0  C向上缺口2.0  D分位1.5  E整数1.0
     共振:  ±0.5ATR 内归为一簇, 簇内类别数 n -> fscore = 最高base + (n-1)*1.0 + near
     门槛:  fscore < 2 淘汰;  gap 超出 winPct 窗口的直接不入选
   注意: score 是【相对强度】不是概率, 5.89 分 ≠ 58.9% 会到 5.72。 */
function qyResistLadder(bars, price, winOverride){
  var empty = { key:0, score:0, kinds:[], src:'真空', cands:[] };
  try{
    if(!bars || bars.length < 5 || !(price > 0)) return empty;
    var n = bars.length;
    var _A = atr(bars, 14) || price * 0.02;
    var atrPct = _A / price * 100;
    var _ms = qyMissStat(bars, Math.min(250, Math.max(60, (bars&&bars.length?bars.length:0)-1)));
    var winPct = (_ms && _ms.ok && _ms.winPct > 0) ? _ms.winPct : null;
    var _tol = _A * 0.5;
    var raw = [];

    /* [TP-WIN] 止盈侧窗口: 买点用 qyMissStat 的 missUp(失守概率), 止盈不该套同一个口径。
       止盈上限由用户口径①给出: 距离 <= 止损距离x2, 调用方直接传这个百分比进来最贴合。
       winOverride 不传时仍回退 missUp 口径(向后兼容)。 */
    winPct = (winOverride > 0) ? winOverride : ((_ms && _ms.ok && _ms.winPct > 0) ? _ms.winPct : null);

    /* ---- A 前高: 61 根窗口, 5点局部极值, 剔除地量根 ---- */
    var vAvg = qyVAvg(bars, 20, true);
    /* [TP-WIN61] 买点侧前低只看 61 根(近期支撑才有效); 止盈侧放宽到 120 根,
       因为阻力一旦被突破就不再是阻力, 取更早的高点容易拿到已失效的位。120 根兼顾覆盖与时效。 */
    var st1 = Math.max(0, n - 120), _aList = [];
    for(var i = st1; i < n - 1; i++){
      var b = bars[i]; if(!b || !(b.h > 0)) continue;
      var isHigh = true;
      for(var k = i - 2; k <= i + 2; k++){
        if(k < st1 || k >= n - 1 || k === i) continue;
        if(bars[k] && bars[k].h > 0 && bars[k].h > b.h){ isHigh = false; break; }
      }
      if(!isHigh) continue;
      if(vAvg > 0 && Number(b.v) > 0 && Number(b.v) < vAvg * 0.5) continue;
      var scA = qyKeyScore(b.h, price, atrPct, false, winPct);
      if(!scA) continue;
      /* [TP-MULTI] 买点侧 A 类只留 near 最高的一个(只要一个最硬支撑);
         止盈侧必须留多个前高, 否则永远只有一个候选、凑不出止盈1与止盈2。
         这里全部保留, 后续靠 ±0.5ATR 共振聚合去重, near 用于簇内择优。 */
      _aList.push({ key: b.h, cls: 'A', src: '前高', why: '前期显著高点 ' + b.h.toFixed(2), _sc: 3, near: scA.near, idx: i });
    }
    _aList.sort(function(x, y){ return y.near - x.near; });
    for(var ai = 0; ai < _aList.length && ai < 6; ai++) raw.push(_aList[ai]);

    /* ---- B 上方成交密集区: 120 根窗口, 按 (h+l)/2 加权成交额分桶 ---- */
    var _binPct = Math.max(0.5, atrPct * 0.5);
    var _bStep = price * _binPct / 100;
    if(_bStep > 0){
      var _bSeg = bars.slice(Math.max(0, n - 120));
      var _bMap = {};
      for(var bi = 0; bi < _bSeg.length; bi++){
        var bb = _bSeg[bi]; if(!bb || !(bb.h > 0) || !(bb.l > 0)) continue;
        var tpx = (bb.h + bb.l) / 2;
        var bk = Math.floor(tpx / _bStep);
        if(!_bMap[bk]) _bMap[bk] = { amt: 0, cnt: 0, sum: 0 };
        _bMap[bk].amt += tpx * (Number(bb.v) || 1); _bMap[bk].cnt++; _bMap[bk].sum += tpx;
        _bMap[bk].last = Math.max(0, n - 120) + bi;
      }
      var _bAbove = [], _bTot = 0;
      for(var bkey in _bMap){
        if(!_bMap.hasOwnProperty(bkey)) continue;
        var bo = _bMap[bkey]; var bcen = bo.sum / bo.cnt;
        _bTot += bo.amt;
        if(bcen > price) _bAbove.push({ cen: bcen, amt: bo.amt, cnt: bo.cnt, last: (bo.last || 0) });
      }
      _bAbove.sort(function(x, y){ return y.amt - x.amt; });
      if(_bAbove.length && _bTot > 0){
        var b0 = _bAbove[0];
        raw.push({ key: b0.cen, cls: 'B', src: '密集区', why: '上方成交密集区 ' + b0.cen.toFixed(2) + ' (占额 ' + (b0.amt / _bTot * 100).toFixed(1) + '%)', _sc: 2, idx: (b0.last || -1) });
      }
    }

    /* ---- C 向上缺口: 取未回补的向上缺口下沿作为阻力 ---- */
    if(typeof qyGapList === 'function'){
      var gl = qyGapList(bars, 120) || [];
      for(var gi = 0; gi < gl.length; gi++){
        var g = gl[gi];
        if(!g || !g.up || !(g.from > 0)) continue;
        raw.push({ key: g.from, cls: 'C', src: '缺口', why: '向上缺口下沿 ' + g.from.toFixed(2), _sc: 2, idx: (g.i !== undefined ? g.i : -1) });
      }
    }

    /* ---- D 统计分位: 上方 P80 / P90 ---- */
    /* [ABCD-D-GATE-SELL] 卖出侧镜像门控: 与买入侧 qyKeyLevel 的 [ABCD-D-GATE] 完全对称。
       问题: 买入侧 L2040 已有 _dOn 门控(仅当 price 落在 250日 P25~P75 内才启用 D 类候选),
       卖出侧 qyResistLadder 此前【无任何门控】, 直接 push P80/P90 两类 D 候选。
       后果: 现价已跌到 P25 下方(弱势区)时, 主链路(A/B/C/E)按门控判断不推,
       但旁路 D 仍照推 P80/P90 两条上方压力, 表现为「明明在低位, 却给出两条挂在半山腰的止盈」,
       即用户此前观察到的 A+D+E 三线并存成因之一。
       口径(用户拍板 D 补): 不删, 只补门控。price 不在 P25~P75 区间(容差 _tol)内时,
       D 类候选一条都不生成, 与买入侧同判据、同容差、同方向(镜像)。 */
    var _dOnS = false, _dP25S = 0, _dP75S = 0;
    var _dCl = [];
    for(var di = Math.max(0, n - 250); di < n; di++){ if(bars[di] && bars[di].c > 0) _dCl.push(bars[di].c); }
    if(_dCl.length >= 60){
      _dCl.sort(function(x, y){ return x - y; });
      var _dq = function(p){ return _dCl[Math.min(_dCl.length - 1, Math.floor(p * _dCl.length))]; };
      _dP25S = _dq(0.25); _dP75S = _dq(0.75);
      _dOnS = (price >= _dP25S - _tol && price <= _dP75S + _tol);
      if(_dOnS){
        var _dP80 = _dq(0.80), _dP90 = _dq(0.90);
        if(_dP80 > 0 && _dP80 > price) raw.push({ key: _dP80, cls: 'D', src: '分位', why: '统计分位 P80 ' + _dP80.toFixed(2), _sc: 1.5 });
        if(_dP90 > 0 && _dP90 > price) raw.push({ key: _dP90, cls: 'D', src: '分位', why: '统计分位 P90 ' + _dP90.toFixed(2), _sc: 1.5 });
      }
    }

    /* ---- E 整数关口: 上方最近一档 ---- */
    var step = qyRoundStep(price);
    var rk = Math.ceil(price / step) * step;
    if(rk > 0 && rk > price) raw.push({ key: rk, cls: 'E', src: '整数', why: '上方整数关口 ' + rk.toFixed(2), _sc: 1 });

    /* ---- 统一过滤: 方向必须朝上 ---- */
    var keep = [];
    for(var ri = 0; ri < raw.length; ri++){
      var rr = raw[ri];
      var scx = qyKeyScore(rr.key, price, atrPct, false, winPct);
      if(!scx) continue;
      rr.near = scx.near; rr.gapPct = scx.gapPct;
      /* [QFACTOR-WIRE] 阻力位质量: 压力语义下收在 key 下方才算守住(sideDown:false) */
      var _qo = qyQuality({ bars: bars, key: rr.key, idx: (rr.idx !== undefined ? rr.idx : -1), sideDown: false, atrV: _A, tol: _tol, kinds: [rr.cls] });
      rr.q = (_qo && _qo.q !== undefined) ? _qo.q : 0.5;
      rr.qd = _qo || null;
      keep.push(rr);
    }
    if(!keep.length) return empty;

    /* ---- 共振聚合: 价格升序单链归簇 ---- */
    keep.sort(function(x, y){ return x.key - y.key; });
    var cls = [];
    for(var ci = 0; ci < keep.length; ci++){
      var lastC = cls[cls.length - 1];
      if(lastC && (keep[ci].key - lastC[lastC.length - 1].key) <= _tol) lastC.push(keep[ci]);
      else cls.push([keep[ci]]);
    }

    var picked = [];
    for(var cj = 0; cj < cls.length; cj++){
      var grp = cls[cj];
      var seen = {}, kinds = [], maxB = 0, rep = null;
      for(var gj = 0; gj < grp.length; gj++){
        var it = grp[gj];
        if(!seen[it.cls]){ seen[it.cls] = 1; kinds.push(it.cls); }
        var bs = (it._sc || 0);
        if(bs > maxB){ maxB = bs; rep = it; }
        else if(bs === maxB && rep){
          var _nIt = it.near || 0, _nRp = rep.near || 0;
          if(_nIt > _nRp || (_nIt === _nRp && Math.abs(it.key - price) < Math.abs(rep.key - price))) rep = it;
        }
      }
      if(!rep) continue;
      var kindN = kinds.length;
      var fscore = maxB + (kindN - 1) * 1.0 + (rep.near || 0);
      if(fscore < 2) continue;
      var tag = kinds.slice(0).sort().join('+');
      /* [QFACTOR-WIRE] 簇质量: 用整簇类别列表重算一次(Q4 共振质量) + 成员 q 均值, 两路等权 */
      var _qg = qyQuality({ bars: bars, key: rep.key, idx: (rep.idx !== undefined ? rep.idx : -1), sideDown: false, atrV: _A, tol: _tol, kinds: kinds });
      var _qs = 0, _qc = 0;
      for(var _qi = 0; _qi < grp.length; _qi++){ if(grp[_qi].q !== undefined){ _qs += grp[_qi].q; _qc++; } }
      var _qMem = _qc ? (_qs / _qc) : 0.5;
      var qAgg = Math.round((((_qg && _qg.q !== undefined ? _qg.q : 0.5) + _qMem) / 2) * 1000) / 1000;
      /* [QFACTOR-SORT] scoreQ = score * (1 + q), 与买卖两侧同一口径 */
      var scoreQ = Math.round(fscore * (1 + qAgg) * 1000) / 1000;
      picked.push({
        key: rep.key,
        src: (kindN > 1 ? ('共振 ' + tag) : rep.src),
        why: (kindN > 1 ? ('共振簇[' + tag + '] ' + grp.length + ' 个候选收敛于 ' + rep.key.toFixed(2)) : rep.why),
        score: fscore,
        q: qAgg,
        scoreQ: scoreQ,
        qd: _qg || null,
        gapPct: rep.gapPct,
        kinds: kinds.slice(0)
      });
    }
    if(!picked.length) return empty;
    /* [QFACTOR-SORT] 先按 scoreQ(含质量) 排, 相同再回退纯 score */
    picked.sort(function(x, y){ return (y.scoreQ - x.scoreQ) || (y.score - x.score); });
    /* 去重: 同一价位只留最高分的一次 */
    var uniq = [], seenK = {};
    for(var ui = 0; ui < picked.length; ui++){
      var kk = Math.round(picked[ui].key * 100) / 100;
      if(seenK[kk]) continue;
      seenK[kk] = 1;
      uniq.push(picked[ui]);
    }
    return { key: uniq[0].key, score: uniq[0].score, kinds: uniq[0].kinds, src: uniq[0].src, cands: uniq };
  }catch(e){ return empty; }
}

/* qyPlanV05(bars, price, cash, holdShares)
   止损 / 止盈三档 / 买点三档 / 股数
   [FIX-STOP-1] 止损口径改为用户定稿: min(20日最低, 60日高 x 0.975)
     旧写法 min(low20, low60) * 0.98 已废: 它既把 60 日最低当结构(那是"已经新低"),
     又整体再跌 2%, 与持仓侧 5298-5304 的口径不一致, 同一只票两处给出两个止损。
   [FIX-STOP-2] 20 日窗口排除当日 K 线: 含当日则今天创新低 -> 止损=今天低点,
     止损永远追着价格往下跑, 永不触发。
   止盈 = 上方前高，超 4*ATR 截断为 price+4*ATR，无前高 price+2*ATR；三档 base / base-A / base-2*A
   买点 = [今日最低-0.5*ATR, min(low20,low60), 现价]
   股数 = floor(总资产*2% / (买价-止损) / 100) * 100  */
function qyPlanV05(bars, price, cash, holdShares, planSpec){
  /* [L3-BIND] 订单流结果由调用方异步取得后经 planSpec.flow 注入; 缺省 = null = 未判 */
  var _l3Out = (planSpec && planSpec.flow) ? planSpec.flow : null;
  cash = (typeof cash === "number" && isFinite(cash)) ? cash : 0;
  holdShares = (typeof holdShares === "number" && isFinite(holdShares)) ? holdShares : 0;
  var n = bars.length;
  var last = bars[n-1];
  var todayLow = last.l;
  var closes = [], i;
  for(i=0;i<n;i++) closes.push(bars[i].c);
  var A = atr(bars, 14) || (price*0.02);   /* v05 用 ATR14 */

  /* [FIX-STOP-2] 20 日窗口 = 不含当日的前 20 根; 60 日窗口同理(60 日高要用历史高点) */
  var w20 = bars.slice(Math.max(0,n-1-20), n-1);
  var w60 = bars.slice(Math.max(0,n-1-60), n-1);
  if(!w20.length) w20 = bars.slice(0, Math.max(0,n-1));
  if(!w60.length) w60 = w20;
  var low20 = Infinity, high60 = -Infinity;
  for(i=0;i<w20.length;i++) if(w20[i].l < low20) low20 = w20[i].l;
  for(i=0;i<w60.length;i++) if(w60[i].h > high60) high60 = w60[i].h;
  if(!(low20 < Infinity)) low20 = price;
  if(!(high60 > -Infinity)) high60 = price;

  /* 1) [FIX-STOP-1] 止损 = min(20日最低, 60日高 x 0.975) —— 取离现价更远的那个
     与宿主持仓侧 5298-5304 完全同口径, 两处不再并存两套止损。 */
  var struct = Math.min(low20, high60*0.975);
  var stop = Math.round(struct*100)/100;
  /* [FIX-LOCK] 止损锁定: 持仓里已记过 stop 就永远用那个数, 不再按新数据重算.
     重新计算只在「还没买」或「已清仓」时发生. */
  var stopLocked = false;
  if (planSpec && Number(planSpec.lockedStop) > 0) { stop = Number(planSpec.lockedStop); stopLocked = true; }
  var stopDist2 = price - stop;
  var stopDist = price - stop;
  var stopPct = price>0 ? stopDist/price : 0;
  /* [FIX-STOP-GATE-10] 10% 止损距离上限在此真正生效, 且【锁死止损不豁免】。
     问题: 旧版 stopPct 只计算不判定, lockedStop 直接从 planSpec 注入 stop,
     601212 实测 stopPct=10.66% > 10% 仍然照常导出、照常算股数。
     口径(用户拍板): MAX_STOP=0.10 —— 止损离现价超过 10% 直接淘汰, 不看它是不是锁死的。
     推理: 锁死是为了「持仓中途不改止损」, 不是为了「允许一笔超风险的新建仓」;
     如果锁定值本身已超 10%, 那这笔持仓的风险预算从第一天就不成立, 必须报出来。
     处理: 只标记不加改 —— stop 本身不重算(锁死语义不变), 新增 stopOver10 字段供上层和
     scan_buys 联手拦截, 并在 stopNote 中写明超出幅度与处理口径, 不静默通过。 */
  var MAX_STOP_PCT = 0.10;
  var stopOver10 = (price > 0 && stopPct > MAX_STOP_PCT + 1e-9);

  /* 2) 止盈三档 */
  var cap = 4*A;
  var highs = prevHighs(bars, price, 120);
  var tpSrc = "", base = null;
  var nearHigh = highs.length ? highs[0] : null;
  if(nearHigh && (nearHigh-price) <= cap){
    base = nearHigh; tpSrc = "上方最近前高 "+nearHigh.toFixed(2);
  } else if(nearHigh && (nearHigh-price) > cap){
    base = price + cap; tpSrc = "前高 "+nearHigh.toFixed(2)+" 距现价 "+((nearHigh/price-1)*100).toFixed(1)+"% 超 4×ATR，按 4×ATR 截断";
  } else {
    base = price + 2*A; tpSrc = "上方无前高，按 2×ATR 兜底";
  }
  var tp1 = Math.round(base*100)/100;
  var tp2 = Math.round((base-A)*100)/100;
  var tp3 = Math.round((base-2*A)*100)/100;
  /* [QY-SCORE-PRELUDE] 评分池/止盈上限须在 cand 之前算好 */
  var _lad = qyScoreLadder(bars, price);
  var _stopDistNow = price - stop;
  var _tpCap = (_stopDistNow > 0) ? _stopDistNow * 2 : price * 0.10;
  /* [TP-RESIST-FIX] 止盈候选必须取自【阻力侧】, 不能取 _lad(支撑侧)。
     根因: qyScoreLadder -> qyKeyLevel 是买点侧专用, A前低/B密集/C向下缺口/D分位/E整数
     五类候选全部硬编码 key < price, 结构上永远产不出上方位。旧写法从 _lad 里筛 key > price,
     结果恒为空数组, 止盈永远取不到评分位(本轮之前 tpScore1/2 一直是空)。
     修法: 改用 qyResistLadder(对称阻力候选链), 窗口直接传「止损距离x2 占现价的百分比」,
     与口径①「上方评分最高且距离 <= 止损距离x2」完全一致。 */
  var _resWin = (price > 0 && _tpCap > 0) ? (_tpCap / price * 100) : null;
  var _res = qyResistLadder(bars, price, _resWin);
  var _up = [];
  for (var _ui0 = 0; _ui0 < _res.cands.length; _ui0++) {
    var _u0 = _res.cands[_ui0];
    if (_u0.key > price && _u0.key <= price + _tpCap) _up.push(_u0);
  }
  _up.sort(function(a,b){ return b.score - a.score; });
  var cand = [tp1,tp2,tp3].filter(function(x){ return x>price; });
  cand.sort(function(a,b){return a-b;});
  while(cand.length<3){ var nx = Math.round((cand[cand.length-1]+A)*100)/100; cand.push(nx); }
  var tps = cand.slice(0,3);
  /* [QY-TP-SCORE] 评分口径①优先: 有评分位就用评分位作止盈1/2, 其余用价格候选补齐。
     只换目标位, 不改止盈三档的语义。 */
  var _tpFinal = [];
  var _s1 = _up.length ? Math.round(_up[0].key*100)/100 : null;
  var _s2 = _up.length > 1 ? Math.round(_up[1].key*100)/100 : null;
  if (_s1) _tpFinal.push(_s1);
  if (_s2 && _s2 !== _s1) _tpFinal.push(_s2);
  for (var _ci = 0; _ci < cand.length && _tpFinal.length < 3; _ci++) {
    if (_tpFinal.indexOf(cand[_ci]) < 0) _tpFinal.push(cand[_ci]);
  }
  _tpFinal.sort(function(a,b){return a-b;});
  if (_tpFinal.length >= 3) tps = _tpFinal.slice(0,3);

  /* 3) 买点三档
     [FIX-BUY-1] 档3 = 现价 本质不是"买点", 而是"市价单"。旧代码把它和两个挂单价并列,
     等于任何时刻都推一条"立即买入"建议。这里保留价位(下游按 no 索引 sizes),
     但标记 kindImmediate, 由 scan_buys 下发给决策层/展示层剔除。
     [FIX-BUY-2] 档2 结构位 = struct。struct 现已包含 60日高x0.975 这一支,
     意味着当 60 日高距现价很近时 buy2 可能高于现价 —— 那不是"等跌到"而是"追高",
     方向(dir)由 scan_buys 按 buy<=price 实际判定, 不再硬编码。 */
  var buy1 = Math.round((todayLow-0.5*A)*100)/100;
  /* [FIX-BUY2-CONFIRM] 档2 从 struct 改为 struct + 0.5*ATR。
     旧版 buy2 = round(struct,2) 与 stop = round(struct,2) 是同一个数, d = buy2-stop 恒为 0,
     任何行情下都走「买价低于止损」分支产出 0 股 —— 档2 结构性恒不可用。
     语义修正: 档2 不是入场位, 而是「确认位」—— 价格触及结构位后还要收回结构位上方半个 ATR
     才算真到位, 只摸一下就是虚破(对应裸 K 验真「触及关键位后收盘收回上方」)。
     与止损取结构位(struct)的口径自洽: 止损在结构位, 确认位在结构位上方半 ATR, 两者不再同一数。 */
  var buy2 = Math.round((struct + 0.5*A)*100)/100;
  var buy3 = Math.round(price*100)/100;
  /* [FIX-CLEAN-BK] 删除死变量 _bk = ["limit","struct","immediate"]: 定义后全文零引用。
     "immediate" 这一档位类型语义改由 res.push 的 kindImmediate 字段承载(见 scan_buys)。 */
  /* [QY-SCORE-RERANK] 买点三档按评分重排 (用户 10-28 拍板: "重排", 旧档位不留参考列)
     旧: 固定 buy1(今低-0.5ATR) / buy2(struct+0.5ATR) / buy3(现价)
     新: 从评分池里挑价格 >= struct 的位, 按 score 降序取前 3;
         评分池不足 3 个时, 退回旧档位补齐(标注 src=formula, 但这属于兜底不是并存)。
     旧的 4.81/4.55/4.97 不再出现在表里。 */
  var _buyRerank = [];
  var _buysSrc = "评分重排";
  for (var _li = 0; _li < _lad.length; _li++) {
    var _e = _lad[_li];
    if (!(_e.key > 0)) continue;
    if (!(stop > 0) || _e.key <= stop) continue;          /* 低于止损的位不能当买点 */
    if (_e.key > price * 1.02) continue;                  /* 高出现价 2% 以上 = 追高, 不列 */
    _buyRerank.push(_e);
  }
  _buyRerank.sort(function(a,b){ return b.score - a.score; });
  if (_buyRerank.length > 3) _buyRerank = _buyRerank.slice(0,3);
  var _buyScoreMap = {};   /* 价 -> 评分, 供下游挂列 */
  for (var _mi = 0; _mi < _buyRerank.length; _mi++) {
    _buyScoreMap[Math.round(_buyRerank[_mi].key*100)] = _buyRerank[_mi];
  }
  /* [FIX-BUY3-COUNT] 买点档位必须凑满 3 档, 缺档用公式候选补齐。
     旧逻辑只在 buys.length<1 时兜底, 实测 601212 评分池只剩 4.93/4.76 两档时永远补不到第三档,
     导致 scan_buys 只吐 2 条、决策层缺一个备选位。
     补位规则: 按 [buy1(今低-0.5ATR), buy2(struct+0.5ATR), buy3(现价)] 顺时针尝试,
     只接受「> stop(高于止损) 且 <= price*1.02(不追高) 且 与已有档差>=0.01」的位,
     补进来的档位不带评分(_buyScoreMap 查不到即 score=null), 由下游按公式档展示。 */
  var buys = [];
  for (var _ri = 0; _ri < _buyRerank.length; _ri++) buys.push(Math.round(_buyRerank[_ri].key*100)/100);
  /* [FIX-BUY3-NOT-BUY] buy3 = 现价 是市价单, 不是挂单买点。旧代码在评分池为空时
     直接 buys=[buy1,buy2,buy3], 等于每次都给一条「现价立即买入」, 与 L814 注释自相矛盾。
     现改为: 公式兜底只取 buy1/buy2(真正低于现价的挂单位), 现价档永不进 buys;
     并如实标注 _buysSrc, 不再谎称「评分重排」。 */
  if (buys.length < 1) {
    var _f123 = [buy1, buy2].filter(function(x){ return x>0 && (!(stop>0) || x>stop) && x<=price*1.02; });
    var _fUniq = [];
    for (var _fi0=0;_fi0<_f123.length;_fi0++){
      var _v0 = Math.round(_f123[_fi0]*100)/100;
      var _dup0 = false;
      for (var _dj=0;_dj<_fUniq.length;_dj++){ if (Math.abs(_fUniq[_dj]-_v0)<0.01){ _dup0=true; break; } }
      if (!_dup0) _fUniq.push(_v0);
    }
    buys = _fUniq; _buysSrc = "公式兜底(评分池为空, 现价档已剔除)";
  }
  else if (buys.length < 3) {
    var _fillSrc = [buy1,buy2,buy3], _filled = 0;
    for (var _fi = 0; _fi < _fillSrc.length && buys.length < 3; _fi++) {
      var _f = Math.round(_fillSrc[_fi]*100)/100;
      if (!(_f > 0)) continue;
      if (stop > 0 && _f <= stop) continue;
      if (_f > price*1.02) continue;
      var _dup = false;
      for (var _di = 0; _di < buys.length; _di++){ if (Math.abs(buys[_di]-_f) < 0.01){ _dup = true; break; } }
      if (_dup) continue;
      buys.push(_f); _filled++;
    }
    if (_filled > 0) _buysSrc = "评分重排+公式补" + _filled + "档";
  }

  /* [QY-TP-SCORE] 止盈口径①(用户授权): 止盈1 = 上方评分最高且距离 <= 止损距离 x2 的位;
     再往上取下一个评分为止盈2。理由: 尊重评分, 但不为等遥远高分位把浮盈吐回去。
     止损距离以 plan.stop 为基准 → 现价 - stop。 */
  /* [FIX-TP-DUP] 旧代码在此处又把 _lad(支撑侧)里 key>price 的项 push 进 _up,
     但 _lad 全部 key<price, 这段永远 push 0 个; 若将来评分池口径变动则会造成重复项。
     评分位已由 qyResistLadder 在上面取好, 这里只做去重校验, 不再重复收集。 */
  (function(){ var seen = {}; var uniq = [];
    for (var _pi = 0; _pi < _up.length; _pi++) {
      var _pkk = Math.round(_up[_pi].key*100);
      if (seen[_pkk]) continue; seen[_pkk] = 1; uniq.push(_up[_pi]);
    }
    _up = uniq;
  })();
  _up.sort(function(a,b){ return b.score - a.score; });
  var _tpScore1 = _up.length ? Math.round(_up[0].key*100)/100 : null;
  var _tpScore1Sc = _up.length ? _up[0].score : null;
  var _tpScore2 = _up.length > 1 ? Math.round(_up[1].key*100)/100 : null;
  var _tpScore2Sc = _up.length > 1 ? _up[1].score : null;
  var _tpSrcSc = _up.length ? ("评分口径①上限 "+_tpCap.toFixed(2)+" (止损距离x2)") : "";
  /* [STOP-SCORE-WIRE] 止损位挂评分: 止损不是新候选, 而是问「这条止损线附近聚集了几类结构」.
     候选池用 _lad(支撑侧 qyKeyLevel) —— 止损天然落在下方, 与买点侧同源; 容差 0.5*ATR 与 ABCD 一致.
     只报分不淘汰: 分数再低止损也必须设, 该字段仅供排序与人工确认强度. */
  var _stopSc = null;
  try{
    if (typeof qyStopScore === "function" && stop > 0){
      /* [STOP-POOL-WIDE] 候选池必须用【未被买点窗口过滤】的版本重建。
         _lad = qyScoreLadder 结果, 其窗口是 qyMissStat 失守幅度(7.32%), 而止损常落在窗口外
         (本例 10.66%), 用 _lad 打分恒为 0 分。这里传一个足够大的窗口(止损距离占比+3%),
         让 4.44 附近的候选簇能进入 keep/picked, 才能真实反映该止损线旁边的结构密度。 */
      var _stopWin = (stop < price) ? ((price - stop) / price * 100 + 3) : 15;
      var _krStop = (typeof qyKeyLevel === "function") ? qyKeyLevel(bars, null, price, null, _stopWin, true) : null;
      var _stopPool = (_krStop && _krStop.rawAll && _krStop.rawAll.length) ? _krStop.rawAll : (_krStop && _krStop.cands && _krStop.cands.length ? _krStop.cands : _lad);
      _stopSc = qyStopScore(_stopPool, stop, A*0.5);
    }
  }catch(e){ _stopSc = null; }


  /* [QFACTOR-V2-WIRE] 新增止损/止盈质量评分 (不淘汰, 只给强度分供排序与人工确认) */
  var _stopQ = null, _tpQ = null;
  try{
    if (typeof qxStopScore === "function" && stop > 0 && price > 0 && A > 0){
      _stopQ = qxStopScore(bars, stop, price, A);
    }
    if (typeof qxTpScore === "function" && tps && tps.length && price > 0 && A > 0){
      _tpQ = [];
      for (var _tqi = 0; _tqi < tps.length; _tqi++){
        var _r = qxTpScore(bars, tps[_tqi], price, A);
        _tpQ.push({ tp: tps[_tqi], v: _r.v, rr: _r.rr, hh: _r.hh });
      }
    }
  }catch(e){ }

  /* [FIX-TPORDER-V2] 止盈三档顺序: 质量分只做「值不值得做」的门槛, 执行顺序一律价格升序。
     前情(V1): 上一版直接按 _tpQ 的 v 降序重排 tps, 理由写的是「第一目标要性价比最高」。
     实测反例(601212, price=4.67): v 由 rr(盈亏比)驱动, 距离越远 rr 越大 v 越大 ——
       4.88 rr=1.00 v=0.478 / 5.06 rr=1.85 v=0.523 / 5.09 rr=1.99 v=0.523 / 5.30 rr=2.99 v=0.645,
     按 v 降序必然把「最远那一档」排成止盈1, 输出 [5.09,5.06,4.88] —— 与 825 行的价格升序直接冲突,
     且语义是错的: 止盈1/2/3 是「先到先卖」的执行顺序, 越近的目标越先到, 不能按盈亏比倒排。
     口径(修正后): ① v 只用作门槛 —— 质量明显偏低(低于本组最高分 60%)的档位才被剔除;
                ② 入选档位一律按价格升序排, 保证 tps[0]<tps[1]<tps[2], 由近及远;
                ③ _tpQ 与 tps 同步重排, 下标一一对应不破。
     v 门槛不淘汰全部: 若剔除后不足 2 档则保留原顺序, 宁可少删不能删空。 */
  if (_tpQ && _tpQ.length > 1) {
    var _vMax = 0;
    for (var _tv = 0; _tv < _tpQ.length; _tv++) _vMax = Math.max(_vMax, _tpQ[_tv].v || 0);
    var _keep = [];
    for (var _tk = 0; _tk < _tpQ.length; _tk++){
      if (_vMax <= 0 || (_tpQ[_tk].v || 0) >= _vMax * 0.6) _keep.push(_tk);
    }
    if (_keep.length < 2) { _keep = []; for (var _ta = 0; _ta < _tpQ.length; _ta++) _keep.push(_ta); }
    /* 入选档位按价格升序(由近及远); 价格相同用下标稳定 */
    _keep.sort(function(a,b){
      var dp = (_tpQ[a].tp||0) - (_tpQ[b].tp||0);
      if (Math.abs(dp) > 1e-9) return dp;
      return a - b;
    });
    var _tpsSorted = [], _tpQSorted = [];
    for (var _t2 = 0; _t2 < _keep.length; _t2++){
      _tpsSorted.push(tps[_keep[_t2]]);
      _tpQSorted.push(_tpQ[_keep[_t2]]);
    }
    tps = _tpsSorted;
    _tpQ = _tpQSorted;
  }

  /* 4) 股数: total x 2% / (买价-止损) */
  var riskPct = 0.02;
  /* [FIX-ASSET] 总资产 = 现金 + 全部持仓按现价市值. 由调用方经 planSpec.totalAsset 注入;
     未注入时退回「现金 + 本股持仓市值」, 但会打标记 assetPartial 供上层提示, 不再默认正确. */
  var total = (planSpec && Number(planSpec.totalAsset) > 0) ? Number(planSpec.totalAsset) : (cash + holdShares*price);
  var assetPartial = !(planSpec && Number(planSpec.totalAsset) > 0);
  var riskAmt = total*riskPct;
  /* [FIX-STOP-GATE-10B-SIZES] 10% 总闸必须在股数层真正生效。
     旧: stopOver10 只打了标记, sizes 照算 2100/7200/1500 股, 决策层若漏读标记就会照单执行。
     现: 超限时每个买点股数一律归零, 并写明原因, 使「标记」与「可执行结果」不可能不一致。 */
  var sizes = buys.map(function(b){
    if (stopOver10) return { buy:b, shares:0, note: "止损距离 "+(stopPct*100).toFixed(2)+"% 超 10% 上限，该档停做" };
    var d = b - stop;
    if(!(d>0)) return { buy:b, shares:0, note:"买价低于止损" };
    var sh = Math.floor(riskAmt/d/100)*100;
    var cost = sh*b;
    if(sh<100){
      var need = riskAmt/d;
      return { buy:b, shares:0, note:"止损距离过大，2%风险下仅够 "+Math.floor(need)+" 股（不足 1 手）" };
    }
    return { buy:b, shares:sh, risk:Math.round(sh*d), cost:Math.round(cost), affordable: cost<=cash };
  });
  if (stopOver10) { buys = []; sizes = []; _buysSrc = "止损超 10% 上限，全部买点停做"; }

  /* [FVG-BIND] 实时求值 FVG: 最近 120 日, 只取未填满的; 现价定位供决策行使用 */
  var _fvgOut = [], _fvgAtOut = null, _fvgTxt = 'FVG 未判待';  /* 未判待=为运行, 下面覆盖 */
  try {
    if (typeof qyFVG === 'function') {
      var _fl = qyFVG(bars, 120) || [];
      for (var _fi = 0; _fi < _fl.length; _fi++) {
        if (_fl[_fi].fillPct < 100) _fvgOut.push(_fl[_fi]);
      }
      if (_fvgOut.length > 12) _fvgOut = _fvgOut.slice(-12);
    }
    if (typeof qyFVGAt === 'function') _fvgAtOut = qyFVGAt(bars, price, 120);
    if (_fvgOut.length === 0) {
      _fvgTxt = 'FVG 无(近120日无未填缺口)';
    } else if (_fvgAtOut) {
      var _zt = { 'in': '现价在缺口内', 'below': '下方缺口支撑', 'above': '上方缺口压力' }[_fvgAtOut.zone] || '';
      _fvgTxt = 'FVG ' + _fvgOut.length + '个 · ' + _zt + ' ' + _fvgAtOut.from.toFixed(2) + '~' + _fvgAtOut.to.toFixed(2) + ' (剩 ' + (100 - Math.round(_fvgAtOut.fillPct)) + '%)';
    } else {
      _fvgTxt = 'FVG ' + _fvgOut.length + '个 · 现价不在任何缺口区间';
    }
  } catch (_eF) { _fvgOut = []; _fvgAtOut = null; _fvgTxt = 'FVG 异常'; }

  return {
    struct: Math.round(struct*100)/100, stop: stop, stopDist: Math.round(stopDist*100)/100,
    stopPct: Math.round(stopPct*10000)/100,
    /* [FIX-STOP-GATE-10] 超限标记与说明, 上级/展示层据此拦截新开仓 */
    maxStopPct: MAX_STOP_PCT*100,
    stopOver10: stopOver10,
    stopNote: stopOver10 ? ("止损距离 " + (stopPct*100).toFixed(2) + "% 超 10% 上限" + (stopLocked?"（锁定值，须重设或放弃该笔）":"，淘汰")) : "",
    tps: tps, tpSrc: tpSrc, tpBase: Math.round(base*100)/100,
    buys: buys, sizes: sizes, total: Math.round(total*100)/100,
    /* [QY-SCORE-OUT] 评分链路对外输出 */
    buysSrc: _buysSrc,
    buyScores: _buyRerank.map(function(x){ return { key: Math.round(x.key*100)/100, score: Math.round(x.score*100)/100, kinds: x.kinds }; }),
    tpScore1: _tpScore1, tpScore1Sc: (_tpScore1Sc!==null?Math.round(_tpScore1Sc*100)/100:null),
    tpScore2: _tpScore2, tpScore2Sc: (_tpScore2Sc!==null?Math.round(_tpScore2Sc*100)/100:null),
    tpSrcScore: _tpSrcSc, tpCap: Math.round(_tpCap*100)/100,
    /* [STOP-SCORE-OUT] 止损位评分导出 */
    stopScore: (_stopSc? _stopSc.score : null),
    stopScoreTag: (_stopSc? _stopSc.tag : ""),
    stopScoreSrc: (_stopSc? _stopSc.src : ""),
    stopScoreKinds: (_stopSc? _stopSc.kinds : []),
    /* [QFACTOR-V2-OUT] 新因子评分导出 */
    stopQ: _stopQ, tpQ: _tpQ,
    scoreLadder: _lad.map(function(x){ return { key: Math.round(x.key*100)/100, score: Math.round(x.score*100)/100, kinds: x.kinds }; }),
    riskAmt: Math.round(riskAmt), riskPct: riskPct, ATR14: Math.round(A*1000)/1000,
    low20: Math.round(low20*100)/100, high60: Math.round(high60*100)/100,
    low60: Math.round((function(){ var lo = 0; for (var _i=0;_i<w60.length;_i++){ var _l=Number(w60[_i]&&w60[_i].l); if(_l>0&&(lo<=0||_l<lo)) lo=_l; } return lo>0?lo:low20; })()*100)/100,
    assetPartial: assetPartial, stopLocked: stopLocked, lockedStop: stopLocked ? stop : null,
    /* [FVG-BIND] FVG 缺口随计划一并输出: 决策行/页面直接读, 不再各处重复计算 */
    fvg: _fvgOut, fvgAt: _fvgAtOut, fvgText: _fvgTxt,
    /* [L3-BIND] 订单流随计划输出, 口径与 [FIX-L2-PASS] 一致: 只透传, 不否决任何档位。
       数据来源: 调用方先 await qyFlowFetch() 再经 planSpec.flow 传入。
       qyPlanV05 是同步纯函数, 不能在内部 await; 未传 flow 时 l3 为 null → 显示「L3 未判」, 绝不猜真假。 */
    l3: _l3Out, l3Tag: _l3Out ? _l3Out.tag : 'L3 未判', l3Detail: _l3Out && _l3Out.detail ? _l3Out.detail : '',
    l3Text: (function(){ try { return (typeof qyFlowText === 'function') ? qyFlowText(_l3Out) : 'L3 未判'; } catch(_e){ return 'L3 未判'; } })(),
    l3Lvl: _l3Out ? _l3Out.lvl : null
  };
}
/* ===== [V05-REPLACE] 新增块结束 ===== */

/* [COST-TP] 成本止盈: 独立于压力止盈(qyPlanV05.tps), 以持仓成本为基准 */
/* 口径: tpCost = max(保本位 + 0.5*ATR, 成本 * (1 + 最小收益率)) */
/* 硬校验: 低于保本位的数不叫止盈; 成本<=0 或无股数直接返回 0 */
function qyCostTp(cost, shares, atr14, px){
  var _c = (typeof cost === "number" && isFinite(cost)) ? cost : 0;
  var _s = (typeof shares === "number" && isFinite(shares)) ? shares : 0;
  if (_c <= 0) return { tp: 0, be: 0, base: "", pct: 0 };
  if (_s <= 0) return { tp: 0, be: 0, base: "", pct: 0 };
  var _amt = _c * _s;
  var _buyFee = Math.max(_amt * 0.00025, 5);
  var _sellFee = Math.max(_amt * 0.00025, 5) + _amt * 0.001;
  var be = (_amt + _buyFee + _sellFee) / _s;
  var A = (typeof atr14 === "number" && isFinite(atr14) && atr14 > 0) ? atr14 : (_c * 0.02);
  /* 目标收益率 6%: 覆盖一次正常 A 股波段的最小可接受收益 */
  var COST_TP_PCT = 0.06;
  var byBe = be + A * 0.5;
  var byCost = _c * (1 + COST_TP_PCT);
  var tp = Math.max(byBe, byCost);
  tp = Math.round(tp * 1000) / 1000;
  var base = (byBe >= byCost) ? "保本+0.5ATR" : "成本+6%";
  var pct = (be > 0) ? (tp - be) / be * 100 : 0;
  return { tp: tp, be: Math.round(be * 1000) / 1000, base: base, pct: Math.round(pct * 100) / 100 };
}
/* [FIX-TPPLAN] 分批止盈 + 移动止盈. 输入: 成本/股数/ATR/现价/最高价/结构止损.
   输出 t1 t2 t3 (分批目标) 与 trail (移动止盈线). 只做计算, 不改任何持仓文件. */
function qyTpPlan(cost, shares, atr14, price, highPx, structStop){
  var _c = (typeof cost === "number" && isFinite(cost)) ? cost : 0;
  var _s = (typeof shares === "number" && isFinite(shares)) ? shares : 0;
  var _px = (typeof price === "number" && isFinite(price)) ? price : 0;
  var _hi = (typeof highPx === "number" && isFinite(highPx) && highPx > 0) ? highPx : _px;
  var _ss = (typeof structStop === "number" && isFinite(structStop)) ? structStop : 0;
  var out = { t1:0, t2:0, t3:0, trail:0, trailPct:0, stage:"", tip:"" };
  if (_c <= 0 || _s <= 0) return out;
  var A = (typeof atr14 === "number" && isFinite(atr14) && atr14 > 0) ? atr14 : (_c * 0.02);
  var _tp0 = qyCostTp(_c, _s, atr14, _px);
  var _be = _tp0.be > 0 ? _tp0.be : _c;
  var t1 = _tp0.tp > 0 ? _tp0.tp : Math.round(_c * 1.06 * 1000) / 1000;
  /* 第二档: 第一档 + 1.5ATR, 且至少 成本+10% */
  var t2 = Math.max(t1 + A * 1.5, _c * 1.10);
  /* 第三档: 第二档 + 2ATR, 且至少 成本+16%. 这是本轮清仓线 */
  var t3 = Math.max(t2 + A * 2.0, _c * 1.16);
  out.t1 = Math.round(t1 * 1000) / 1000;
  out.t2 = Math.round(t2 * 1000) / 1000;
  out.t3 = Math.round(t3 * 1000) / 1000;
  /* 移动止盈: 只有涨过第一档之后才启用, 否则会用一条低于成本的线把仓位提前止掉 */
  if (_hi >= out.t1) {
    var _lock = _hi - A * 1.2;
    /* 移动线不得低于保本, 也不得低于原结构止损 */
    _lock = Math.max(_lock, _be, _ss);
    out.trail = Math.round(_lock * 1000) / 1000;
    out.trailPct = Math.round((_lock - _c) / _c * 10000) / 100;
    if (_hi >= out.t3) { out.stage = "已到清仓线"; out.tip = "触及第三档, 按计划清仓"; }
    else if (_hi >= out.t2) { out.stage = "已过第二档"; out.tip = "再卖一档, 余下交给移动止盈"; }
    else { out.stage = "已过第一档"; out.tip = "卖第一档, 止损上移到移动线"; }
  } else {
    out.stage = "未到第一档";
    out.trail = _be;
    out.trailPct = Math.round((_be - _c) / _c * 10000) / 100;
    out.tip = "未到第一档, 只守保本";
  }
  return out;
}
function round(x, d) {
  const p = Math.pow(10, d);
  const r = Math.round(x * p) / p;
  return r;
}

// 缠论日线底分型: 返回 {low, high, confirm, confirmed, idx} 或 null
function scan_buys(bars, bi, zs, gap, st, pb, price, cash, total, riskAmt, holdShares, planSpec) { /* [V05-REPLACE] 买点体系整体换成 qiyun_v05.js 原文三档 */
  const res = [];
  if (!(price > 0) || !bars || bars.length < 20) return res;
  /* V05 原文: 止损 = min(low20,low60)*0.98; 买点 = [今日最低-0.5*ATR, min(low20,low60), 现价];
     股数 = floor(总资产*2%/(买价-止损)/100)*100。全部由 qyPlanV05 一次算出, 本函数只负责映射成买点记录。 */
  let plan = null;
  try { plan = qyPlanV05(bars, price, cash, holdShares || 0, planSpec); } catch (_e) { plan = null; }
  if (!plan) return res;
  /* [FIX-L2-PASS] 方案丙: 把 L2 等级透传给买点记录, 但【不否决】任何档位。
     口径: 只下发 l2Grade(原值) 与 l2Hint(给人看的提示语), enabled 完全不动 ——
     是否因 L2 回避而停手, 由决策层/展示层自行决定, 本函数保持纯结构计算。
     与 5146 [FIX-CONTRA] 的区别: 那里是地图不画线(硬否决), 这里只是附带说明。 */
  const _l2g = (planSpec && planSpec.l2Grade) ? String(planSpec.l2Grade) : "";
  const _l2Blocked = (_l2g === "回避" || _l2g === "不做");
  const _l2Hint = !_l2g ? "" : (_l2Blocked
      ? ("L2 判「" + _l2g + "」: 结构买点仍成立, 但形态层面不建议动手")
      : (_l2g === "数据不足" ? "L2 数据不足, 形态未归类, 仅结构可用" : ""));
  const A = plan.ATR14 > 0 ? plan.ATR14 : price * 0.02;
  const _planStop = plan.stop;   /* [TIER-OWN-STOP] 保留仅供兜底: 下面每档用自身买价重算 */
  const tps = plan.tps || [];
  /* [VOL-RANGE v2 止损联动] 用户决策③: 区间半宽参与管止损, 半宽 > 10% 直接淘汰该股。
     半宽来源: qyVolRange 的 halfMax = max(分位非对称上/下沿, EWMA半宽), 即两条口径取更保守者。
     为什么放循环外: 半宽只跟 bars 有关, 与档位无关, 三档共用一份, 避免重复计算 250 日分位。
     为什么用 halfMax 而不是 qHalf: 两条口径都要过 10% 关, 任一超限即淘汰, 与「不平均」原则一致。 */
  let _vr = null;
  try { _vr = (typeof qyVolRange === "function") ? qyVolRange(bars, 250) : null; } catch (_ev) { _vr = null; }
  const _vrOver = !!(_vr && _vr.ok && _vr.over10);
  const _vrHalf = (_vr && _vr.ok && typeof _vr.halfMax === "number") ? _vr.halfMax : null;
  const _vrWhy = _vrOver ? ("区间半宽 " + _vrHalf + "% 超过 10% 上限, 该股淘汰") : "";
  const names = ["档1 今低-0.5ATR", "档2 结构位", "档3 现价"];   /* [V05-REPLACE] v05 无买点编号体系, 按价位三档表述 */
  const notes = ["今日最低再下 0.5×ATR, 挂单等跌到", "20/60 日最低(结构位), 到位才买", "现价成交, 不挂单"];
  for (let i = 0; i < plan.sizes.length; i++) {
    const sz = plan.sizes[i] || {};
    const buy = sz.buy;
    if (!(buy > 0)) continue;
    /* [TIER-OWN-STOP] 每档止损按「本档买价 - 1xATR」算, 下限不低于 plan.struct。
       旧版三档共用 plan.stop(持仓被 lockedStop 锁死为 4.44), 导致档位止损与结构止损同价,
       地图上两条线重影、_isTierMain 恒真只出一条。这里让每档带自己的止损, 语义才对:
       买在更低的价位, 止损就贴在那一档的下方, 而不是持仓里那个已经锁定的数。 */
    const _stopBuf = (A > 0 ? A : price * 0.02);
    const _ownStop = round(buy - _stopBuf, 2);
    const _floorStop = (plan.struct > 0 && plan.struct < buy) ? plan.struct : 0;
    let stop = _ownStop;
    if (_floorStop > 0 && stop < _floorStop) stop = _floorStop;
    if (!(stop > 0) || !(stop < buy)) stop = (_floorStop > 0 ? _floorStop : _planStop);
    /* [FIX-DIST-A] 本档风险距离的计算基准: 现价单用现价, 挂单档用买价。 */
    const _isImm = (round(buy, 2) === round(price, 2));
    const _riskFrom = _isImm ? price : buy;
    const tp = tps.length ? tps[Math.min(i, tps.length - 1)] : null;
    let rr = 0.0;
    if (tp && buy > stop) rr = (tp - buy) / (buy - stop);
    res.push({
      no: String(i + 1),
      name: names[i] || ("档" + (i + 1)),
      trig: round(buy, 2),
      entry: round(buy, 2),
      stop: round(stop, 2),
      target: tp ? round(tp, 2) : null,
      rr: round(rr, 2),
      cap: 1.0,
      shares: sz.shares || 0,
      note: notes[i] || "",
      /* [FIX-ENABLED] 不再恒真: 股数>0 且 买价>止损 且 止损距离<=10% 才算可用。
         [MAX_STOP-10PCT] 10% 上限现在真正生效: 旧版只有注释没有判定, 601366 止损距离 15.15% 仍被判可做。
         [FIX-DIST-A] 距离口径改为「按各档自己的成交价」: 挂单档(limit)用买价 buy, 现价档(immediate)用现价 price。
           旧口径用 (price-stop)/price 一刀切三档, 导致股价涨上去时, 两个还在下面等跌的结构买点被现价的风险距离连坐淘汰。
           例 601212 stop=4.44: 现价 4.96 时旧口径 10.48% 三档全灭(界面临界在 4.93/4.94 之间);
           新口径档1=1.11% 档2=2.20% 保留, 档3=10.48% 仍淘汰(追高本就不该做)。
         风险语义不变: 分母仍是「这一档真正的入场价」, 只是不再拿现价代表挂单档的入场价。 */
      /* [FIX-AFFORD] 现金不够买的档不应标可做。旧版 affordable=false 仍然 enabled=true,
         601212 档1 要 71840 元而现金只有 34820, 靠下游 _firstOK 碰巧跳过, 属于侥幸。 */
      /* [FIX-STOP-GATE-10B] 总闸: plan.stopPct 超 10% 时, 该股所有档位一律不可做。
         与档级判定并用而非替代 —— 档级(_riskFrom)管「本档入场风险」, 总闸(plan.stopPct)管「这笔持仓的安全垫」。
         旧版只有档级, 于是 lockedStop=4.44 使 plan 层 10.66% 的危险被 4.93 档的 4.66% 掩盖: 单看档位像能做,
         实际一建仓止损就在 -10.66% 之外, 2% 风险预算自上而下就崩了。
         plan 未传 stopOver10 时(外部调用方/旧快照) 按 false 处理, 保持向后兼容。 */
      stopGateOver: !!(plan && plan.stopOver10),
      enabled: ((sz.shares||0) > 0 && (buy - stop) > 0 && ((_riskFrom > 0 ? (_riskFrom - stop) / _riskFrom : 1) <= 0.10) && (sz.affordable !== false) && !_vrOver && !(plan && plan.stopOver10)),
      enReason: (_vrOver ? _vrWhy : ((plan && plan.stopOver10) ? ((plan.stopNote||'止损距离超 10%') + '（总闸，本股全部档位停做）') : ((sz.shares||0) <= 0 ? '止损距离过大,不足1手' : ((buy - stop) <= 0 ? '买价低于止损' : (((_riskFrom > 0 ? (_riskFrom - stop) / _riskFrom : 1) > 0.10) ? ('止损距离 ' + ((_riskFrom - stop) / _riskFrom * 100).toFixed(1) + '% 超过 10% 上限, 淘汰') : ((sz.affordable === false) ? ('所需资金 ' + (sz.cost||0) + ' 元超过可用现金 ' + Math.round(cash) + ' 元') : '')))))),
      dir: (buy <= price) ? 0 : 1,   /* 买价低于现价=向下等跌到; 高于现价=向上等突破 */
      sizeNote: sz.note || "",
      cost: sz.cost || 0,
      affordable: (sz.affordable === undefined) ? null : sz.affordable,
      /* [FIX-KIND-IMMEDIATE] 落实 571 行承诺: 档3 是市价单(kind=immediate)而非挂单价。
         旧版只在注释里说「由 scan_buys 下发剔除」，实际从未下发，下游一直把现价单当普通买点展示。
         不用 i===2 判定 —— plan.sizes 来自 buys.filter(x=>x>0)，若某档被过滤掉索引会左移，
         改用与 names 同源的档3 判定: 买价四舍五入到分后等于现价即为现价单。 */
      kindImmediate: (round(buy, 2) === round(price, 2)),
      kind: (round(buy, 2) === round(price, 2)) ? "immediate" : "limit",
      /* [FIX-L2-PASS] L2 等级随单下发(方案丙: 仅提示不否决)。 */
      l2Grade: _l2g,
      l2Hint: _l2Hint,
      l2Blocked: _l2Blocked,
      /* [VOL-RANGE v2] 半宽随单下发, 供决策层/地图展示 */
      volHalf: _vrHalf,
      volOver: _vrOver,
      /* [L3-BIND] 订单流也随单下发, 同 [FIX-L2-PASS] 口径: 只提示、不否决 enabled。
         l3 为 null 时 l3Tag = 'L3 未判', 不代表「假」。判真假的权限只在 qyFlowL3 一处。 */
      l3: plan.l3 || null,
      l3Tag: plan.l3Tag || 'L3 未判',
      l3Detail: plan.l3Detail || '',
      l3Text: plan.l3Text || 'L3 未判',
      l3Lvl: (plan.l3Lvl === undefined ? null : plan.l3Lvl)
    });
  }
  return res;
}

// ---------- 优先级引擎: 按现价评分排序买卖点 (价格一变即重算) ----------
// 总分口径: 距离分 0~60 + 状态分 0~40 + 质量分 0~30
// 距离分: 现价距触发价越近越高 (<=1% 满60, <=2% 45, <=5% 24, >5% 0)
// 状态分: 可做 40 / 待到位 20 / 盈亏比不足 5 / 禁用 0
// 质量分: 盈亏比映射 0~30 (rr<2 按比例给 0~10, rr>=2 给 10~30, rr>=6 封顶 30)
// 原则: 只排序, 不代替人下单; 禁用买点恒排末位并保留禁用状态。

function _rkStep(v) {
  if (!(v > 0)) return 0;
  if (v <= 0.01) return 1.0;
  if (v <= 0.02) return 0.75;
  if (v <= 0.05) return 0.4;
  return 0.0;
}

function _rkRr(rr) {
  if (!(rr > 0)) return 0;
  var x = Math.min(rr, 6.0);
  if (x < 2.0) return Math.round(x / 2.0 * 10);
  return Math.round(10 + (x - 2.0) / 4.0 * 20);
}

// ===== 买点方向判定 v0.6 =====
// 旧代码用 var UP = { 1: 1, 6: 1 } 把编号到方向的映射写死: 1号突破/6号反转属向上型, 其余向下型.
// 问题: 买点5 有两个变体(跳空反向穿破=抄底, 向下型 / 跳空上沿回踩=追, 向上型), 单靠编号无法表达.
// 现改为 buy.dir 字段直接下发(见 scan_buys 的 add), 本函数只做读取 + 向后兼容.
var qy_UP_LEGACY = { 1: 1, 6: 1 };   // 兼容: 买点对象没有 dir 字段时回落到旧映射
function qyIsUp(b) {
  if (!b) return false;
  if (b.dir !== undefined && b.dir !== null) return !!b.dir;
  return !!qy_UP_LEGACY[b.no];
}

// ===== 买点/卖点适用性判定 (显式开关) =====
// 用户定论: 只推送现价当下适用的点, 不适用的不显示不提醒.
// 所有阈值都相对现价/个股自身参数算, 无任何硬编码价位.
var _FILTER = true;  // 关闭则全部显示 (调试用)
/* ===== 启运决策层: 止损来源 / 裸K确认 / 唯一动作排序 =====
   三层分工(不可混跑):
     信号层 scan_buys  -> 回答"有没有戏"(六个买点, 保持原样不动)
     决策层 qyPlanV05  -> 回答"做不做/做多少/止损在哪"(风险层算股数, 见下)
     账户层 ACCT.gate  -> 回答"最多允许多少"(单股<=25%, 总敞口<=50%, 不超现金)
   最终股数 = min(风险层, 账户层), 取小值是有意的, 两道独立约束。
   [P20-FIX] 原文此处写决策层 qyRankV6 与 4% 门槛(qy_size 反推股数),
     qyRankV6 与 qy_size 均已删除(见本文件 [A2] 风险额/唯一动作/持仓三块说明处), 现由 qyPlanV05 承担:
     单笔风险 = 当前总资产 x 2%(QY_RISK_PCT), 股数 = floor(riskAmt / 止损距离 / 100) * 100。
   三步不变: 结构位 -> 裸K到位确认 -> 按 2% 风险反推股数。
*/

/* qyStopOf: 取买点的结构止损.
   优先级: 买点自带 stop(scan_buys 的 add 第5参, 六个买点均有)
        -> stopByBuyNo(买点2/3/4 的 中枢下沿/60日最低/底分型低点)
        -> 无结构位返回 null. [v0.6] 买入侧不设 ATR 兜底: 没有结构就没有止损, 就不做. */
/* qyKeyLevel: 裸K关键位取法(只做验真尺, 不当止损).
   用途: 仅供 qyConfirmBuy 判「这次到位算不算真到位」; 止损/股数/门槛全走结构位.
   [GAP-FIX] 改动要点:
     1) 缺口边缘不再独占优先权, 与前期显著低点/整数关口一律进候选池打分择优;
     2) 距离窗不再硬编码 3%/10%, 改为按 ATR 自适应: 现价 +/- max(2%, 1.5*ATR%), 上下对称;
     3) 缺口先判有效(幅度>=0.5ATR 且 未回补), 有效才进池; 同分时取离现价更近的;
     4) 打分: 价位可信度(前期低点3 / 缺口2 / 整数1) + 距离贴合度(越近越高), 择优取一个, 不叠加.
   返回 { key, src, why, score, cands } 或 null */

/* qyConfirmBuy: v0.6 裸K到位确认(单根判据, 只认收盘不认盘中).
   买入侧: 触及关键位后 收盘收回关键位上方 且 下影线长度 >= 当日实体.
   只用最后一根日K, 不凑形态组合; 关键位由参数传入(结构位).
   返回 { ok, close, lower, body, note } */

/* qyKeyLevelSell: 卖出侧关键位取法(与买入侧同一套打分, 方向取反).
   为什么要单开一个: 买入侧取的是「下方支撑(低点/向下缺口下沿/下方整数)」,
   卖出侧要的是「上方压力(高点/向上缺口上沿/上方整数)」, 两者键位源不同, 不能互相用.
   优先序打分同 qyKeyLevel: 前期显著高点3 / 缺口边缘2 / 整数关口1 + 距离贴合.
   返回 { key, src, why, score, cands } 或 null */

/* qyConfirmSell: 卖出侧裸K验真(与买入侧镜像, 只读单根, 只认收盘).
   用户定调: 触及关键位后 收盘跌回关键位下方, 且 上影线 >= 当日实体.
   注: 卖出侧不强加锤子线门槛(QY_PINBAR_ON 只管买入侧).
   返回 { ok, close, upper, body, key, note } */

/* ===== [FILL-P5] 买入/卖出侧关键位与验真, 五个函数真实实现 =====
   写入原则: 纯函数、零网络、只吃 bars/zs/price/plan, 回测与页面侧同一份代码. */

/* 均量: 最近 n 根(不含当日)成交量均值 */
function qyVAvg(bars, n, skipLast) {
  try {
    var end = bars.length - (skipLast ? 1 : 0);
    var st = Math.max(0, end - n);
    var sum = 0, cnt = 0;
    for (var i = st; i < end; i++) { var v = Number(bars[i] && bars[i].v); if (isFinite(v) && v > 0) { sum += v; cnt++; } }
    return cnt > 0 ? sum / cnt : 0;
  } catch (e) { return 0; }
}

/* 整数关口步长: 按价格量级自适应 */
function qyRoundStep(px) {
  if (!(px > 0)) return 0.1;
  if (px < 5) return 0.1;
  if (px < 20) return 0.5;
  if (px < 100) return 1;
  if (px < 500) return 5;
  return 10;
}

/* ===== [MISS-MEDIAN] 历史失守幅度(方案2, 中位数) =====
   目的: 取代【1.5xATR% 窗口】这个凭直觉拍的系数。
   做法: 区间半宽 = ATR%(14) 半宽; 逐日检验「前一日区间」是否被「次日实际高低点」突破;
         统计突破幅度的【中位数】(不是均值: 均值会被一次 8% 跳空拉高, 跳空另走跳空规则)。
   输出: { ok, n, missRate, medMiss, meanMiss, halfPct, winPct, note }
   阈值: winPct = halfPct + medMiss  (随股不同, 自动变化)
   注意: 失守率系同一段数据自测, 属探索性, 非样本外验证。 */
function qyMissStat(bars, lookback) {
  try {
    var lb = (lookback > 0) ? lookback : 250;
    if (!bars || bars.length < lb + 1) {
      return { ok: false, reason: 'data', n: bars ? bars.length : 0, need: lb + 1
               , note: 'K线' + (bars ? bars.length : 0) + '根, 不足' + (lb + 1) + '根, 数据不足' };
    }
    var n = bars.length;
    var st = n - lb;
    var trs = [];
    for (var i = 1; i < n; i++) {
      var h = Number(bars[i].h), l = Number(bars[i].l), pc = Number(bars[i - 1].c);
      trs.push(Math.max(h - l, Math.abs(h - pc), Math.abs(l - pc)));
    }
    var K = 14;
    var atrPrev = null;
    var halfs = [], ups = [], dns = [];
    for (var d = st; d < n; d++) {
      /* atrPrev = 截至 d-1(含) 的 ATR(K), 即「只用前一天及以前」的信息 */
      if (d - 1 >= K) {
        var seg = trs.slice(d - K, d);
        var sum = 0;
        for (var q = 0; q < seg.length; q++) sum += seg[q];
        atrPrev = sum / K;
      }
      if (!(atrPrev > 0)) continue;
      var prevC = Number(bars[d - 1].c);
      if (!(prevC > 0)) continue;
      var halfPct = atrPrev / prevC * 100;      /* 区间半宽, 单位 % */
      var upEdge = prevC + atrPrev;
      var dnEdge = prevC - atrPrev;
      var curH = Number(bars[d].h), curL = Number(bars[d].l);
      halfs.push(halfPct);
      if (curH > upEdge) ups.push((curH - upEdge) / prevC * 100);
      if (curL < dnEdge) dns.push((dnEdge - curL) / prevC * 100);
    }
    if (!halfs.length) {
      return { ok: false, reason: 'data', n: n, need: lb + 1, note: '有效样本为 0' };
    }
    var allMiss = ups.concat(dns);
    function median(a) {
      if (!a.length) return null;
      var b = a.slice().sort(function (x, y) { return x - y; });
      var m = b.length >> 1;
      return (b.length % 2) ? b[m] : (b[m - 1] + b[m]) / 2;
    }
    function mean(a) {
      if (!a.length) return null;
      var t = 0; for (var z = 0; z < a.length; z++) t += a[z];
      return t / a.length;
    }
    var medMiss = median(allMiss);
    var meanMiss = mean(allMiss);
    var medHalf = median(halfs);
    var missDays = ups.length + dns.length;
    var missRate = halfs.length ? (missDays / halfs.length * 100) : null;
    if (medMiss == null) medMiss = 0;
    var winPct = medHalf + medMiss;
    return {
      ok: true,
      n: halfs.length,
      missUp: ups.length,
      missDn: dns.length,
      missRate: Math.round(missRate * 10) / 10,
      medMiss: Math.round(medMiss * 1000) / 1000,
      meanMiss: meanMiss == null ? null : Math.round(meanMiss * 1000) / 1000,
      halfPct: Math.round(medHalf * 1000) / 1000,
      winPct: Math.round(winPct * 1000) / 1000,
      note: '区间半宽' + (Math.round(medHalf * 100) / 100) + '% + 中位失守' + (Math.round(medMiss * 100) / 100) + '% = ' + (Math.round(winPct * 100) / 100) + '%; 失守率' + (Math.round(missRate * 10) / 10) + '%(' + missDays + '/' + halfs.length + '), 属探索性自测'
    };
  } catch (e) {
    return { ok: false, reason: 'exception', note: '计算异常: ' + (e && e.message) };
  }
}

/* ===== [VOL-RANGE v2] 波动区间: 两条口径各自独立算一份, 并排输出, 不合成、不平均 =====
   [用户拍板 v2 三条]
   ① 分位数口径固定 250 日, 不滚动 (滚动20根实测失守49.4%已证否)
   ② 保留非对称: 上沿用向上偏离 U 的分位, 下沿用向下偏离 D 的分位, 各算各的
   ③ 区间半宽参与管止损: 半宽 > 10% 直接淘汰该股 (接入 scan_buys enabled 判定)
   [口径①修正理由] 旧版用「收盘对收盘涨跌幅」的 p10/p90 当区间半宽, 覆盖不到日内极值,
   实测失守 31.2% 与 EWMA 42% 差太多。区间是预测明日【高低点】, 必须用「前收 -> 当根高/低」
   的偏离序列, 才能反映日内真实越界幅度。
   口径② EWMA: lambda=0.94 指数加权方差 -> 日σ% -> x1.2816 (正态80%双侧) -> 对称半宽
   [1.2816] 数学常数(标准正态 90% 分位), 有唯一值, 不是可调系数
   失守率: 用【固定参数】(前250日算出) 去预测其后每一根, 看高低点是否越界。
   注意: 仍属同一段数据自测, 属探索性, 非样本外验证。 */
function qyVolRange(bars, lookback) {
  try {
    var lb = (lookback > 0) ? lookback : 250;
    if (!bars || bars.length < 30) {
      return { ok: false, reason: 'data', n: bars ? bars.length : 0, note: 'K线' + (bars ? bars.length : 0) + '根, 数据不足' };
    }
    var n = bars.length;
    var st = Math.max(1, n - lb);

    function pctl2(arr, q) {
      if (!arr || !arr.length) return null;
      var a = arr.slice().sort(function (x, y) { return x - y; });
      if (a.length === 1) return a[0];
      var pos = (a.length - 1) * q;
      var lo = Math.floor(pos), hi = Math.ceil(pos);
      if (lo === hi) return a[lo];
      return a[lo] + (a[hi] - a[lo]) * (pos - lo);
    }

    var rets = [], ups = [], dns = [];
    for (var i = st; i < n; i++) {
      var pc0 = Number(bars[i - 1].c);
      var cc = Number(bars[i].c), hh = Number(bars[i].h), ll = Number(bars[i].l);
      if (!(pc0 > 0)) continue;
      if (cc > 0) rets.push((cc - pc0) / pc0 * 100);
      if (hh > 0) { var u = (hh - pc0) / pc0 * 100; if (u > 0) ups.push(u); }
      if (ll > 0) { var dv = (pc0 - ll) / pc0 * 100; if (dv > 0) dns.push(dv); }
    }
    if (rets.length < 20) {
      return { ok: false, reason: 'data', n: rets.length, note: '有效收益率样本' + rets.length + '个, 不足20个' };
    }

    /* 口径① 非对称分位: 上沿取 ups.p80(默认), 下沿取 dns.p80; 同时保留 p50/p90 供展示 */
    var u50 = pctl2(ups, 0.50), u80 = pctl2(ups, 0.80), u90 = pctl2(ups, 0.90);
    var d50 = pctl2(dns, 0.50), d80 = pctl2(dns, 0.80), d90 = pctl2(dns, 0.90);
    var qUp = (u80 !== null) ? u80 : (u90 !== null ? u90 : 0);
    var qDn = (d80 !== null) ? d80 : (d90 !== null ? d90 : 0);
    var qHalf = Math.max(qUp, qDn);

    /* 口径② EWMA */
    var lam = 0.94;
    var mu = 0, wSum0 = 0, w0 = 1;
    for (var a2 = rets.length - 1; a2 >= 0; a2--) { mu += rets[a2] * w0; wSum0 += w0; w0 *= lam; }
    mu = mu / wSum0;
    var varSum = 0, wSum = 0, w = 1;
    for (var b2 = rets.length - 1; b2 >= 0; b2--) {
      var dv2 = rets[b2] - mu;
      varSum += dv2 * dv2 * w; wSum += w; w *= lam;
    }
    var ewVar = varSum / wSum;
    var ewSd = Math.sqrt(ewVar);
    var ewHalf = ewSd * 1.2816;

    var r2 = function (x) { return Math.round(x * 100) / 100; };
    var r3 = function (x) { return Math.round(x * 1000) / 1000; };
    return {
      ok: true,
      n: rets.length,
      lookback: lb,
      /* 口径① 非对称 */
      up50: r3(u50), up80: r3(u80), up90: r3(u90),
      dn50: r3(d50), dn80: r3(d80), dn90: r3(d90),
      qUp: r3(qUp), qDn: r3(qDn), qHalf: r3(qHalf),
      /* [v2.1 精度] 全精度值: 供 qyVolMiss 判定越界用。取整会改变临界样本归属(实测 6.226 vs 6.2262 差1根) */
      qUpRaw: qUp, qDnRaw: qDn, ewHalfRaw: ewHalf,
      /* 口径① 旧字段兼容(部分下游/回测可能读 p10/p90) */
      p10: r3(qDn ? -qDn : null), p90: r3(qUp),
      /* 口径② */
      mean: r3(mu), sd: r3(ewSd), ewHalf: r3(ewHalf),
      /* 差异 */
      diff: r3(ewHalf - qHalf),
      ratio: qHalf > 0 ? Math.round(ewHalf / qHalf * 100) / 100 : null,
      /* [v2] 止损联动用: 半宽超 10% 淘汰 */
      halfMax: r3(Math.max(qHalf, ewHalf)),
      over10: (Math.max(qHalf, ewHalf) > 10),
      note: '分位上沿' + r2(qUp) + '% / 下沿' + r2(qDn) + '% (p80; U p50 ' + r2(u50) + '/p90 ' + r2(u90) + ', D p50 ' + r2(d50) + '/p90 ' + r2(d90) + ') | EWMA半宽' + r2(ewHalf) + '% (σ ' + r2(ewSd) + '%), 固定' + lb + '日, 探索性自测'
    };
  } catch (e) {
    return { ok: false, reason: 'exception', note: '计算异常: ' + (e && e.message) };
  }
}

/* ===== [VOL-MISS v2] 给定半宽, 回测该半宽的失守率 =====
   [v2 改动] 旧版逐日滚动 20 根现算半宽, 实测失守 49.4%, 已证否(样本太短, 半宽天天变, 等于自适应追价)。
   新版: 用【固定参数】—— 先用前 lb 根算出一组半宽, 再拿这组死参数去预测其后每一根。
   这才是「一个参数到底行不行」的检验, 也是用户拍板「固定 250 日不滚动」的直接落地。
   mode: 'pctl' 用分位上沿/下沿(非对称), 'ewma' 用 EWMA 对称半宽
   判越界: 向上用 prevC*(1+qUp/100), 向下用 prevC*(1-qDn/100), 各自独立计一次越界。
   rate      = 任一方向越界的样本占比
   rateUp/Dn = 分方向越界占比 */
function qyVolMiss(bars, lookback, mode) {
  try {
    var lb = (lookback > 0) ? lookback : 250;
    if (!bars || bars.length < 60) return { ok: false, reason: 'data', note: '数据不足(需>=60)=' + (bars?bars.length:0) };
    var vr = qyVolRange(bars, lb);
    if (!vr || !vr.ok) return { ok: false, reason: 'range', note: '半宽计算失败: ' + ((vr && vr.note) || '') };
    var n = bars.length;
    var start = Math.max(1, n - lb);
    var up = (mode === 'ewma') ? (vr.ewHalfRaw || vr.ewHalf) : (vr.qUpRaw || vr.qUp);
    var dn = (mode === 'ewma') ? (vr.ewHalfRaw || vr.ewHalf) : (vr.qDnRaw || vr.qDn);
    if (!(up > 0) || !(dn > 0)) return { ok: false, reason: 'range', note: '半宽非正' };
    var hit = 0, tot = 0, hu = 0, hd = 0;
    for (var d = start; d < n; d++) {
      var pc = Number(bars[d - 1].c);
      var bh = Number(bars[d].h), bl = Number(bars[d].l);
      if (!(pc > 0) || !(bh > 0) || !(bl > 0)) continue;
      tot++;
      var eu = pc * (1 + up / 100), ed = pc * (1 - dn / 100);
      var uu = (bh > eu), dd = (bl < ed);
      if (uu) hu++;
      if (dd) hd++;
      if (uu || dd) hit++;
    }
    if (!tot) return { ok: false, reason: 'data', note: '有效样本为0' };
    return {
      ok: true, mode: mode || 'pctl', n: tot, hit: hit,
      rate: Math.round(hit / tot * 1000) / 10,
      hitUp: hu, hitDn: hd,
      rateUp: Math.round(hu / tot * 1000) / 10,
      rateDn: Math.round(hd / tot * 1000) / 10,
      up: Math.round(up * 100) / 100, dn: Math.round(dn * 100) / 100,
      note: (mode === 'ewma' ? 'EWMA对称半宽±' : '分位非对称 +') + (Math.round(up * 100) / 100) + '% / -' + (Math.round(dn * 100) / 100) + '%, 固定参数预测' + tot + '根, 越界' + hit + '(上' + hu + '/下' + hd + '), 属探索性自测'
    };
  } catch (e) { return { ok: false, reason: 'exception', note: '异常: ' + (e && e.message) }; }
}

/* 打分: 距离窗 = max(2%, winPct), 窗外淘汰; 窗内越近越高
   [MISS-MEDIAN] winPct 为第五参(可选): 由 qyMissStat 的历史失守幅度反推得出,
   即 winPct = ATR%半宽中位数 + 失守幅度中位数。随股不同, 不是固定系数。
   不传 winPct 时(旧调用/回测旧路径) 回落到 1.5*ATR% 的历史口径, 保证不崩不改变旧行为。 */
function qyKeyScore(key, px, atrPct, dirDown, winPct) {
  var gap = Math.abs(key - px) / px * 100;
  var win = (winPct > 0) ? winPct : Math.max(2, atrPct * 1.5);
  if (win < 2) win = 2;
  if (gap > win) return null;
  if (dirDown && !(key < px)) return null;
  if (!dirDown && !(key > px)) return null;
  return { gapPct: Math.round(gap * 100) / 100, near: 1 - gap / win };
}

/* ================= 关键位质量因子 [QFACTOR] ================= */
/* 五类候选源 (A-E) 只回答「这个价位像不像一个结构」,
   不回答「这个结构守不守得住」。以下五因子补齐质量维度。
   口径: 全部等权, 每个因子输出 0~1 的修正值, 由 qyQuality 汇总。
   重要边界: 因子提高区分度, 不提高预测力; 分数≠概率。 */

/* [Q1] touchN + holdRate: 触碰次数与守住率
   touchN  = 近 look 根内, 价格进入 key±tol 的次数(按容忍带聚类, 连续算一次)
   holdRate= 这些触碰中, 收盘收在 key 正确一侧的比例
   sideDown=true 买侧(支撑, 收在 key 上方=守住); false 卖侧(压力, 收在 key 下方=守住) */
function qyTouchStat(bars, key, tol, sideDown, look) {
  try {
    if (!bars || !bars.length || !(key > 0)) return { touchN: 0, holdRate: 0, ok: false };
    var n = bars.length;
    var lb = (look > 0 ? look : 60);
    var st = Math.max(1, n - lb);
    var tt = (tol > 0 ? tol : key * 0.01);
    var lo = key - tt, hi = key + tt;
    var touchN = 0, holdN = 0, inTouch = false;
    for (var i = st; i < n; i++) {
      var b = bars[i]; if (!b) continue;
      var bh = Number(b.h), bl = Number(b.l), bc = Number(b.c);
      if (!(bh > 0) || !(bl > 0) || !(bc > 0)) continue;
      /* 该根是否进入容忍带 */
      var hit = (bl <= hi && bh >= lo);
      if (hit) {
        if (!inTouch) { touchN++; inTouch = true; }
        /* 收盘是否守住 */
        var held = sideDown ? (bc >= key) : (bc <= key);
        if (held) holdN++;
      } else {
        inTouch = false;
      }
    }
    var hr = (touchN > 0) ? (holdN / touchN) : 0;
    return { touchN: touchN, holdN: holdN, holdRate: Math.round(hr * 100) / 100, ok: touchN > 0 };
  } catch (e) { return { touchN: 0, holdRate: 0, ok: false }; }
}

/* [Q2] ageDecay: 时间衰减. 越近的结构越有效. 61 根窗口线性衰减到 0.5 */
function qyAgeDecay(bars, idx, look) {
  try {
    if (!bars || !bars.length) return 1;
    var n = bars.length;
    var lb = (look > 0 ? look : 61);
    var age = (n - 1) - idx;
    if (!(age >= 0)) return 1;
    var d = 1 - Math.min(age / lb, 1) * 0.5;
    return Math.max(0.5, Math.min(1, d));
  } catch (e) { return 1; }
}

/* [Q3] volAtKey: 该位成交量 / 近 20 日均量. >1.5 有承接, <0.6 不认位 */
function qyVolAtKey(bars, idx) {
  try {
    if (!bars || !bars.length || !(idx >= 0) || idx >= bars.length) return 1;
    var b = bars[idx]; if (!b) return 1;
    var v = Number(b.v); if (!(v > 0)) return 1;
    var st = Math.max(0, idx - 20), sum = 0, cnt = 0;
    for (var i = st; i < idx; i++) {
      var bi = bars[i]; if (!bi) continue;
      var vi = Number(bi.v); if (vi > 0) { sum += vi; cnt++; }
    }
    if (!cnt) return 1;
    var avg = sum / cnt;
    if (!(avg > 0)) return 1;
    return Math.round((v / avg) * 100) / 100;
  } catch (e) { return 1; }
}

/* [Q5] belowHard: 止损下方是否还有更硬结构(0.5~1.5ATR 内)
   返回 true 表示下方有真实承接, 破位时滑点可控 */
function qyBelowHard(bars, stop, atrV, sideDown) {
  try {
    if (!bars || !bars.length || !(stop > 0) || !(atrV > 0)) return { has: false, n: 0 };
    var n = bars.length;
    var lo = sideDown ? (stop - atrV * 1.5) : stop;
    var hi = sideDown ? stop : (stop + atrV * 1.5);
    if (sideDown) { lo = stop - atrV * 1.5; hi = stop - atrV * 0.5; }
    else { lo = stop + atrV * 0.5; hi = stop + atrV * 1.5; }
    var st = Math.max(2, n - 120), cnt = 0;
    for (var i = st; i < n - 2; i++) {
      var b = bars[i]; if (!b) continue;
      var bh = Number(b.h), bl = Number(b.l);
      if (!(bh > 0) || !(bl > 0)) continue;
      /* 局部极值 */
      var okL = true, okH = true;
      for (var k = i - 2; k <= i + 2; k++) {
        if (k < st || k >= n - 1 || k === i) continue;
        var bk = bars[k]; if (!bk) continue;
        if (Number(bk.l) > 0 && Number(bk.l) < bl) okL = false;
        if (Number(bk.h) > 0 && Number(bk.h) > bh) okH = false;
      }
      var px = sideDown ? bl : bh;
      var isExt = sideDown ? okL : okH;
      if (isExt && px >= lo && px <= hi) cnt++;
    }
    return { has: cnt > 0, n: cnt };
  } catch (e) { return { has: false, n: 0 }; }
}

/* ================= [QFACTOR-V2] 新增六因子 =================
   设计原则同前: 全部由 K 线硬证据构成, 不预测、不猜, 没有一个因子依赖未来数据。
   每个因子输出 0~1, 越多证据越高分; 数据不足一律返回中性 0.4, 不倒扣。
   函数命名以 qx 开头, 不与既有 qy 冲突。
================================================================ */

/* Q6 关键位密集度: 附近 1.5ATR 内还有几个同源证据位
   原理: 一个价位若同时是前低/缺口/颈线, 破位的代价比孤立位大, 更值得信任 */
function qxKeyDensity(bars, key, atrV) {
  try {
    if (!bars || !bars.length || !(key > 0) || !(atrV > 0)) return { v: 0.4, n: 0 };
    var n = bars.length, st = Math.max(1, n - 160);
    /* 带宽按 0.25ATR: 过宽会把整段行情都圈进来, 失去区分度 */
    var band = atrV * 0.25, lo = key - band, hi = key + band;
    var wsum = 0, cnt = 0;
    for (var i = st; i < n - 1; i++) {
      var b = bars[i], b2 = bars[i-1];
      if (!b || !b2) continue;
      var hits = 0, dmin = Infinity;
      if (b.l >= lo && b.l <= hi) { hits++; dmin = Math.min(dmin, Math.abs(b.l - key)); }
      if (b.h >= lo && b.h <= hi) { hits++; dmin = Math.min(dmin, Math.abs(b.h - key)); }
      if (b.o >= lo && b.o <= hi) { hits++; dmin = Math.min(dmin, Math.abs(b.o - key)); }
      if (b.c >= lo && b.c <= hi) { hits++; dmin = Math.min(dmin, Math.abs(b.c - key)); }
      var prevH = Number(b2.h), prevL = Number(b2.l), curL = Number(b.l), curH = Number(b.h);
      if (curL > prevH && prevH >= lo && prevH <= hi) { hits++; dmin = Math.min(dmin, Math.abs(prevH - key)); }
      if (curH < prevL && prevL >= lo && prevL <= hi) { hits++; dmin = Math.min(dmin, Math.abs(prevL - key)); }
      if (hits >= 2) {
        cnt++;
        /* 距离衰减: 正踩在位上(t=0)权重1, 贴边权重0 */
        var t = (dmin === Infinity) ? 1 : Math.min(1, dmin / band);
        wsum += (1 - t);
      }
    }
    /* 用加权和而非纯根数: 同样 10 根, 正中位比贴边值钱 */
    var v = 0.4;
    if (wsum >= 6) v = 1; else if (wsum >= 3.5) v = 0.85; else if (wsum >= 2) v = 0.7; else if (wsum >= 0.8) v = 0.55; else v = 0.35;
    return { v: v, n: cnt, w: Math.round(wsum * 100) / 100 };
  } catch (e) { return { v: 0.4, n: 0 }; }
}

/* Q7 结构一致度: 多周期(20/60/120 根)在这根 K 线上的方向是否一致
   原理: 20日低点、60日低点、120日低点若几乎重合, 说明该位是跨级别共识位
   用各窗口最低点与 key 的距离差衡量: 越接近说明越是一致位 */
function qxMultiTf(bars, key, atrV) {
  try {
    if (!bars || !bars.length || !(key > 0) || !(atrV > 0)) return { v: 0.4, spread: -1 };
    var n = bars.length, wins = [20, 60, 120], lows = [];
    for (var w = 0; w < wins.length; w++) {
      var lb = wins[w]; if (n < lb) continue;
      var mn = Infinity, st = n - lb;
      for (var i = st; i < n; i++) { var b = bars[i]; if (!b) continue; var l = Number(b.l); if (l > 0 && l < mn) mn = l; }
      if (mn !== Infinity) lows.push(mn);
    }
    if (lows.length < 2) return { v: 0.4, spread: -1 };
    /* 口径修正: 不是看各周期低点彼此差多少, 而是看「有几个周期的极值正好落在这个 key 上」。
       原口径会让远离现价的高位 key 反而得分高(因为三个周期低点都一样低), 方向错了。
       改为: 对每个周期, 算出它的极值到 key 的 ATR 倍数, 落在 0.5ATR 内算命中, 累加命中率。 */
    var hit = 0;
    for (var q2 = 0; q2 < lows.length; q2++) {
      var d2 = Math.abs(lows[q2] - key) / atrV;
      if (d2 <= 0.5) hit += 1;
      else if (d2 <= 1.0) hit += 0.6;
      else if (d2 <= 1.8) hit += 0.3;
    }
    var rate = hit / lows.length;
    var v = 0.2 + rate * 0.8;
    return { v: Math.round(v * 1000) / 1000, hit: Math.round(hit * 100) / 100, n: lows.length };
  } catch (e) { return { v: 0.4, spread: -1 }; }
}

/* Q8 影线拒绝强度: 关键位上是否出现过长影线拒绝(实际被买/卖盘打回)
   原理: 触及后留下长下影, 说明该位有真实承接盘; 比 qyTouchStat 只看收在上下更细 */
function qxWickReject(bars, key, atrV, sideDown) {
  try {
    if (!bars || !bars.length || !(key > 0) || !(atrV > 0)) return { v: 0.4, best: 0 };
    var n = bars.length, st = Math.max(1, n - 120), best = 0, cnt = 0;
    var band = atrV * 0.3;
    for (var i = st; i < n; i++) {
      var b = bars[i]; if (!b) continue;
      var o = Number(b.o), c = Number(b.c), h = Number(b.h), l = Number(b.l);
      if (!(o > 0) || !(c > 0) || !(h > 0) || !(l > 0)) continue;
      var body = Math.abs(c - o); if (body <= 0) body = (h - l) * 0.1;
      var touched = (l <= key + band && l >= key - band) || (h <= key + band && h >= key - band);
      if (!touched) continue;
      var wick = sideDown ? (Math.min(o, c) - l) : (h - Math.max(o, c));
      if (wick <= 0) continue;
      var ratio = wick / body;
      if (ratio > best) best = ratio;
      if (ratio >= 1.0) cnt++;
    }
    var v = 0.4;
    if (best >= 2.5 && cnt >= 2) v = 1; else if (best >= 1.8 && cnt >= 1) v = 0.85; else if (best >= 1.2) v = 0.7; else if (best >= 0.7) v = 0.55; else if (best > 0) v = 0.4; else v = 0.2;
    return { v: v, best: Math.round(best * 100) / 100, n: cnt };
  } catch (e) { return { v: 0.4, best: 0 }; }
}

/* Q9 波动压缩度: 到位前是否出现振幅收缩(能量积蓄)
   原理: 横盘收窄后再给方向, 比大幅震荡里随机摸到的位更可靠
   算法: 近 10 根平均振幅 / 前 60 根平均振幅 */
function qxSqueeze(bars) {
  try {
    if (!bars || bars.length < 75) return { v: 0.4, r: -1 };
    var n = bars.length;
    var s1 = 0, c1 = 0, s2 = 0, c2 = 0;
    for (var i = n - 10; i < n; i++) { var b = bars[i]; if (!b) continue; var a = (Number(b.h) - Number(b.l)) / (Number(b.c) || 1); if (a > 0) { s1 += a; c1++; } }
    for (var j = n - 70; j < n - 10; j++) { var b2 = bars[j]; if (!b2) continue; var a2 = (Number(b2.h) - Number(b2.l)) / (Number(b2.c) || 1); if (a2 > 0) { s2 += a2; c2++; } }
    if (!c1 || !c2 || !(s2 > 0)) return { v: 0.4, r: -1 };
    var r = (s1 / c1) / (s2 / c2);
    var v = 0.4;
    if (r <= 0.55) v = 1; else if (r <= 0.7) v = 0.85; else if (r <= 0.9) v = 0.7; else if (r <= 1.1) v = 0.55; else v = 0.35;
    return { v: v, r: Math.round(r * 100) / 100 };
  } catch (e) { return { v: 0.4, r: -1 }; }
}

/* ================= [QFACTOR-V2 END] ================= */

/* ================= [QSTOP-V2] 止损/止盈位独立评分 =================
   买入点用 qyQuality 打分, 但止损位与止盈位性质不同, 不能套用同一套因子:
   止损位最怕"离结构太近会被扫"和"离得太远不划算", 止盈位最怕"顶在压力位下方走不到"。
   故单独给两个评分函数, 同样只用历史 K 线证据。
================================================================ */

/* 止损位评分: 输入结构止损价, 返回 {v:0~1, distPct, room, note}
   因子: S1 结构贴合(止损就在前低/缺口下沿) S2 下方缓冲(下方无更近压力) S3 距离合理(ATR 倍数) */
function qxStopScore(bars, stop, entry, atrV) {
  try {
    if (!bars || !bars.length || !(stop > 0) || !(entry > 0) || !(atrV > 0)) return { v: 0.4, distPct: -1 };
    var n = bars.length;
    var distPct = (entry - stop) / entry * 100;
    /* S1 结构贴合: stop 是否与近期某低点接近 */
    var st = Math.max(1, n - 120), bestD = 1e9;
    for (var i = st; i < n - 1; i++) {
      var b = bars[i]; if (!b) continue;
      var l = Number(b.l); if (!(l > 0)) continue;
      var d = Math.abs(l - stop);
      if (d < bestD) bestD = d;
    }
    var s1 = 0.4;
    if (bestD <= atrV * 0.15) s1 = 1; else if (bestD <= atrV * 0.35) s1 = 0.85; else if (bestD <= atrV * 0.6) s1 = 0.65; else if (bestD <= atrV * 1.0) s1 = 0.45; else s1 = 0.3;
    /* S2 缓冲: stop 与 entry 之间不得再压着别的结构(否则等于止损设在半路) */
    var midLows = 0;
    for (var j = st; j < n - 1; j++) {
      var b2 = bars[j]; if (!b2) continue;
      var l2 = Number(b2.l); if (!(l2 > 0)) continue;
      if (l2 > stop + atrV * 0.2 && l2 < entry - atrV * 0.2) midLows++;
    }
    var s2 = midLows === 0 ? 1 : (midLows <= 2 ? 0.7 : 0.45);
    /* S3 距离带: ATR 倍数 1.0~2.5 最合理 */
    var mult = (entry - stop) / atrV;
    var s3 = 0.4;
    if (mult >= 1.0 && mult <= 2.5) s3 = 1; else if (mult >= 0.7 && mult <= 3.5) s3 = 0.8; else if (mult >= 0.5 && mult <= 5.0) s3 = 0.6; else s3 = 0.3;
    var v = s1 * 0.40 + s2 * 0.30 + s3 * 0.30;
    return { v: Math.round(v * 1000) / 1000, distPct: Math.round(distPct * 100) / 100, s1: s1, s2: s2, s3: s3, mult: Math.round(mult * 100) / 100, midLows: midLows };
  } catch (e) { return { v: 0.4, distPct: -1 }; }
}

/* 止盈位评分: 目标位上方是否有历史压力, 有压力则降权(走不到) */
function qxTpScore(bars, tp, entry, atrV) {
  try {
    if (!bars || !bars.length || !(tp > 0) || !(entry > 0) || !(atrV > 0)) return { v: 0.4, rr: -1 };
    var n = bars.length, st = Math.max(1, n - 160);
    /* T1 上方压力: tp 与 entry 之间压着多少个前高 */
    var hh = 0;
    for (var i = st; i < n - 1; i++) {
      var b = bars[i]; if (!b) continue;
      var h = Number(b.h); if (!(h > 0)) continue;
      if (h > entry + atrV * 0.3 && h < tp - atrV * 0.2) hh++;
    }
    var t1 = hh === 0 ? 1 : (hh <= 2 ? 0.75 : (hh <= 5 ? 0.55 : 0.35));
    /* T2 盈亏比 */
    var rr = (tp - entry) / Math.max(atrV, 1e-9);
    var t2 = 0.4;
    if (rr >= 2.0 && rr <= 5.0) t2 = 1; else if (rr >= 1.5) t2 = 0.8; else if (rr >= 1.0) t2 = 0.6; else t2 = 0.35;
    /* T3 是否在历史成交密集区之外 */
    var dense = 0;
    for (var j = st; j < n - 1; j++) { var b2 = bars[j]; if (!b2) continue; var c2 = Number(b2.c); if (c2 > tp - atrV * 0.5 && c2 < tp + atrV * 0.5) dense++; }
    var t3 = dense <= 3 ? 1 : (dense <= 8 ? 0.75 : 0.5);
    var v = t1 * 0.45 + t2 * 0.30 + t3 * 0.25;
    return { v: Math.round(v * 1000) / 1000, rr: Math.round(rr * 100) / 100, t1: t1, t2: t2, t3: t3, hh: hh, dense: dense };
  } catch (e) { return { v: 0.4, rr: -1 }; }
}

/* ================= [QSTOP-V2 END] ================= */

/* F5 量价背离度: 价格创新低/新高而量能未同步放大, 说明该方向动能衰竭
   原理: 真突破要量, 无量假破多。买点侧看「越低量越小」= 抛压枯竭, 越好;
         卖点侧看「越高量越小」= 追买不足, 越好。用 20 根内的极值根量对比窗口均量。 */
function qxVolDiverge(bars, key, sideDown) {
  try {
    if (!bars || bars.length < 30 || !(key > 0)) return { v: 0.4, r: 0 };
    var n = bars.length, st = Math.max(1, n - 20);
    var vAvg = 0, vc = 0;
    for (var i = st; i < n; i++) { var vv = Number(bars[i] && bars[i].v); if (vv > 0) { vAvg += vv; vc++; } }
    if (!(vc > 0) || !(vAvg > 0)) return { v: 0.4, r: 0 };
    vAvg = vAvg / vc;
    var extV = 0, extD = Infinity;
    for (var j = st; j < n; j++) {
      var b = bars[j]; if (!b) continue;
      var px = sideDown ? Number(b.l) : Number(b.h);
      var vb = Number(b.v) || 0;
      if (!(px > 0) || !(vb > 0)) continue;
      var d = Math.abs(px - key);
      if (d < extD) { extD = d; extV = vb; }
    }
    if (!(extV > 0)) return { v: 0.4, r: 0 };
    var r = extV / vAvg;
    var v;
    if (r <= 0.6) v = 1;
    else if (r <= 0.85) v = 0.8;
    else if (r <= 1.2) v = 0.55;
    else if (r <= 1.8) v = 0.35;
    else v = 0.2;
    return { v: v, r: Math.round(r * 1000) / 1000 };
  } catch (e) { return { v: 0.4, r: 0 }; }
}

/* [QFACTOR-AGG] 五因子等权汇总
   返回 { q, detail, note }
   q 为 0~1 的质量系数, 直接参与排序(等权: 每因子各占 0.2)
   注意: 未做任何权重调优, 因子之间严格等权, 避免样本内调参 */
function qyQuality(o) {
  try {
    o = o || {};
    var bars = o.bars, key = o.key, idx = o.idx, sideDown = !!o.sideDown;
    var atrV = Number(o.atrV) || 0, tol = Number(o.tol) || 0;
    var F = {};
    /* Q1 触碰与守住: 主力子 */
    var ts = qyTouchStat(bars, key, tol, sideDown, o.look || 60);
    var q1 = 0;
    if (ts.touchN >= 2 && ts.holdRate >= 0.7) q1 = 1;
    else if (ts.touchN >= 2 && ts.holdRate >= 0.5) q1 = 0.6;
    else if (ts.touchN >= 1 && ts.holdRate >= 0.5) q1 = 0.5;
    else if (ts.touchN >= 2) q1 = 0.2;
    else q1 = 0.3;
    F.touchN = ts.touchN; F.holdRate = ts.holdRate; F.q1 = q1;
    /* Q2 时间衰减 */
    var dc = (idx >= 0) ? qyAgeDecay(bars, idx, o.look || 61) : 1;
    F.ageDecay = dc; F.q2 = (dc - 0.5) / 0.5;   /* 0.5~1 -> 0~1 */
    /* Q3 量能验证 */
    var vr = (idx >= 0) ? qyVolAtKey(bars, idx) : 1;
    var q3 = 0.5;
    if (vr >= 1.5) q3 = 1; else if (vr >= 1.0) q3 = 0.7; else if (vr >= 0.6) q3 = 0.5; else q3 = 0.2;
    F.volRatio = vr; F.q3 = q3;
    /* Q4 共振质量: 由调用方传入类别列表, 按类别权重求均值 */
    var kinds = o.kinds || [];
    var W = { A: 1.0, B: 0.8, C: 0.7, D: 0.5, E: 0.3, T: 0.6 };
    var q4 = 0;
    if (kinds.length) {
      var s = 0;
      for (var i2 = 0; i2 < kinds.length; i2++) { s += (W[kinds[i2]] !== undefined ? W[kinds[i2]] : 0.4); }
      q4 = s / kinds.length;
    } else q4 = 0.3;
    F.kinds = kinds; F.q4 = q4;
    /* Q5 下方/上方承接 */
    var bh = qyBelowHard(bars, key, atrV, sideDown);
    var q5 = bh.has ? (bh.n >= 2 ? 1 : 0.7) : 0.2;
    F.belowN = bh.n; F.q5 = q5;
    /* ---- [F12345] 新增五因子 F1~F5: 在 ABCD 主打分之上追加精准度证据 ----
       F1 关键位密集度  F2 多周期结构一致度  F3 影线拒绝强度
       F4 波动压缩度    F5 量价背离度
       全部 0~1, 数据不足返中性 0.4, 不倒扣、不依赖未来数据。 */
    var _A2 = atrV > 0 ? atrV : ((bars && bars.length) ? Math.abs(Number(bars[bars.length-1].c)) * 0.02 : 0);
    var _kd = qxKeyDensity(bars, key, _A2);
    F.densityN = _kd.n; F.F1 = _kd.v;
    var _mt = qxMultiTf(bars, key, _A2);
    F.tfSpread = _mt.spread; F.F2 = _mt.v;
    var _wr = qxWickReject(bars, key, _A2, sideDown);
    F.wickBest = _wr.best; F.F3 = _wr.v;
    var _sq = qxSqueeze(bars);
    F.squeezeR = _sq.r; F.F4 = _sq.v;
    var _dv = qxVolDiverge(bars, key, sideDown);
    F.divR = _dv.r; F.F5 = _dv.v;
    /* ---- 汇总: 十因子完全等权, 各占 10% (用户 2026-11-12 拍板口径 B) ----
       变更沿革:
         旧: _base5*0.60 + _fsum*0.40 —— ABCD 五因子合计 60%, F1~F5 合计 40%。
         新: 十个因子直接相加除以 10, 权重完全相等, 各占 0.10。
       为什么可以做等权(量纲校验, 已逐条核对):
         q1 触碰守住   : 离散档位 0/0.2/0.3/0.5/0.6/1      -> 0~1
         F.q2 时间衰减 : (dc-0.5)/0.5, dc∈[0.5,1] 已归一    -> 0~1
         q3 量能验证   : 离散档位 0.2/0.5/0.7/1             -> 0~1
         q4 共振质量   : s/kinds.length, 类别权重 0.3~1.0    -> 0.3~1
         q5 承接       : 离散档位 0.2/0.7/1                 -> 0~1
         F1~F5         : qxKeyDensity/MultiTf/WickReject/Squeeze/VolDiverge
                         设计即 0~1, 数据不足返中性 0.4      -> 0~1
       十个分量全在 0~1 (q4 下限 0.3 略偏高, 属设计上「有共振即偏正」, 不构成量纲失真),
       直接算术平均不会让任何单一因子因量纲大而压倒其余, 因此不需要额外归一化。
       注: F.touchN / F.belowN / F.kinds / F.densityN / F.wickBest / F.divR 等为随附原始值,
       只供展示与调试, 不参与求和, 保持原样输出, 下游无感知。
       权重仍为固定先验, 不随数据调整, 不做样本内拟合。 */
    var _q1 = q1, _q2 = F.q2, _q3 = q3, _q4 = q4, _q5 = q5;
    var _f1 = F.F1, _f2 = F.F2, _f3 = F.F3, _f4 = F.F4, _f5 = F.F5;
    var _eqSum = (_q1 + _q2 + _q3 + _q4 + _q5 + _f1 + _f2 + _f3 + _f4 + _f5);
    var q = _eqSum / 10;
    /* 保留 base5/fsum 两个旧字段供下游/调试对照, 语义不变(组内均值, 不再加权) */
    var _base5 = (q1 + F.q2 + q3 + q4 + q5) / 5;
    var _fsum  = (F.F1 + F.F2 + F.F3 + F.F4 + F.F5) / 5;
    F.base5 = Math.round(_base5 * 1000) / 1000;
    F.fsum  = Math.round(_fsum * 1000) / 1000;
    F.eq10 = Math.round(_eqSum * 1000) / 1000;
    F.weights = 'eq10';
    F.q = Math.round(q * 1000) / 1000;
    return F;
  } catch (e) { return { q: 0.3, err: e.message }; }
}

/* ================= 订单流 L3 (逐笔成交) =================
   [L3-WHY] 价格交易出动作, 但「这一下是真是假」只看 K 线判别不出来:
   同样一根放量阳线, 主动买单推上去和被动卖出被吃掉, 后续走势完全不同。
   L3 = 把逐笔成交按「主动方向」汇总, 看真实买卖压力在哪一边。
   判级三种结果: true(真) / false(假) / null(未判, 取不到数据时)
   数据源: 新浪 hq.sinajs.cn 逐笔明细 (sina ssi_1_ 接口), GBK 编码需转码。
   硬约束: 苹果 Scriptable 无 Python / 无 eltdx, 只能 HTTP; 取不到就明确标「L3 未判」,
   绝不把空数据当「无异常」。 */
var QY_FLOW_ON = true;              /* 总开关, 关掉则全部返回 null */
var QY_FLOW_TIMEOUT = 4;            /* 秒, 逐笔接口等太久会拖死整张页面 */
var QY_FLOW_BIG_LOT = 50000;  /* [L3-500LOT] 用户拍板 500 手 = 50000 股。原 [L3-UNIT-FIX] 单位是「股」不是「手」: CN_TransListV2 返回量为股数(实测 p50=7200, max=1549000); 旧值 300 按手写、实际按股比, 601212 实测 2000 笔 1958 笔被判大单。改 30000 股 = 300 手。 */
var QY_FLOW_BUY_MIN_PCT = 55;       /* 主动买占比 >= 55% 才算买方占优 */
var QY_FLOW_FAKE_LOT = 200000;      /* [L3-UNIT-FIX] 2000 手 = 200000 股, 旧值按手写、实际按股比, 同上修正 */
var QY_FLOW_FAKE_ORD = 50;          /* 大单笔数 >= 50 笔 -> 疑做量 */
var QY_FLOW_FAKE_NET_RATIO = 0.10;  /* [L3-FAKE-FIX] 疑做量第二判据: |大单净额| / 大单双边总量 < 此值。
                                        旧式 Math.abs(bigNet) < bigBuy*0.3 量纲错配(净额比买入额), 恒为真;
                                        601212 实测 30139265 分母得 2.13%, 双向势均力敌即疑做量。 */
var QY_FLOW_NEUTRAL_CUT = '145700';   /* [FIX-AUC-CUT] 14:57 起为收盘集合竞价, 与开盘 09:25 前同属竞价桶(side=4), 不参与主动买卖占比 */ /* 15:03 后的成交不参与方向判定(尾盘集合竞价) */
var QY_FLOW_FAKE_LOT_SANDBOX = true;
var QY_FLOW_NUM = 6000;              /* [SINA-FULL] 新浪 CN_TransListV2 单次可给 6000 行, 实测解析出 4368 笔覆盖 09:25~15:00 全天 */
var QY_FLOW_EM_ON = true;               /* [L3-EM][SINA-FULL] 东财优先试一次; 失败/被限流则自动落新浪, 见 qyFlowFetch */
var QY_FLOW_EM_POS = 5000;             /* [L3-EM] 东财单次拉取条数, pos=-5000 即取全天 */
var QY_FLOW_L2_LOTS = [300, 500, 1000, 2000]; /* [L3-EM] L2 大单四档, 单位手 */
var QY_FLOW_DENS_MIN = 15000;       /* [L3-DENS-V2] 每笔均手 >= 15000 股(150 手) 视为密集成交, L3 密度项加分。
                                       五票实测: 601212=25249, 600036=24111, 601366=18742 加分;
                                       000001=9654, 300750=9665 不加分, 区分力由此恢复。 */

/* ---------- 东财逐笔（EM）: push2 details/get ----------
   [L3-EM] 实测可取全天 4000+ 条, 字段 f51..f55 = 时间,价格,量(手),笔数,方向
   方向 1=主动买 2=主动卖 4=中性/竞价; 单位是手, 入口处 x100 换成股与新浪口径对齐。 */
function qyFlowSecidEM(code) {
  try {
    var c = String(code).replace(/[^0-9]/g, '');
    if (c.length !== 6) return null;
    if (/^(6|9)/.test(c)) return '1.' + c;
    if (/^(0|2|3)/.test(c)) return '0.' + c;
    return null;
  } catch (e) { return null; }
}

function qyFlowParseEM(raw) {
  try {
    if (!raw) return null;
    var obj = null;
    try { obj = JSON.parse(raw); } catch (e1) { return null; }
    if (!obj || !obj.data || !obj.data.details) return null;
    var arr = obj.data.details;
    if (!arr.length) return null;
    var out = [];
    for (var i = 0; i < arr.length; i++) {
      var ln = arr[i]; if (!ln) continue;
      var f = String(ln).split(',');
      if (f.length < 4) continue;
      var tn = f[0], px = Number(f[1]), lots = Number(f[2]), ord = Number(f[3]) || 1;
      var sd = Number(f[4]);
      if (!isFinite(px) || px <= 0 || !isFinite(lots) || lots < 0) continue;
      var vol = lots * 100;
      if (tn <= '092500' || tn >= QY_FLOW_NEUTRAL_CUT) sd = 4;
      else if (sd !== 1 && sd !== 2) sd = 4;
      out.push({ t: tn, px: px, vol: vol, oc: Math.round(px * vol), side: sd, ord: ord });
    }
    return out.length ? out : null;
  } catch (e) { return null; }
}

/* ---------- flowStats3: 三层统计 (保留 flowStats 全部旧字段) ----------
   L1 主动买卖占比; L2 大单分档净额; L3 粒度(平均聚合笔数) */
function flowStats3(ticks) {
  try {
    if (!ticks || !ticks.length) return { ok: false, n: 0, why: '无逐笔数据', tag: 'L3 未判' };
    var n = ticks.length;
    var buyVol = 0, sellVol = 0, bigBuy = 0, bigSell = 0, auVol = 0, bigCnt = 0;
    var cnt1 = 0, cnt2 = 0, neuVol = 0, neuCnt = 0;
    var ordTot = 0, ordCnt = 0, noOrdCnt = 0;
    var T = QY_FLOW_L2_LOTS;
    var tiers = [];
    for (var k = 0; k < T.length; k++) tiers.push({ lot: T[k], buy: 0, sell: 0, net: 0, cnt: 0 });
    for (var i = 0; i < n; i++) {
      var tk = ticks[i]; if (!tk) continue;
      var v = Number(tk.vol) || 0;
      var sd = tk.side;
      var o = Number(tk.ord) || 1;
      if (sd === 4) { auVol += v; neuVol += v; neuCnt++; continue; }
      ordTot += o; ordCnt++;
      if (tk.noOrd) noOrdCnt++;
      if (sd === 1) { buyVol += v; cnt1++; if (v >= QY_FLOW_BIG_LOT) { bigBuy += v; bigCnt++; } }
      else if (sd === 2) { sellVol += v; cnt2++; if (v >= QY_FLOW_BIG_LOT) { bigSell += v; bigCnt++; } }
      var lots = v / 100;
      for (var k2 = 0; k2 < T.length; k2++) {
        if (lots >= T[k2]) {
          if (sd === 1) tiers[k2].buy += v; else if (sd === 2) tiers[k2].sell += v;
          tiers[k2].cnt++;
        }
      }
    }
    for (var k3 = 0; k3 < tiers.length; k3++) tiers[k3].net = tiers[k3].buy - tiers[k3].sell;
    var dirTot = buyVol + sellVol;
    var buyPct = dirTot > 0 ? (buyVol / dirTot * 100) : 0;
    var bigNet = bigBuy - bigSell;
    var tag = '', why = '';
    if (!(dirTot > 0)) { return { ok: false, n: n, auctionVol: auVol, why: '连续竞价成交为 0', tag: 'L3 未判' }; }
    if (buyPct >= QY_FLOW_BUY_MIN_PCT) { tag = '买方占优'; why = '主动买 ' + buyPct.toFixed(2) + '%'; }
    else if (buyPct <= (100 - QY_FLOW_BUY_MIN_PCT)) { tag = '卖方占优'; why = '主动买仅 ' + buyPct.toFixed(2) + '%'; }
    else { tag = '多空均衡'; why = '主动买 ' + buyPct.toFixed(2) + '%'; }
    var _bigTot = bigBuy + bigSell;
    var _netRatio = _bigTot > 0 ? (Math.abs(bigNet) / _bigTot) : 0;
    var fake = false;
    if (bigCnt >= QY_FLOW_FAKE_ORD && _netRatio < QY_FLOW_FAKE_NET_RATIO) fake = true;
    return {
      ok: true, n: n, buyPct: Math.round(buyPct * 100) / 100,
      sellPct: Math.round((100 - buyPct) * 100) / 100,
      bigNet: Math.round(bigNet), bigBuy: Math.round(bigBuy), bigSell: Math.round(bigSell),
      bigCnt: bigCnt, auctionVol: Math.round(auVol),
      tag: tag, why: why, fake: fake,
      neuVol: Math.round(neuVol), neuCnt: neuCnt, buyCnt: cnt1, sellCnt: cnt2,
      L1: { buyPct: Math.round(buyPct * 100) / 100, sellPct: Math.round((100 - buyPct) * 100) / 100,
            neuVol: Math.round(neuVol), neuCnt: neuCnt, buyCnt: cnt1, sellCnt: cnt2 },
      L2: { bigBuy: Math.round(bigBuy), bigSell: Math.round(bigSell), bigNet: Math.round(bigNet),
            bigCnt: bigCnt, netRatio: Math.round(_netRatio * 1000) / 1000, tiers: tiers },
      /* [L3-DENS-V2] 密度项改用「有效均手」: 新浪逐笔无笔数字段(noOrdCnt===ordCnt),
         旧 avgOrd 恒 null 使密度项永久跳过, L3 判别力归零(实测五票四票未判)。
         vOrd  = 有效笔数(仅统计带 ord 的笔), 无 ord 时退化为成交笔数;
         vAvgLot = dirTot / vOrd = 每笔真实均手, 五票实测 25249/18742/24111/9654/9665,
         具备区分力, 取代原 avgOrd 做密度判据。 */
      L3: { n: n, avgLot: Math.round(dirTot / (ordCnt > 0 ? ordCnt : 1)),
            avgOrd: (ordCnt > 0 && noOrdCnt === ordCnt) ? null : Math.round(ordTot / (ordCnt > 0 ? ordCnt : 1) * 10) / 10,
            dens: ordCnt > 0 ? Math.round(dirTot / ordCnt) : 0,
            /* [L3-DENS-V3] vOrd 方案作废: 新浪源每条均带 noOrd:true,
               ordCnt===noOrdCnt -> ordCnt-noOrdCnt 恒 0 -> vAvgLot 恒 0, 实测五票全为 0。
               真正的「每笔均手」是 avgLot = dirTot/ordCnt, 已在上行算出。 */
            vOrd: ordCnt,
            vAvgLot: ordCnt > 0 ? Math.round(dirTot / ordCnt) : 0,
            noOrd: (ordCnt > 0 && noOrdCnt === ordCnt) }
    };
  } catch (e) { return { ok: false, n: 0, why: '统计异常:' + e.message, tag: 'L3 未判' }; }
}

/* ---------- qyFlowL3x: 三层加权判级 ----------
   L1 主动买占比 ±2; L2 300 手档净额 ±2; L3 密度(平均聚合笔数>=20) ±1;
   合计 >=3 判真, <=-3 判假, 否则未判。fake 且判真时降级为未判。 */
function qyFlowL3x(dir, stats) {
  try {
    if (!QY_FLOW_ON) return { lvl: null, tag: 'L3 未判', detail: '开关关闭', stats: null };
    if (!stats || stats.ok !== true) {
      return { lvl: null, tag: 'L3 未判', detail: (stats && stats.why) ? stats.why : '无数据', stats: stats || null };
    }
    var sgn = (dir === 'sell') ? -1 : 1;
    var bp = stats.buyPct, L2 = stats.L2 || null, L3 = stats.L3 || null;
    var sc = 0;
    if (bp >= QY_FLOW_BUY_MIN_PCT) sc += 2;
    else if (bp <= (100 - QY_FLOW_BUY_MIN_PCT)) sc -= 2;
    var tBuy = 0, tSell = 0, tCnt = 0;
    if (L2 && L2.tiers && L2.tiers.length) {
      for (var k = 0; k < L2.tiers.length; k++) { if (L2.tiers[k].lot === 300) { tBuy = L2.tiers[k].buy; tSell = L2.tiers[k].sell; tCnt = L2.tiers[k].cnt; } }
    }
    var tNet = tBuy - tSell;
    if (tNet > 0) sc += 2; else if (tNet < 0) sc -= 2;
    /* [L3-DENS-V2] 密度项改用 vAvgLot(每笔真实均手), 阈值按五票实测分布定:
         25249 / 24111 / 18742 属大额密集成交(>=15000) 加分;
         9654 / 9665 属正常散单(<15000) 不加分。
       旧 avgOrd 在无笔数源恒 null, 该项被永久跳过, 导致五票四票「未判」= 判别力归零。
       无 vAvgLot(vOrd=0) 时才回退到 avgOrd, 再回退到中性跳过。 */
    var dens = (L3 && L3.vAvgLot) ? L3.vAvgLot : null;  /* [L3-DENS-V3] vAvgLot 已修正为 avgLot 同义 */
    if (dens === null && L3 && L3.avgOrd !== null && L3.avgOrd !== undefined) dens = L3.avgOrd;
    if (dens !== null && dens >= QY_FLOW_DENS_MIN) { if (sc > 0) sc += 1; else if (sc < 0) sc -= 1; }
    var parts = [];
    parts.push('L1 主动买 ' + bp + '%');
    parts.push('L2 大单(' + tCnt + '笔)净' + (tNet >= 0 ? '入 ' : '出 ') + qyFlowVol(Math.abs(tNet)));
    parts.push(dens === null ? 'L3 密度不可测(本源无笔数)' : ('L3 均 ' + dens + '股/笔' + (dens >= QY_FLOW_DENS_MIN ? ' 密集' : ' 散')));
    var total = sgn * sc;
    var lvl, note = '';
    if (total >= 3) lvl = true;
    else if (total <= -3) lvl = false;
    else { lvl = null; note = ' · 三层未达阈'; }
    if (stats.fake) {
      note += ' · 疑做量';
      if (lvl === true) lvl = null;
    }
    return { lvl: lvl, tag: (lvl === true ? '真' : (lvl === false ? '假' : '未判')),
             detail: parts.join(', ') + note, stats: stats };
  } catch (e) { return { lvl: null, tag: 'L3 未判', detail: '判级异常:' + e.message, stats: null }; }
}

/* ---------- qyFlowSecid: 转新浪逐笔接口的代码段 ----------
   新浪逐笔: http://vip.stock.finance.sina.com.cn/quotes_service/api/json_v2.php/CN_Transactions.getAllPageTime?date=YYYY-MM-DD&symbol=sh601212
   沪市 sh, 深市 sz; 逐笔接口不认 bj(北交), 返回 null 即「未判」。 */
function qyFlowSecid(code) {
  try {
    var c = String(code).replace(/[^0-9]/g, '');
    if (c.length !== 6) return null;
    if (/^(6|9)/.test(c)) return 'sh' + c;
    if (/^(0|2|3)/.test(c)) return 'sz' + c;
    return null;   /* 4/8 开头北交所: 接口不支持 */
  } catch (e) { return null; }
}

/* ---------- qyFlowGBK: 字节数组 -> 中文字符串 (GBK/GB18030) ----------
   [FIX-GBK] 新浪接口返回 GBK 编码。Scriptable 的 loadString 默认按 UTF-8 解,
   遇到中文会变乱码; 但我们只用到数字和英文逗号, 所以先做编码检测:
   若解出来是正常 ASCII 数字则直接用, 若出现替换符(U+FFFD)或私用区字符则告警。
   返回 {ok, text, why} —— why 非空表示编码可疑, 上层据此标「L3 未判」。 */
function qyFlowGBKDetect(txt) {
  try {
    if (txt === null || txt === undefined) return { ok: false, why: '空响应' };
    var t = String(txt);
    if (!t.length) return { ok: false, why: '空响应' };
    var bad = 0, priv = 0;
    for (var i = 0; i < t.length; i++) {
      var cc = t.charCodeAt(i);
      if (cc === 0xFFFD) bad++;
      else if (cc >= 0xE000 && cc <= 0xF8FF) priv++;
    }
    if (bad > 0 || priv > 0) return { ok: false, why: '编码异常(替换符' + bad + '/私用区' + priv + ')' };
    return { ok: true, why: '' };
  } catch (e) { return { ok: false, why: '检测异常' }; }
}

/* ---------- qyFlowParseSina: 解析新浪逐笔原始文本 ----------
   [FIX-1114AUC] 14:57 之后的成交一律归入竞价桶(side=4), 不参与主动买/卖判定:
   集合竞价阶段的「成交」是撮合结果, 不是主动买也不是主动卖, 混进去会污染占比。
   新浪逐笔每行: 成交时间,成交价,成交量(股),成交额,方向
   方向: B=主动买 S=主动卖 (部分返回无方向字段, 用价格变化推断)
   返回裸 tick 数组 [{t, px, vol, oc, side}], side: 1=主动买 2=主动卖 4=竞价桶
   —— 不包装成 {ok,ticks}, 调用方直接拿数组判长度, 少一层错误猜测。 */
function qyFlowParseSina(txt) {
  try {
    if (!txt) return [];
    var raw = String(txt);
    var out = [];
    var prevPx = 0;
    var parts = raw.split(/[\r\n]+/);
    for (var i = 0; i < parts.length; i++) {
      var line = String(parts[i]).replace(/^\s+|\s+$/g, '');
      if (!line) continue;
      var tm = '', px = 0, vol = 0, dir = '';
      /* [FIX-FLOW-RAW] 新浪 getAllPageTime 真实返回:
         trade_item_list[0] = new Array('15:00:01', '840500', '4.670', 'DOWN');
         顺序固定为 时间, 成交量(手), 价格, 方向(UP/DOWN/EQUAL)
         注意: 成交量在前、价格在后, 若按 CSV 通用顺序取会把 840500 当价格、4.67 当量, 必须专门识别。 */
      var mArr = line.match(/new\s+Array\s*\((.*)\)\s*;?\s*$/);
      var fields = null;
      if (mArr) {
        fields = [];
        var body = mArr[1];
        var reF = /'([^']*)'|"([^"]*)"|([^,\s]+)/g, mm;
        while ((mm = reF.exec(body)) !== null) {
          var v = (mm[1] !== undefined) ? mm[1] : ((mm[2] !== undefined) ? mm[2] : mm[3]);
          fields.push(String(v).replace(/^\s+|\s+$/g, ''));
        }
      }
      if (fields && fields.length >= 3 && /^[0-9]{2}:[0-9]{2}:[0-9]{2}$/.test(fields[0])) {
        tm = fields[0];
        if (fields.length >= 4) {
          /* 4 字段: 时间, 量, 价, 方向 */
          vol = parseInt(fields[1], 10) || 0;
          px = parseFloat(fields[2]) || 0;
          dir = fields[3];
        } else {
          /* 3 字段: 时间, 价, 量 */
          px = parseFloat(fields[1]) || 0;
          vol = parseInt(fields[2], 10) || 0;
        }
        if (dir === 'UP') dir = 'B'; else if (dir === 'DOWN') dir = 'S'; else if (dir === 'EQUAL') dir = 'N';
      } else {
        /* 备用 A: 新浪 json_v2 风格 */
        var mTime = line.match(/"?ticktime"?\s*[:=]\s*"?([0-9]{2}:[0-9]{2}:[0-9]{2})"?/);
        if (mTime) tm = mTime[1];
        var mPx = line.match(/"?price"?\s*[:=]\s*"?([0-9.]+)"?/);
        if (mPx) px = parseFloat(mPx[1]);
        var mVol = line.match(/"?volume"?\s*[:=]\s*"?([0-9]+)"?/);
        if (mVol) vol = parseInt(mVol[1], 10);
        var mDir = line.match(/"?direction"?\s*[:=]\s*"?([BS])"?/);
        if (mDir) dir = mDir[1];
        if (!tm || !(px > 0) || !(vol > 0)) {
          /* 备用 B: 纯 CSV 行 时间,价,量,方向 */
          var cf = line.split(',');
          if (cf.length < 3) continue;
          for (var k = 0; k < cf.length; k++) {
            var f = String(cf[k]).replace(/["\s]/g, '');
            if (/^[0-9]{2}:[0-9]{2}:[0-9]{2}$/.test(f)) tm = f;
            else if (/^[BSN]$/.test(f)) dir = f;
          }
          if (!tm) continue;
          var nums = [];
          for (var k2 = 0; k2 < cf.length; k2++) {
            var f2 = String(cf[k2]).replace(/["\s]/g, '');
            if (/^[0-9]+(\.[0-9]+)?$/.test(f2)) nums.push(parseFloat(f2));
          }
          if (nums.length >= 2) { px = nums[0]; vol = nums[1]; }
        }
        if (!tm || !(px > 0) || !(vol > 0)) continue;
      }
      /* [FIX-AUC-WIN] 集合竞价桶: 09:15~09:25 开盘竞价 + 14:57~15:00 收盘竞价 + 15:00 后
         这些成交不是连续竞价的方向性成交, 一律 side=4 单独归集, 不参与主动买卖占比。 */
      var tn = String(tm).replace(/:/g, '');
      var side = 0;
      if (tn <= '092500') side = 4;
      else if (tn >= QY_FLOW_NEUTRAL_CUT) side = 4;
      else if (dir === 'B') side = 1;
      else if (dir === 'S') side = 2;
      else if (dir === 'N') side = 0;
      else if (prevPx > 0) { side = (px > prevPx) ? 1 : ((px < prevPx) ? 2 : 0); }
      prevPx = px;
      /* [SINA-FULL] 新浪 CN_TransListV2 只有 时间,量,价,方向 四个字段, 没有笔数。
         不伪造 ord, 留空由 flowStats3 判为无笔数来源, L3 密度项自动跳过;
         否则每一条都当 1 笔, 会算出 dens≈1 这种不存在的结论。 */
      out.push({ t: tm, px: px, vol: vol, oc: Math.round(px * vol), side: side, noOrd: true });
    }
    return out;
  } catch (e) { return []; }
}

/* ---------- flowStats: 逐笔汇总 -> 订单流结论 ----------
   返回 {ok, n, buyPct, sellPct, bigNet, auctionVol, bigCnt, tag, why}
   ok=false 即「L3 未判」, why 写明原因(此时绝不能当成「无异常」)。 */
/* [L3-3LAYER] 对外口 flowStats 现指向三层统计 flowStats3; 旧实现保留为 flowStats_old 仅供对照。 */
function flowStats(ticks) { return flowStats3(ticks); }

function flowStats_old(ticks) {
  try {
    if (!ticks || !ticks.length) return { ok: false, n: 0, why: '无逐笔数据', tag: 'L3 未判' };
    var n = ticks.length;
    var buyVol = 0, sellVol = 0, bigBuy = 0, bigSell = 0, auVol = 0, bigCnt = 0;
    var cnt1 = 0, cnt2 = 0;
    for (var i = 0; i < n; i++) {
      var tk = ticks[i]; if (!tk) continue;
      var v = Number(tk.vol) || 0;
      var sd = tk.side;
      if (sd === 4) { auVol += v; continue; }
      if (sd === 1) { buyVol += v; cnt1++; if (v >= QY_FLOW_BIG_LOT) { bigBuy += v; bigCnt++; } }
      else if (sd === 2) { sellVol += v; cnt2++; if (v >= QY_FLOW_BIG_LOT) { bigSell += v; bigCnt++; } }
    }
    var dirTot = buyVol + sellVol;
    var buyPct = dirTot > 0 ? (buyVol / dirTot * 100) : 0;
    var bigNet = bigBuy - bigSell;
    var tag = '', why = '';
    if (!(dirTot > 0)) { return { ok: false, n: n, auctionVol: auVol, why: '连续竞价成交为 0(可能全为竞价或停牌)', tag: 'L3 未判' }; }
    if (buyPct >= QY_FLOW_BUY_MIN_PCT) { tag = '买方占优'; why = '主动买 ' + buyPct.toFixed(2) + '%'; }
    else if (buyPct <= (100 - QY_FLOW_BUY_MIN_PCT)) { tag = '卖方占优'; why = '主动买仅 ' + buyPct.toFixed(2) + '%'; }
    else { tag = '多空均衡'; why = '主动买 ' + buyPct.toFixed(2) + '%(在 45~55 之间)'; }
    /* 疑做量: 大单笔数很多但净额小, 或双向大单同时巨大 */
    var fake = false;
    /* [L3-FAKE-FIX] 旧判据 Math.abs(bigNet) < bigBuy * 0.3 量纲错配:
       左是「净额」右是「买入总额 x 0.3」, 实测左 640935 vs 右 4617030 恒为真, 永远判不出真。
       改为「净额 ÷ 大单双边总量」, 与大单笔数一起构成 双向势均力敌 的疑做量形态。 */
    var _bigTot = bigBuy + bigSell;
    var _netRatio = _bigTot > 0 ? (Math.abs(bigNet) / _bigTot) : 0;
    if (bigCnt >= QY_FLOW_FAKE_ORD && _netRatio < QY_FLOW_FAKE_NET_RATIO) fake = true;
    return {
      ok: true, n: n, buyPct: Math.round(buyPct * 100) / 100,
      sellPct: Math.round((100 - buyPct) * 100) / 100,
      bigNet: Math.round(bigNet), bigBuy: Math.round(bigBuy), bigSell: Math.round(bigSell),
      bigCnt: bigCnt, auctionVol: Math.round(auVol),
      tag: tag, why: why, fake: fake
    };
  } catch (e) { return { ok: false, n: 0, why: '统计异常:' + e.message, tag: 'L3 未判' }; }
}

/* ---------- qyFlowVol: 股数 -> 人读量 ----------
   [L3-UNIT-FIX2] bigNet/bigBuy/bigSell 单位是「股」(CN_TransListV2 原始口径)。
   旧代码直接拼 ' 手', 会把 345 万股写成 3452200 手, 虚高 100 倍。
   统一改为: 绝对值 >= 10000 股 -> 显示「万」, 否则显示「股」。 */
function qyFlowVol(v) {
  try {
    if (typeof v !== 'number' || !isFinite(v)) return '0 股';
    var a = Math.abs(v);
    if (a >= 10000) return (Math.round(a / 1000) / 10) + ' 万股';
    return Math.round(a) + ' 股';
  } catch (e) { return '0 股'; }
}

/* ---------- qyFlowL3: 订单流判级 (L3) ----------
   [L3-JUDGE] 判级口径(买入侧):
     真(true)  : 主动买占比 >= 55% 且 大单净流入 > 0, 且非疑做量
     假(false) : 主动买 <= 45% 或 大单净流出, 即价格上涨但没有真实买盘支撑
     未判(null): 取不到逐笔 / 编码异常 / 全是竞价成交
   dir 参数: 'buy' 看是否真突破, 'sell' 看是否真出货
   返回 {lvl: true|false|null, tag, detail, stats} */
/* [L3-3LAYER] 对外口 qyFlowL3 现走三层加权 qyFlowL3x; 旧实现保留为 qyFlowL3_old 仅供对照。 */
function qyFlowL3(dir, stats) { return qyFlowL3x(dir, stats); }

function qyFlowL3_old(dir, stats) {
  try {
    if (!QY_FLOW_ON) return { lvl: null, tag: 'L3 未判', detail: '开关关闭', stats: null };
    if (!stats || stats.ok !== true) {
      return { lvl: null, tag: 'L3 未判', detail: (stats && stats.why) ? stats.why : '无数据', stats: stats || null };
    }
    var bp = stats.buyPct, bn = stats.bigNet;
    var isBuy = (dir !== 'sell');
    var lvl, detail;
    if (isBuy) {
      if (bp >= QY_FLOW_BUY_MIN_PCT && bn > 0 && !stats.fake) { lvl = true; detail = '主动买 ' + bp + '%, 大单净入 ' + qyFlowVol(bn); }
      else if (bp <= (100 - QY_FLOW_BUY_MIN_PCT) || bn < 0) { lvl = false; detail = '主动买 ' + bp + '%, 大单净' + (bn < 0 ? '出 ' + qyFlowVol(Math.abs(bn)) : '入 ' + qyFlowVol(bn)); }
      else { lvl = null; detail = '多空均衡无方向(' + bp + '%), 不判真伪'; }
    } else {
      if (bp <= (100 - QY_FLOW_BUY_MIN_PCT) && bn < 0) { lvl = true; detail = '主动买仅 ' + bp + '%, 大单净出 ' + qyFlowVol(Math.abs(bn)) + ', 出货成立'; }
      else if (bp >= QY_FLOW_BUY_MIN_PCT || bn > 0) { lvl = false; detail = '主动买 ' + bp + '%, 大单净入 ' + qyFlowVol(bn) + ', 未见出货'; }
      else { lvl = null; detail = '多空均衡无方向(' + bp + '%), 不判真伪'; }
    }
    if (stats.fake) detail += ' · 疑做量';
    return { lvl: lvl, tag: (lvl === true ? '真' : (lvl === false ? '假' : '未判')), detail: detail, stats: stats };
  } catch (e) { return { lvl: null, tag: 'L3 未判', detail: '判级异常:' + e.message, stats: null }; }
}

/* ---------- qyFlowText: 一行文字摘要, 供报告/决策行直接拼 ---------- */
function qyFlowText(r) {
  try {
    if (!r || r.lvl === null || r.lvl === undefined) return 'L3 未判' + (r && r.detail ? '(' + r.detail + ')' : '');
    return 'L3 ' + r.tag + ' · ' + r.detail;
  } catch (e) { return 'L3 未判'; }
}

/* ---------- qyFlowFetch: 自拉新浪逐笔(异步), 拿不到就返回 null-判级 ----------
   [L3-HTTP] 主文件自拉, 不依赖外部服务。任何异常一律降级为「L3 未判」, 不抛错、不拖死主流程。 */
async function qyFlowFetch(code, dateStr) {
  try {
    if (!QY_FLOW_ON) return { lvl: null, tag: 'L3 未判', detail: '开关关闭', stats: null };
    var ds = dateStr;
    if (!ds) { var d = new Date(); ds = d.getFullYear() + '-' + ('0'+(d.getMonth()+1)).slice(-2) + '-' + ('0'+d.getDate()).slice(-2); }
    /* [L3-EM] 优先东财逐笔: 无 2000 笔上限, 自带方向字段。
       东财失败且 QY_FLOW_FALLBACK_SINA 为真时回退新浪。 */
    if (QY_FLOW_EM_ON) {
      var sec = qyFlowSecidEM(code);
      if (sec) {
        var urlEM = 'https://push2.eastmoney.com/api/qt/stock/details/get?secid=' + sec
          + '&fields1=f1,f2,f3,f4&fields2=f51,f52,f53,f54,f55&pos=-' + QY_FLOW_EM_POS
          + '&ut=fa5fd1943c7b386f172d6893dbfba10b'
        var rEM = new Request(urlEM);
        rEM.timeoutInterval = QY_FLOW_TIMEOUT;
        rEM.headers = { 'User-Agent': UA, 'Referer': 'https://quote.eastmoney.com/' };
        var rawEM = null;
        try { rawEM = await rEM.loadString(); } catch (eEM) { rawEM = null; }
        if (rawEM) {
          var tkEM = qyFlowParseEM(rawEM);
          if (tkEM && tkEM.length) {
            var stE = flowStats3(tkEM);
            var rrE = qyFlowL3x('buy', stE);
            rrE.src = 'EM/' + tkEM.length + '笔';
            return rrE;
          }
        }
        /* [SINA-FULL] 东财失败/被限流/返回 0 笔 -> 不阻断, 直接落新浪 */
      }
    }
    /* ----- 旧新浪链路(仅作回退) ----- */
    var sym = qyFlowSecid(code);
    if (!sym) return { lvl: null, tag: 'L3 未判', detail: '该代码无逐笔接口(非沪深)', stats: null };
    var url = 'https://vip.stock.finance.sina.com.cn/quotes_service/view/CN_TransListV2.php?num=' + QY_FLOW_NUM + '&symbol=' + sym;
    var r = new Request(url);
    r.timeoutInterval = QY_FLOW_TIMEOUT;
    r.headers = { 'User-Agent': UA, 'Referer': 'https://finance.sina.com.cn/' };
    var txt = null;
    try { txt = await r.loadString(); } catch (e1) {
      return { lvl: null, tag: 'L3 未判', detail: '拉取失败:' + String((e1 && e1.message) || e1).slice(0, 40), stats: null };
    }
    var ck = qyFlowGBKDetect(txt);
    if (!ck.ok) return { lvl: null, tag: 'L3 未判', detail: ck.why, stats: null };
    var ticks = qyFlowParseSina(txt);
    if (!ticks.length) return { lvl: null, tag: 'L3 未判', detail: '返回 0 笔(非交易日或接口变更)', stats: null };
    var st = flowStats3(ticks);
    var rr = qyFlowL3x('buy', st);
    rr.src = 'SINA/' + ticks.length + '笔';
    return rr;
  } catch (e) {
    return { lvl: null, tag: 'L3 未判', detail: '异常:' + String(e.message || e).slice(0, 40), stats: null };
  }
}

/* ---------- qyFlowAsync: L3 异步门面 (带短缓 + 并发去重) ----------
   为何要这一层: qyFlowFetch 是 async, 而 qyPlanV05/scan_buys 是同步纯函数,
   不能在里面 await。故把「取数」与「算数」分开:
     取数 = qyFlowAsync(code) -> await 结果, 再作为 planSpec.flow 传入 qyPlanV05
     算数 = qyPlanV05 纯函数, 读 planSpec.flow 透传到 l3/l3Tag/l3Text
   缓存 60 秒: 同一只票一轮页面渲染会叫好几次, 没缓存会把新浪拉到限流;
   60 秒对于盘中足够新 (逐笔量级的结论不会在一分钟内反转)。
   任何异常不抛错, 一律返回「L3 未判」对象。 */
var _QY_FLOW_CACHE = {};
var _QY_FLOW_INFLY = {};
async function qyFlowAsync(code, dateStr) {
  try {
    var key = String(code) + '|' + (dateStr || '');
    var now = (new Date()).getTime();
    var c = _QY_FLOW_CACHE[key];
    if (c && (now - c.t) < 60000) return c.v;
    if (_QY_FLOW_INFLY[key]) return await _QY_FLOW_INFLY[key];
    var pr = (async function(){
      try { return await qyFlowFetch(code, dateStr); }
      catch (_e) { return { lvl: null, tag: 'L3 未判', detail: '异常:' + String(_e && _e.message || _e).slice(0, 30), stats: null }; }
    })();
    _QY_FLOW_INFLY[key] = pr;
    var v = await pr;
    delete _QY_FLOW_INFLY[key];
    _QY_FLOW_CACHE[key] = { t: now, v: v };
    return v;
  } catch (e) {
    return { lvl: null, tag: 'L3 未判', detail: '异常:' + String(e && e.message || e).slice(0, 30), stats: null };
  }
}

/* ---------- qyFVG: Fair Value Gap (三根K线公允价值缺口) 识别 ----------
   [FVG-CORE] 与 qyGapList 的区别: qyGapList 只看相邻两根(跳空缺口),
   FVG 看三根: 第 i-2 根的高 与 第 i 根的低 之间若有空隙, 该空隙即 FVG,
   中间那根(i-1)是「失衡K」—— 说明这波移动有价格区间未被交易过。
   向上的 FVG(看涨缺口): bars[i-2].h < bars[i].l, 区间 = [bars[i-2].h, bars[i].l]
   向下的 FVG(看跌缺口): bars[i-2].l > bars[i].h, 区间 = [bars[i].h, bars[i-2].l]
   部分回补(fillPct)不剔除, 全回补(fillPct>=1)才剔除 —— FVG 被填满就失效。
   返回 [{i, t, up, from, to, size, sizePct, fillPct, left, idx}] 按 i 升序 */
function qyFVG(bars, lookback) {
  try {
    if (!bars || bars.length < 3) return [];
    var n = bars.length;
    var lb = (lookback > 0 ? lookback : 120);
    var st = Math.max(2, n - lb);
    var out = [];
    for (var i = st; i < n; i++) {
      var a = bars[i - 2], m = bars[i - 1], c = bars[i];
      if (!a || !m || !c) continue;
      var ah = Number(a.h), al = Number(a.l), ch = Number(c.h), cl = Number(c.l);
      if (!(ah > 0) || !(al > 0) || !(ch > 0) || !(cl > 0)) continue;
      var up = false, from = 0, to = 0;
      if (ah < cl) { up = true; from = ah; to = cl; }
      else if (al > ch) { up = false; from = ch; to = al; }
      else continue;
      if (!(from > 0) || !(to > 0) || !(to > from)) continue;
      var size = to - from;
      /* [FVG-MIN] 空隙幅度须 >= 0.3%(按 from 计), 否则是碎档噪声, 不构成 FVG */
      if (size / from < 0.003) continue;
      /* [FVG-FILL] 回补进度: 只看后续价格侵入缺口区间的那一段, 取最深的一次。
         向上 FVG 区间 [from,to]: 价格从上方回落 -> 侵入深度 = to - max(low, from)
         向下 FVG 区间 [from,to]: 价格从下方反弹 -> 侵入深度 = min(high, to) - from
         注意 from 恒小于 to(构造时已保证), 不能混用上下沿 */
      var hit = 0;
      for (var j = i + 1; j < n; j++) {
        var bj = bars[j]; if (!bj) continue;
        var bh = Number(bj.h), bl2 = Number(bj.l);
        if (!(bh > 0) || !(bl2 > 0)) continue;
        var depth = 0;
        if (up) {
          if (bl2 < to) depth = to - Math.max(bl2, from);
        } else {
          if (bh > from) depth = Math.min(bh, to) - from;
        }
        if (depth > hit) hit = depth;
      }
      var fillPct = Math.max(0, Math.min(1, size > 0 ? hit / size : 0));
      out.push({
        i: i, t: (c.t || c.d || ''), up: up,
        from: Math.round(from * 1000) / 1000, to: Math.round(to * 1000) / 1000,
        size: Math.round(size * 1000) / 1000,
        sizePct: Math.round(size / from * 10000) / 100,
        fillPct: Math.round(fillPct * 1000) / 10,
        left: Math.round((1 - fillPct) * size * 1000) / 1000,
        idx: i
      });
    }
    return out;
  } catch (e) { return []; }
}

/* ---------- qyFVGAt: 现价落在哪个 FVG 内(支撑/压力定位) ----------
   [FVG-AT] 返回现价所在或最近的未填满 FVG: {zone:'in'|'below'|'above', up, from, to, ...}
   in    = 现价已在 FVG 区间内
   below = FVG 在现价下方(支撑)
   above = FVG 在现价上方(压力) */
function qyFVGAt(bars, price, lookback) {
  try {
    if (!(price > 0)) return null;
    var fl = qyFVG(bars, lookback);
    if (!fl || !fl.length) return null;
    var inZ = [], below = [], above = [];
    for (var i = 0; i < fl.length; i++) {
      var f = fl[i];
      if (f.fillPct >= 100) continue;
      if (price >= f.from && price <= f.to) inZ.push(f);
      else if (f.to < price) below.push(f);
      else if (f.from > price) above.push(f);
    }
    var pick = null, zone = '';
    if (inZ.length) { inZ.sort(function (x, y) { return y.i - x.i; }); pick = inZ[0]; zone = 'in'; }
    else if (below.length) { below.sort(function (x, y) { return y.to - x.to; }); pick = below[0]; zone = 'below'; }
    else if (above.length) { above.sort(function (x, y) { return x.from - y.from; }); pick = above[0]; zone = 'above'; }
    if (!pick) return null;
    return { zone: zone, up: pick.up, from: pick.from, to: pick.to, sizePct: pick.sizePct, fillPct: pick.fillPct, i: pick.i };
  } catch (e) { return null; }
}

/* ---------- qyGapList: 缺口候选源(P5 依赖, 本轮补齐) ----------
   扫描最近 lookback 根内未回补的缺口, 返回 [{i,t,up,from,to,size}]
   up=true 向上缺口(from=下沿=前一根h, to=上沿=当根l); up=false 向下缺口(from=上沿=前一根l, to=下沿=当根h)
   已回补(filled)的不返回 -- 缺口一旦被填就不再是关键位 */
function qyGapList(bars, lookback) {
  try {
    if (!bars || bars.length < 3) return [];
    var n = bars.length;
    var lb = (lookback > 0 ? lookback : 120);   /* [GAP-120] 用户口径: 缺口回溯改 120 日 */
    var st = Math.max(1, n - lb);
    var out = [];
    for (var i = st; i < n; i++) {
      var pv = bars[i - 1], cv = bars[i];
      if (!pv || !cv) continue;
      var ph = Number(pv.h), pl = Number(pv.l), cl = Number(cv.l), ch = Number(cv.h);
      if (!(ph > 0) || !(pl > 0) || !(cl > 0) || !(ch > 0)) continue;
      var up = false, from = 0, to = 0;
      if (cl > ph) { up = true; from = ph; to = cl; }
      else if (ch < pl) { up = false; from = pl; to = ch; }
      else continue;
      /* [GAP-MIN] 用户口径: 缺口幅度须 >= 0.5%(按 from 计), 否则不算缺口。
         0.5% 以下的一格价差在 A 股属于正常抖动, 统计上不构成支撑/压力。 */
      if (!(from > 0) || Math.abs(from - to) / from < 0.005) continue;
      var filled = false;
      for (var j = i + 1; j < n; j++) {
        var bj = bars[j]; if (!bj) continue;
        var bh = Number(bj.h), bl2 = Number(bj.l);
        if (!(bh > 0) || !(bl2 > 0)) continue;
        if (up ? (bl2 <= from) : (bh >= from)) { filled = true; break; }
      }
      if (filled) continue;
      out.push({ i: i, t: cv.t || '', up: up, from: from, to: to, size: Math.abs(from - to) });
    }
    return out;
  } catch (e) { return []; }
}

/* ---------- qyKeyLevel: 买入侧下方关键位 (ABCD 共振制) ---------- */
/* [ABCD-RES] 五类候选源 + 共振聚合:
   A 前低      base 3.0  (历史真实成交低点, 最硬)
   B 成交密集  base 2.0  (筹码堆叠区, 次硬)
   C 缺口      base 2.0  (跳空未回补, 有记忆性)
   D 统计分位  base 1.5  (仅在价格处于 250日 P25~P75 区间内才启用)
   E 整数关口  base 1.0  (单独不够格, 靠共振加分)
   共振规则: 落在 ±0.5ATR 内的候选归为一簇, 簇内类别数 n 时
   最终分 = 最高base + (n-1)*1.0 + near 修正;  最终分 < 2 淘汰;
   全部淘汰则返回 src:'真空' 明确告知调用方无可信关键位。 */
function qyKeyLevel(bars, zs, price, tiers, winOverride, dumpRaw) {
  try {
    if (!bars || bars.length < 5 || !(price > 0)) return null;
    var n = bars.length;
    var _A = atr(bars, 14) || price * 0.02;
    var atrPct = _A / price * 100;
    var _ms = qyMissStat(bars, Math.min(250, Math.max(60, (bars&&bars.length?bars.length:0)-1)));
    /* [STOP-WIN-OVERRIDE] 买点侧用 qyMissStat 的失守幅度当窗口(7.32%); 但止损位天然在窗口外
       (止损距现价 10.66%), 用同一窗口过滤会让 keep 恒为空、止损评分永远 0 分。
       故加第五参 winOverride: 传了就用它, 不传行为与旧版完全一致(向后兼容)。 */
    var winPct = (_ms && _ms.ok && _ms.winPct > 0) ? _ms.winPct : null;
    var _winUse = (winOverride > 0) ? winOverride : winPct;
    var _tol = _A * 0.5;   /* [ABCD-RES] 共振归簇容忍度 = 0.5ATR */
    var raw = [];

    /* ---- A 前低: 61 根窗口, 5点局部极值, 剔除地量根 ---- */
    var vAvg = qyVAvg(bars, 20, true);
    var st1 = Math.max(0, n - 61), bestLow = null;
    for (var i = st1; i < n - 1; i++) {
      var b = bars[i]; if (!b || !(b.l > 0)) continue;
      var isLow = true;
      for (var k = i - 2; k <= i + 2; k++) {
        if (k < st1 || k >= n - 1 || k === i) continue;
        if (bars[k] && bars[k].l > 0 && bars[k].l < b.l) { isLow = false; break; }
      }
      if (!isLow) continue;
      if (vAvg > 0 && Number(b.v) > 0 && Number(b.v) < vAvg * 0.5) continue;
      var scA = qyKeyScore(b.l, price, atrPct, true, _winUse);
      if (!scA) continue;
      /* [ABCD-BASE] _sc 只存纯 base(3), near 单独携带; 共振聚合时统一 + near 一次 */
      if (!bestLow || scA.near > (bestLow.near || 0)) bestLow = { key: b.l, cls: 'A', src: '前低', why: '前期显著低点 ' + b.l.toFixed(2), _sc: 3, near: scA.near, idx: i };
      if (dumpRaw) raw.push({ key: b.l, cls: 'A', src: '前低', why: '前期显著低点 ' + b.l.toFixed(2), _sc: 3, near: scA.near, idx: i });
    }
    if (bestLow && !dumpRaw) raw.push(bestLow);

    /* ---- B 成交密集区: 120 根窗口, 按 (h+l)/2 加权成交额分桶 ---- */
    var _binPct = Math.max(0.5, atrPct * 0.5);
    var _bStep = price * _binPct / 100;
    if (_bStep > 0) {
      var _bSeg = bars.slice(Math.max(0, n - 120));
      var _bMap = {};
      for (var bi = 0; bi < _bSeg.length; bi++) {
        var bb = _bSeg[bi]; if (!bb || !(bb.h > 0) || !(bb.l > 0)) continue;
        var tp = (bb.h + bb.l) / 2;
        var bk = Math.floor(tp / _bStep);
        if (!_bMap[bk]) _bMap[bk] = { amt: 0, cnt: 0, sum: 0, last: 0 };
        _bMap[bk].amt += tp * (Number(bb.v) || 1); _bMap[bk].cnt++; _bMap[bk].sum += tp;
        _bMap[bk].last = Math.max(0, n - 120) + bi;   /* [QF] 桶内最后一根真实下标 */
      }
      var _bBelow = [], _bTot = 0;
      for (var bkey in _bMap) {
        if (!_bMap.hasOwnProperty(bkey)) continue;
        var bo = _bMap[bkey]; var bcen = bo.sum / bo.cnt;
        _bTot += bo.amt;
        if (bcen < price) _bBelow.push({ cen: bcen, amt: bo.amt, cnt: bo.cnt, last: bo.last });
      }
      _bBelow.sort(function (x, y) { return y.amt - x.amt; });
      if (_bBelow.length && _bTot > 0) {
        var b0 = _bBelow[0];
        raw.push({ key: b0.cen, cls: 'B', src: '密集区', why: '成交密集区 ' + b0.cen.toFixed(2) + ' (占额 ' + (b0.amt / _bTot * 100).toFixed(1) + '%)', _sc: 2, idx: b0.last });
      }
    }

    /* ---- C 缺口: [GAP-120] 回溯 120 日, 取未回补的向下缺口 ---- */
    if (typeof qyGapList === 'function') {
      var gl = qyGapList(bars, 120) || [];
      for (var gi = 0; gi < gl.length; gi++) {
        var g = gl[gi];
        if (!g || g.up || !(g.from > 0)) continue;
        raw.push({ key: g.from, cls: 'C', src: '缺口', why: '向下缺口下沿 ' + g.from.toFixed(2), _sc: 2, idx: g.i });
      }
    }

    /* ---- D 统计分位: [ABCD-D-GATE] 仅在价格处于 250日 P25~P75 内启用 ---- */
    var _dOn = false, _dP25 = 0, _dP75 = 0;
    var _dCl = [];
    for (var di = Math.max(0, n - 250); di < n; di++) { if (bars[di] && bars[di].c > 0) _dCl.push(bars[di].c); }
    if (_dCl.length >= 60) {
      _dCl.sort(function (x, y) { return x - y; });
      var _dq = function (p) { return _dCl[Math.min(_dCl.length - 1, Math.floor(p * _dCl.length))]; };
      _dP25 = _dq(0.25); _dP75 = _dq(0.75);
      if (price >= _dP25 - _tol && price <= _dP75 + _tol) {
        _dOn = true;
        var _dP10 = _dq(0.10), _dP20 = _dq(0.20);
        if (_dP10 > 0 && _dP10 < price) raw.push({ key: _dP10, cls: 'D', src: '分位', why: '统计分位 P10 ' + _dP10.toFixed(2), _sc: 1.5 });
        if (_dP20 > 0 && _dP20 < price) raw.push({ key: _dP20, cls: 'D', src: '分位', why: '统计分位 P20 ' + _dP20.toFixed(2), _sc: 1.5 });
      }
    }

    /* ---- E 整数关口 ---- */
    var step = qyRoundStep(price);
    var rk = Math.floor(price / step) * step;
    if (rk > 0 && rk < price) raw.push({ key: rk, cls: 'E', src: '整数', why: '下方整数关口 ' + rk.toFixed(2), _sc: 1 });

    /* ---- T 档位买点: [TIER-MERGE] 启运档位(scan_buys 三档) 作为第六类候选参与共振打分.
       来源: 调用方传入 tiers=[{trig,stop,name}], 不传时完全不影响原有 ABCD 行为(向后兼容).
       打分口径: base 2.0 (结构位, 与 B 成交密集同档); 落在 ±0.5ATR 内即与 A/C/D/E 自然共振,
       共振后 fscore = 最高base + (n-1)*1.0 + near, 与其它类别完全同一套公式, 不再另开一套. */
    if (tiers && tiers.length) {
      for (var tj = 0; tj < tiers.length; tj++) {
        var tz = tiers[tj];
        if (!tz || !(tz.trig > 0)) continue;
        if (!(tz.trig < price)) continue;   /* 只取现价下方的档位做支撑 */
        raw.push({ key: tz.trig, cls: 'T', src: '档位', _sc: 2, idx: -1,
                   why: ('档位买点 ' + tz.trig.toFixed(2) + (tz.name ? (' (' + tz.name + ')') : '')) });
      }
    }

    /* ---- 统一过 qyKeyScore: 超窗宽 / 方向不符一律剔除 ---- */
    var keep = [];
    for (var ri = 0; ri < raw.length; ri++) {
      var rr = raw[ri];
      var scx = qyKeyScore(rr.key, price, atrPct, true, _winUse);
      if (!scx) continue;
      rr.near = scx.near; rr.gapPct = scx.gapPct;
      /* [QFACTOR-WIRE] 每个候选单独算一次质量因子; idx<0 表示无真实K线位置(如档位), q 退回中性 0.5 */
      var _qo = qyQuality({ bars: bars, key: rr.key, idx: (rr.idx !== undefined ? rr.idx : -1), sideDown: true, atrV: _A, tol: _tol, kinds: [rr.cls] });
      rr.q = (_qo && _qo.q !== undefined) ? _qo.q : 0.5;
      rr.qd = _qo || null;
      keep.push(rr);
    }
    /* [RAW-DUMP] 止损评分需要「整条价格带上各类结构的分布」, 而本函数是为【挑一个最优买点位】设计的:
       A类只留 near 最高的一根前低、B类只留最密的一个桶, 会把 4.44 这类位整个吃掉。
       故把过窗口后的全量 raw 也返回(rawAll), 供 qyStopScore 打分用。 */
    var _rawKeep = keep.map(function(m){ return { key: m.key, cls: m.cls, src: m.src, _sc: m._sc, near: (m.near||0), gapPct: (m.gapPct||0), q: (m.q!==undefined?m.q:0.5) }; });
    if (!keep.length) return { key: 0, src: '真空', why: '附近无任何类别生成候选', score: 0, gapPct: 0, kinds: [], members: [], cands: [], rawAll: _rawKeep, dOn: _dOn };

    /* ---- 共振聚合: 价格升序后单链归簇 (相邻距 <= 0.5ATR 归同簇) ---- */
    keep.sort(function (x, y) { return x.key - y.key; });
    var cls = [];
    for (var ci = 0; ci < keep.length; ci++) {
      var lastC = cls[cls.length - 1];
      if (lastC && (keep[ci].key - lastC[lastC.length - 1].key) <= _tol) lastC.push(keep[ci]);
      else cls.push([keep[ci]]);
    }

    var picked = [];
    for (var cj = 0; cj < cls.length; cj++) {
      var grp = cls[cj];
      var seen = {}, kinds = [], maxB = 0, rep = null;
      for (var gj = 0; gj < grp.length; gj++) {
        var it = grp[gj];
        if (!seen[it.cls]) { seen[it.cls] = 1; kinds.push(it.cls); }
        var bs = (it._sc || 0);
        if (bs > maxB) { maxB = bs; rep = it; }
        else if (bs === maxB && rep) {
          /* [ABCD-BASE] base 相同: 先比 near(更大更优), 再比距现价(更近更优) */
          var _nIt = it.near || 0, _nRp = rep.near || 0;
          if (_nIt > _nRp || (_nIt === _nRp && Math.abs(it.key - price) < Math.abs(rep.key - price))) rep = it;
        }
      }
      if (!rep) continue;
      var kindN = kinds.length;
      var fscore = maxB + (kindN - 1) * 1.0 + (rep.near || 0);
      if (fscore < 2) continue;   /* [ABCD-RES] 2 分门槛 */
      var tag = kinds.slice(0).sort().join('+');
      /* [QFACTOR-WIRE] 簇质量: 按代表位重算一次(带上整个簇的类别列表, 供 Q4 共振质量),
         并与成员 q 取均值 —— 两路等权, 避免 Q4 只看到单一 cls。 */
      var _qg = qyQuality({ bars: bars, key: rep.key, idx: (rep.idx !== undefined ? rep.idx : -1), sideDown: true, atrV: _A, tol: _tol, kinds: kinds });
      var _qs = 0, _qc = 0;
      for (var _qi = 0; _qi < grp.length; _qi++) { if (grp[_qi].q !== undefined) { _qs += grp[_qi].q; _qc++; } }
      var _qMem = _qc ? (_qs / _qc) : 0.5;
      var qAgg = Math.round((((_qg && _qg.q !== undefined ? _qg.q : 0.5) + _qMem) / 2) * 1000) / 1000;
      /* [QFACTOR-SORT] 等权融合: scoreQ = score * (1 + q)。
         用乘法而非加法, 是为了让 q 对高分位的绝对影响更大(结构越硬, 质量越值钱),
         同时 q=0 时不至于把整簇清空(仍保留 1 倍分)。 */
      var scoreQ = Math.round(fscore * (1 + qAgg) * 1000) / 1000;
      picked.push({
        key: rep.key,
        src: (kindN > 1 ? ('共振 ' + tag) : rep.src),
        why: (kindN > 1 ? ('共振簇[' + tag + '] ' + grp.length + ' 个候选收敛于 ' + rep.key.toFixed(2)) : rep.why),
        score: fscore,
        q: qAgg,
        scoreQ: scoreQ,
        qd: _qg || null,
        gapPct: rep.gapPct,
        kinds: kinds.slice(0),
        members: grp.map(function (m) { return { cls: m.cls, key: m.key }; })
      });
    }

    if (!picked.length) return { key: 0, src: '真空', why: '候选均未达 2 分门槛', score: 0, gapPct: 0, kinds: [], members: [], cands: keep, rawAll: _rawKeep, dOn: _dOn };

    /* [QFACTOR-SORT] 先按 scoreQ(含质量) 排, scoreQ 相同再回退纯 score */
    picked.sort(function (x, y) { return (y.scoreQ - x.scoreQ) || (y.score - x.score); });
    var top = picked[0];
    return { key: top.key, src: top.src, why: top.why, score: top.score, q: top.q, scoreQ: top.scoreQ, qd: top.qd, gapPct: top.gapPct, kinds: (top.kinds || []).slice(0), members: (top.members || []).slice(0), cands: picked, rawAll: _rawKeep, dOn: _dOn };
  } catch (e) { return null; }
}


/* ---------- qyStopScore: 止损位的类别共振评分 [STOP-ABCD] --------- */
/* 口径: 止损价本身不是新建候选, 而是问「这条止损线附近有多少类结构聚集」。
   输入 cands = qyKeyLevel(...).cands 或 qyKeyLevelSell(...).cands (已过 qyKeyScore 的 keep 全集),
   输入 stop = 待评分的止损价, tol = 归簇容差(与 ABCD 同为 0.5ATR)。
   规则与买卖两侧同一套: 落进 stop±tol 的候选归为一簇, 类别数 n,
   分值 = 最高base + (n-1)*1.0 + near修正, 只报不淘汰(止损不能因分数低就不设)。 */
function qyStopScore(cands, stop, tol) {
  try {
    if (!(stop > 0)) return { score: 0, kinds: [], kindN: 0, n: 0, tag: "", src: "无", near: 0 };
    var t = (tol > 0 ? tol : stop * 0.005);
    var hit = [], seen = {}, kinds = [], maxB = 0, rep = null, bestNear = 0;
    if (cands && cands.length) {
      for (var i = 0; i < cands.length; i++) {
        var it = cands[i];
        if (!it || !(it.key > 0)) continue;
        if (Math.abs(it.key - stop) > t) continue;
        hit.push(it);
        /* [STOP-ABCD] 兼容两种候选形状: 原始 keep 项有 cls; picked 聚合项有 kinds[] */
        if (it.kinds && it.kinds.length) {
          for (var _kk = 0; _kk < it.kinds.length; _kk++) {
            var _kc = it.kinds[_kk];
            if (_kc && !seen[_kc]) { seen[_kc] = 1; kinds.push(_kc); }
          }
        } else if (it.cls) {
          if (!seen[it.cls]) { seen[it.cls] = 1; kinds.push(it.cls); }
        }
        var bs = (it._sc !== undefined && it._sc !== null) ? it._sc : (it.score || 0);   /* [STOP-ABCD] picked 聚合项只有 score */
        if (bs > maxB) { maxB = bs; rep = it; }
        var nr = (it.near || 0);
        if (nr > bestNear) bestNear = nr;
      }
    }
    var kindN = kinds.length;
    var fscore = (kindN > 0) ? (maxB + (kindN - 1) * 1.0 + bestNear) : 0;
    var tag = kinds.slice(0).sort().join("+");
    return {
      score: Math.round(fscore * 1000) / 1000,
      kinds: kinds.slice(0),
      kindN: kindN,
      n: hit.length,
      tag: tag,
      src: (kindN > 1 ? ("共振 " + tag) : (kindN === 1 ? (rep ? rep.src : "单类") : "无")),
      near: Math.round(bestNear * 1000) / 1000,
      members: hit.map(function (m) { return { cls: m.cls, key: m.key }; })
    };
  } catch (e) { return { score: 0, kinds: [], kindN: 0, n: 0, tag: "", src: "异常", near: 0 }; }
}
/* ---------- qyConfirmBuy: 买入侧裸K到位验真(只认收盘, 单根) ---------- */
function qyConfirmBuy(bars, key) {
  try {
    if (!bars || bars.length < 1 || !(key > 0)) return { ok: false, note: '无数据' };
    var b = bars[bars.length - 1];
    if (!b) return { ok: false, note: '无数据' };
    var o = Number(b.o), c = Number(b.c), h = Number(b.h), l = Number(b.l);
    if (!(c > 0) || !(o > 0)) return { ok: false, note: 'K线无效' };
    var body = Math.abs(c - o);
    var lower = Math.min(o, c) - l;
    var touch = (l <= key);
    var back = (c > key);
    var longLow = (body > 0 ? lower >= body : lower > 0);
    var ok = (touch && back && longLow);
    var note = ok ? '收盘收回上方且下影不短于实体, 到位成立'
                  : (!touch ? '未触及关键位' : (!back ? '收盘仍在关键位下方(未收回)' : '下影短于实体, 虚破'));
    return { ok: ok, close: c, lower: lower, body: body, key: key, touch: touch, back: back, note: note };
  } catch (e) { return { ok: false, note: '验真异常' }; }
}

/* ---------- qyPosGrade: 位置效应评分(因子#6, 三分互斥口径) ---------- */
/* [POS-6] 依据 因子04_位置效应_结论.md 实装. 全样本 D n=57906 R=0.3096 / I n=25878 R=0.2371 /
   U n=83186 R=0.1500; 低幅区 D-U=0.1379 (7.0倍CI) 成立, 是首个在低波动区仍有效的规则.
   口径: POC 桶从 bars 内部按 L1.zone 同口径重算(窗口末20根, bins=10), 绝不读 _vp.json 的 rp
   (rp 是桶距, 越界率 84.3%). 三分: 价在 zTop 上方=U(不利) / 在 zBot 下方=D(有利) / 桶内=I(中性).
   注意: priceAbove/priceBelow 用严格不等号, 恰在边界落入桶内, 与三分口径 先be再inZ再ab 一致. */
function qyPosGrade(bars) {
  try {
    if (!bars || bars.length < 5) return { grade: "NA", mult: 1, note: "数据不足" };
    var n = bars.length;
    var seg = bars.slice(Math.max(0, n - 20));
    if (seg.length < 5) return { grade: "NA", mult: 1, note: "窗口不足" };
    var _hi = -Infinity, _lo = Infinity, _i, _b2;
    for (_i = 0; _i < seg.length; _i++) {
      _b2 = seg[_i];
      var _h2 = Number(_b2.h), _l2 = Number(_b2.l);
      if (!isFinite(_h2) || !isFinite(_l2)) continue;
      if (_h2 > _hi) _hi = _h2;
      if (_l2 < _lo) _lo = _l2;
    }
    if (!isFinite(_hi) || !isFinite(_lo) || _hi <= _lo) return { grade: "NA", mult: 1, note: "区间无效" };
    var BINS = 10;
    var step = (_hi - _lo) / BINS;
    if (!(step > 0)) return { grade: "NA", mult: 1, note: "步长无效" };
    var bucket = [0,0,0,0,0,0,0,0,0,0];
    for (_i = 0; _i < seg.length; _i++) {
      _b2 = seg[_i];
      var _hh = Number(_b2.h), _ll = Number(_b2.l), _cc = Number(_b2.c), _vv = Number(_b2.v);
      if (!isFinite(_hh) || !isFinite(_ll) || !isFinite(_cc)) continue;
      if (!isFinite(_vv) || _vv < 0) _vv = 0;
      var _mid = (_hh + _ll + _cc) / 3;
      var _bi = Math.floor((_mid - _lo) / step);
      if (_bi < 0) _bi = 0;
      if (_bi > BINS - 1) _bi = BINS - 1;
      bucket[_bi] += _vv;
    }
    var bestV = -1, bestI = 0;
    for (_i = 0; _i < BINS; _i++) { if (bucket[_i] > bestV) { bestV = bucket[_i]; bestI = _i; } }
    var zTop = _lo + step * (bestI + 1);
    var zBot = _lo + step * bestI;
    var last = bars[n - 1];
    var px = Number(last.c);
    if (!(px > 0)) px = Number(last.h) || 0;
    if (!(px > 0)) return { grade: "NA", mult: 1, note: "价格无效" };
    var grade, mult, note;
    if (px > zTop) { grade = "U"; mult = 0.85; note = "价在密集区上方(追高区), 历史 R=0.1500"; }
    else if (px < zBot) { grade = "D"; mult = 1.30; note = "价在密集区下方(低位区), 历史 R=0.3096"; }
    else { grade = "I"; mult = 1.00; note = "价在密集区内(中性区), 历史 R=0.2371"; }
    return { grade: grade, mult: mult, note: note,
             zTop: Math.round(zTop * 100) / 100, zBot: Math.round(zBot * 100) / 100,
             price: Math.round(px * 100) / 100 };
  } catch (e) { return { grade: "NA", mult: 1, note: "位置评分异常" }; }
}
/* ---------- qyKeyLevelSell: 卖出侧上方压力位(ABCD 共振制, 镜像) ---------- */
/* [ABCD-RES] 与买入侧镜像: A 前高 base3 / B 密集区 base2 / C 缺口 base2 /
   D 统计分位 base1.5 (同样仅价格在 250日 P25~P75 内启用) / E 整数关口 base1。
   共振归簇与 2 分门槛、真空区输出与买入侧保持一致。 */
function qyKeyLevelSell(bars, zs, price, isUp, tiers) {
  try {
    if (!bars || bars.length < 5 || !(price > 0)) return null;
    var n = bars.length;
    var _A = atr(bars, 14) || price * 0.02;
    var atrPct = _A / price * 100;
    var _ms = qyMissStat(bars, Math.min(250, Math.max(60, (bars&&bars.length?bars.length:0)-1)));
    var winPct = (_ms && _ms.ok && _ms.winPct > 0) ? _ms.winPct : null;
    var _tol = _A * 0.5;
    var raw = [];

    /* ---- A 前高: 121 根窗口, 5点局部极值 ---- */
    var vAvg = qyVAvg(bars, 20, true);
    var st1 = Math.max(0, n - 121), bestHigh = null;
    for (var i = st1; i < n - 1; i++) {
      var b = bars[i]; if (!b || !(b.h > 0)) continue;
      var isHigh = true;
      for (var k = i - 2; k <= i + 2; k++) {
        if (k < st1 || k >= n - 1 || k === i) continue;
        if (bars[k] && bars[k].h > 0 && bars[k].h > b.h) { isHigh = false; break; }
      }
      if (!isHigh) continue;
      var scA = qyKeyScore(b.h, price, atrPct, false, winPct);
      if (!scA) continue;
      /* [ABCD-BASE] _sc 只存纯 base(3), near 单独携带; 共振聚合时统一 + near 一次 */
      if (!bestHigh || scA.near > (bestHigh.near || 0)) bestHigh = { key: b.h, cls: 'A', src: '前高', why: '前期显著高点 ' + b.h.toFixed(2), _sc: 3, near: scA.near, idx: i };
    }
    if (bestHigh) raw.push(bestHigh);

    /* ---- B 成交密集区(上方) ---- */
    var _binPct = Math.max(0.5, atrPct * 0.5);
    var _bStep = price * _binPct / 100;
    if (_bStep > 0) {
      var _bSeg = bars.slice(Math.max(0, n - 120));
      var _bMap = {};
      for (var bi = 0; bi < _bSeg.length; bi++) {
        var bb = _bSeg[bi]; if (!bb || !(bb.h > 0) || !(bb.l > 0)) continue;
        var tp = (bb.h + bb.l) / 2;
        var bk = Math.floor(tp / _bStep);
        if (!_bMap[bk]) _bMap[bk] = { amt: 0, cnt: 0, sum: 0 };
        _bMap[bk].amt += tp * (Number(bb.v) || 1); _bMap[bk].cnt++; _bMap[bk].sum += tp;
        _bMap[bk].last = Math.max(0, n - 120) + bi;
      }
      var _bAbove = [], _bTot = 0;
      for (var bkey in _bMap) {
        if (!_bMap.hasOwnProperty(bkey)) continue;
        var bo = _bMap[bkey]; var bcen = bo.sum / bo.cnt;
        _bTot += bo.amt;
        if (bcen > price) _bAbove.push({ cen: bcen, amt: bo.amt, cnt: bo.cnt, last: (bo.last || 0) });
      }
      _bAbove.sort(function (x, y) { return y.amt - x.amt; });
      if (_bAbove.length && _bTot > 0) {
        var b0 = _bAbove[0];
        raw.push({ key: b0.cen, cls: 'B', src: '密集区', why: '上方成交密集区 ' + b0.cen.toFixed(2) + ' (占额 ' + (b0.amt / _bTot * 100).toFixed(1) + '%)', _sc: 2, idx: (b0.last || -1) });
      }
    }

    /* ---- C 缺口: [GAP-120] 回溯 120 日, 取未回补的向上缺口 ---- */
    if (typeof qyGapList === 'function') {
      var gl = qyGapList(bars, 120) || [];
      for (var gi = 0; gi < gl.length; gi++) {
        var g = gl[gi];
        if (!g || !g.up || !(g.from > 0)) continue;
        raw.push({ key: g.from, cls: 'C', src: '缺口', why: '向上缺口下沿 ' + g.from.toFixed(2), _sc: 2, idx: (g.i !== undefined ? g.i : -1) });
      }
    }

    /* ---- D 统计分位: [ABCD-D-GATE] 仅在价格处于 250日 P25~P75 内启用 ---- */
    var _dOn = false, _dP25 = 0, _dP75 = 0;
    var _dCl = [];
    for (var di = Math.max(0, n - 250); di < n; di++) { if (bars[di] && bars[di].c > 0) _dCl.push(bars[di].c); }
    if (_dCl.length >= 60) {
      _dCl.sort(function (x, y) { return x - y; });
      var _dq = function (p) { return _dCl[Math.min(_dCl.length - 1, Math.floor(p * _dCl.length))]; };
      _dP25 = _dq(0.25); _dP75 = _dq(0.75);
      if (price >= _dP25 - _tol && price <= _dP75 + _tol) {
        _dOn = true;
        var _dP80 = _dq(0.80), _dP90 = _dq(0.90);
        if (_dP80 > 0 && _dP80 > price) raw.push({ key: _dP80, cls: 'D', src: '分位', why: '统计分位 P80 ' + _dP80.toFixed(2), _sc: 1.5 });
        if (_dP90 > 0 && _dP90 > price) raw.push({ key: _dP90, cls: 'D', src: '分位', why: '统计分位 P90 ' + _dP90.toFixed(2), _sc: 1.5 });
      }
    }

    /* ---- E 整数关口(向上) ---- */
    /* ---- T 档位: [TIER-ABCD] 档位买点作为结构位候选(仅取现价上方者作压力) ---- */
    if (tiers && tiers.length) {
      for (var tzi = 0; tzi < tiers.length; tzi++) {
        var tz = tiers[tzi];
        if (!tz || !(tz.trig > 0) || !(tz.trig > price)) continue;
        raw.push({ key: tz.trig, cls: "T", src: "档位", why: "档位压力 " + tz.trig.toFixed(2) + (tz.name ? (" (" + tz.name + ")") : ""), _sc: 2, idx: -1 });
      }
    }
    var step = qyRoundStep(price);
    var rk = Math.ceil(price / step) * step;
    if (rk > 0 && rk > price) raw.push({ key: rk, cls: 'E', src: '整数', why: '上方整数关口 ' + rk.toFixed(2), _sc: 1 });

    /* ---- 统一过 qyKeyScore ---- */
    var keep = [];
    for (var ri = 0; ri < raw.length; ri++) {
      var rr = raw[ri];
      var scx = qyKeyScore(rr.key, price, atrPct, false, winPct);
      if (!scx) continue;
      rr.near = scx.near; rr.gapPct = scx.gapPct;
      /* [QFACTOR-WIRE] 卖侧镜像: sideDown=false 表示这是压力位, 收在 key 下方才算守住 */
      var _qo = qyQuality({ bars: bars, key: rr.key, idx: (rr.idx !== undefined ? rr.idx : -1), sideDown: false, atrV: _A, tol: _tol, kinds: [rr.cls] });
      rr.q = (_qo && _qo.q !== undefined) ? _qo.q : 0.5;
      rr.qd = _qo || null;
      keep.push(rr);
    }
    if (!keep.length) return { key: 0, src: '真空', why: '附近无任何类别生成候选', score: 0, gapPct: 0, kinds: [], members: [], cands: [], dOn: _dOn };

    /* ---- 共振聚合 ---- */
    keep.sort(function (x, y) { return x.key - y.key; });
    var cls = [];
    for (var ci = 0; ci < keep.length; ci++) {
      var lastC = cls[cls.length - 1];
      if (lastC && (keep[ci].key - lastC[lastC.length - 1].key) <= _tol) lastC.push(keep[ci]);
      else cls.push([keep[ci]]);
    }

    var picked = [];
    for (var cj = 0; cj < cls.length; cj++) {
      var grp = cls[cj];
      var seen = {}, kinds = [], maxB = 0, rep = null;
      for (var gj = 0; gj < grp.length; gj++) {
        var it = grp[gj];
        if (!seen[it.cls]) { seen[it.cls] = 1; kinds.push(it.cls); }
        var bs = (it._sc || 0);
        if (bs > maxB) { maxB = bs; rep = it; }
        else if (bs === maxB && rep) {
          /* [ABCD-BASE] base 相同: 先比 near(更大更优), 再比距现价(更近更优) */
          var _nIt = it.near || 0, _nRp = rep.near || 0;
          if (_nIt > _nRp || (_nIt === _nRp && Math.abs(it.key - price) < Math.abs(rep.key - price))) rep = it;
        }
      }
      if (!rep) continue;
      var kindN = kinds.length;
      var fscore = maxB + (kindN - 1) * 1.0 + (rep.near || 0);
      if (fscore < 2) continue;
      var tag = kinds.slice(0).sort().join('+');
      var _qg = qyQuality({ bars: bars, key: rep.key, idx: (rep.idx !== undefined ? rep.idx : -1), sideDown: false, atrV: _A, tol: _tol, kinds: kinds });
      var _qs = 0, _qc = 0;
      for (var _qi = 0; _qi < grp.length; _qi++) { if (grp[_qi].q !== undefined) { _qs += grp[_qi].q; _qc++; } }
      var _qMem = _qc ? (_qs / _qc) : 0.5;
      var qAgg = Math.round((((_qg && _qg.q !== undefined ? _qg.q : 0.5) + _qMem) / 2) * 1000) / 1000;
      var scoreQ = Math.round(fscore * (1 + qAgg) * 1000) / 1000;
      picked.push({
        key: rep.key,
        src: (kindN > 1 ? ('共振 ' + tag) : rep.src),
        why: (kindN > 1 ? ('共振簇[' + tag + '] ' + grp.length + ' 个候选收敛于 ' + rep.key.toFixed(2)) : rep.why),
        score: fscore,
        q: qAgg,
        scoreQ: scoreQ,
        qd: _qg || null,
        gapPct: rep.gapPct,
        kinds: kinds.slice(0),
        members: grp.map(function (m) { return { cls: m.cls, key: m.key }; })
      });
    }

    if (!picked.length) return { key: 0, src: '真空', why: '候选均未达 2 分门槛', score: 0, gapPct: 0, kinds: [], members: [], cands: keep, dOn: _dOn };

    picked.sort(function (x, y) { return (y.scoreQ - x.scoreQ) || (y.score - x.score); });
    var top = picked[0];
    return { key: top.key, src: top.src, why: top.why, score: top.score, q: top.q, scoreQ: top.scoreQ, qd: top.qd, gapPct: top.gapPct, kinds: (top.kinds || []).slice(0), members: (top.members || []).slice(0), cands: picked, dOn: _dOn };
  } catch (e) { return null; }
}

/* ---------- qyConfirmSell: 卖出侧裸K到位验真(只认收盘, 单根) ---------- */
function qyConfirmSell(bars, key) {
  try {
    if (!bars || bars.length < 1 || !(key > 0)) return { ok: false, note: '无数据' };
    var b = bars[bars.length - 1];
    if (!b) return { ok: false, note: '无数据' };
    var o = Number(b.o), c = Number(b.c), h = Number(b.h);
    if (!(c > 0) || !(o > 0)) return { ok: false, note: 'K线无效' };
    var body = Math.abs(c - o);
    var upper = h - Math.max(o, c);
    var touch = (h >= key);
    var back = (c < key);
    var longUp = (body > 0 ? upper >= body : upper > 0);
    var ok = (touch && back && longUp);
    var note = ok ? '触及压力后收盘回落且上影不短于实体, 到位成立'
                  : (!touch ? '未触及压力位' : (!back ? '收盘仍在压力位上方' : '上影短于实体, 假突破'));
    return { ok: ok, close: c, upper: upper, body: body, key: key, touch: touch, back: back, note: note };
  } catch (e) { return { ok: false, note: '验真异常' }; }
}

/* ---------- qyStopOf: 买点结构止损 ---------- */
function qyStopOf(b, plan, bars) {
  try {
    if (b && Number(b.stop) > 0) return Number(b.stop);
    if (plan && Number(plan.stop) > 0) return Number(plan.stop);
    if (plan && Number(plan.struct) > 0) return Number(plan.struct);
    if (plan && Number(plan.low20) > 0) return Number(plan.low20);
    return null;
  } catch (e) { return null; }
}

/* [P20-FIX] 此处原为 qyRankV6 的文档注释(五关: ①qy_size ok 且 shares>0 的 4% 硬门槛
   ②状态可做 ③distPct 降序 ④rr 降序 ⑤编号升序; 返回 { best, decision, watch })。
   qyRankV6 整块已删除(见本文件 [A2] 风险额/唯一动作/持仓三块说明处), 该注释与代码不再对应, 改写为现状说明:
   当前决策层由 qyPlanV05(风险层, 2% 风险反推股数) 与 ACCT.gate(敞口层) 两段承担;
   唯一动作选择落在 ACCT.applyToBuys(按 rr 降序取最优档, 不淘汰其余档, 只回填 blocked)。
   排序原则保留历史口径: 严格字典序比较, 不做加权混算。 */

function _qyRound(v) {
  var n = Number(v);
  if (!(n > 0)) return "0";
  return String(Math.round(n));
}
function _qyP2(v) {
  if (v <= 0) return "0.00";
  return (v * 100).toFixed(2);
}

// ===== report layer: verbatim port of huansu.py print format =====
/* var CORE = (typeof module !== "undefined") ? require("./core.js") : null; */
/* var DEC = (typeof module !== "undefined") ? require("./dec.js") : null; */
/* var DATA = (typeof module !== "undefined") ? require("./data.js") : null; */

// Python "%.Nf" rounding: exact decimal expansion of the IEEE754 double, then round-half-even.
// (avoid float multiplication like av*10^d, which injects new error and flips x.xx5 cases)
function fx(x, d) {
  if (x === null || x === undefined) return "-";
  if (d === undefined) d = 2;
  var v = Number(x);
  if (!isFinite(v)) return String(x);
  var neg = v < 0;
  var s = Math.abs(v).toFixed(20);
  var dot = s.indexOf('.');
  if (dot < 0) { dot = s.length; s = s + '.'; }
  var intPart = s.slice(0, dot);
  var fracAll = s.slice(dot + 1);
  // strip trailing zeros of the 20-digit expansion
  var fr = fracAll;
  while (fr.length > 0 && fr.charAt(fr.length - 1) === '0') fr = fr.slice(0, -1);
  if (fr.length <= d) {
    var fp0 = fr; while (fp0.length < d) fp0 += '0';
    var o0 = d > 0 ? (intPart + '.' + fp0) : intPart;
    return (neg && Number(o0) !== 0 ? '-' : '') + o0;
  }
  var keep = fr.slice(0, d);
  var rest = fr.slice(d);
  var firstDigit = rest.charCodeAt(0) - 48;
  var restNonZero = false;
  for (var k = 1; k < rest.length; k++) { if (rest.charAt(k) !== '0') { restNonZero = true; break; } }
  var bump = false;
  if (firstDigit > 5) bump = true;
  else if (firstDigit === 5) {
    if (restNonZero) bump = true;
    else {
      var lastDigit = keep.length ? (keep.charCodeAt(keep.length - 1) - 48)
                                 : (intPart.charCodeAt(intPart.length - 1) - 48);
      bump = (lastDigit % 2 === 1);
    }
  }
  var digits = (intPart + keep).split('');
  if (bump) {
    var i = digits.length - 1;
    while (i >= 0) {
      var dv = digits[i].charCodeAt(0) - 48;
      dv++;
      if (dv === 10) { digits[i] = '0'; i--; }
      else { digits[i] = String(dv); break; }
    }
    if (i < 0) digits.unshift('1');
  }
  var str = digits.join('');
  var ip = str.slice(0, str.length - d);
  var fp = d > 0 ? str.slice(str.length - d) : '';
  var out = d > 0 ? (ip + '.' + fp) : ip;
  return (neg && Number(out) !== 0 ? '-' : '') + out;
}
// Python "%-Ns" left pad
function lpad(s, n) {
  s = String(s);
  while (s.length < n) s += " ";
  return s;
}
// Python "%Ns" right pad
function rpad(s, n) {
  s = String(s);
  while (s.length < n) s = " " + s;
  return s;
}

// ===== p6_position.js 持仓层: 存储 / 输入 / T+1 / 浮盈 / 保本位 =====
const POS_FILE = "huansu_pos.json";
function posPath() { const fm = FileManager.local(); return fm.joinPath(fm.documentsDirectory(), POS_FILE); }
// 空持仓模板; code 必填, 否则多股票之间没法分账
/* [P15a] 新增 stop 字段: 买入成交时锁定一个数, 此后永不改动(用户口径)。
   null 表示未锁定(旧数据), 由 qyStopOf 四级回退兼容 */
function posEmpty(code) { return { cost: null, shares: 0, stop: null, buyDate: null, buyNo: null, code: code || (typeof _CODE !== "undefined" ? _CODE : null) }; }
// 读全部持仓字典 { "601212": {cost,shares,...}, ... }
// 兼容旧版单对象格式: 读到 {cost:...,code:"601212"} 这种就按它自己的 code 归位, 不丢数据
function posLoadAll() {
  const p = posPath(); const fm = FileManager.local();
  /* [FIX-EXISTS-4] 去掉 fileExists 前置拦截(exists 在 /sdcard 误报 false), 直接读 */
  var raw = null;
  try { raw = JSON.parse(fm.readString(p)); } catch (e) { return {}; }
  if (!raw || typeof raw !== "object") return {};
  // 旧格式迁移: 顶层直接就是 cost/shares, 没有按代码分键
  if (Object.prototype.hasOwnProperty.call(raw, "cost") || Object.prototype.hasOwnProperty.call(raw, "shares")) {
    var mig = posEmpty(raw.code || null);
    mig.cost = raw.cost || null; mig.shares = raw.shares || 0;
    mig.buyDate = raw.buyDate || null; mig.buyNo = raw.buyNo || null;
    mig.stop = (typeof raw.stop === "number" && raw.stop > 0) ? raw.stop : null;   /* [P15b] 迁移不丢锁定止损 */
    if (!mig.code) return {};
    var m = {}; m[String(mig.code)] = mig; return m;
  }
  var out = {};
  for (var k in raw) {
    if (!Object.prototype.hasOwnProperty.call(raw, k)) continue;
    var v = raw[k];
    if (!v || typeof v !== "object") continue;
    var o = posEmpty(v.code || k);
    o.cost = v.cost || null; o.shares = v.shares || 0;
    o.buyDate = v.buyDate || null; o.buyNo = v.buyNo || null;
    o.stop = (typeof v.stop === "number" && v.stop > 0) ? v.stop : null;   /* [P15c] 迁移不丢锁定止损 */
    out[String(k)] = o;
  }
  return out;
}
// 读指定股票的持仓; 没给 code 就取当前正在看的股票
function posLoad(code) {
  var c = String(code || (typeof _CODE !== "undefined" ? _CODE : "") || "");
  var all = posLoadAll();
  if (c && all[c]) { all[c].code = c; return all[c]; }
  return posEmpty(c || null);
}
// 写指定股票的持仓(只覆盖这一只, 其他股票原样保留)
function posSave(o) {
  if (!o) return false;
  var c = String(o.code || (typeof _CODE !== "undefined" ? _CODE : "") || "");
  if (!c) return false;
  o.code = c;
  var all = posLoadAll();
  // 清仓(成本或股数缺失)就把该股从字典里删掉, 避免残留脏数据
  if (!o.cost || !o.shares) { delete all[c]; }
  else { all[c] = o; }
  const fm = FileManager.local();
  try { fm.writeString(posPath(), JSON.stringify(all)); return true; } catch (e) { return false; }

}
/* [P17] posLockStop: 买入成交时把结构止损锁进持仓文件, 一次写入, 此后永不改动。
   用户口径: 止损 = 买入时锁定一个数, 此后永不改动。
   已存在有效 stop 的, 直接返回已有值, 不覆盖 —— 这是"永不改动"的唯一强制执行点。
   返回 { ok, stop, locked } ; locked=true 表示沿用既有锁定值。 */
function posLockStop(code, stop) {
  var c = String(code || (typeof _CODE !== "undefined" ? _CODE : "") || "");
  if (!c) return { ok: false, stop: null, locked: false, why: "无代码" };
  var pos = posLoad(c);
  if (!(pos.shares > 0) || !(pos.cost > 0)) return { ok: false, stop: null, locked: false, why: "无持仓, 不锁定止损" };
  if (typeof pos.stop === "number" && pos.stop > 0) return { ok: true, stop: pos.stop, locked: true, why: "已锁定, 不覆盖" };
  var v = Number(stop);
  if (!(v > 0)) return { ok: false, stop: null, locked: false, why: "止损值无效" };
  pos.stop = Math.round(v * 100) / 100;
  pos.code = c;
  var okw = posSave(pos);
  return { ok: !!okw, stop: pos.stop, locked: false, why: okw ? "已锁定" : "写盘失败" };
}
/* [P17] posStopOf: 只读取回锁定止损, 不改动任何值。无锁定返回 null。
   页面侧/宿主侧需要"不动脑取一个数"时全走这里, 不再各自重算结构位。 */
function posStopOf(code) {
  try { var p0 = posLoad(code); return (p0 && typeof p0.stop === "number" && p0.stop > 0) ? p0.stop : null; } catch (e) { return null; }
}
/* ===== 一次性清账: 第五轮「启运」上线时, 清掉旧版残留的持仓/代码/资金 =====
   旧版 huansu_pos.json 里可能还留着已清仓的票(如 601212 成本 4.98 x1000),
   它会让首次进入时被误判为「已有持仓」而跳过录入。这里用标记文件保证只清一次:
   标记不存在 -> 删掉三个数据文件 + 写标记; 标记存在 -> 什么都不做。 */
const _PURGE_FLAG = "huansu_purge_v5.flag";
function purgeOnce() {
  const fm = FileManager.local();
  const flag = fm.joinPath(fm.documentsDirectory(), _PURGE_FLAG);
  if (fm.fileExists(flag)) return false;   /* 已清过, 不再动数据 */
  /* 【已停用】原逻辑会删除 huansu_pos.json / huansu_codes.json / huansu_capital.json,
     导致持仓与资金被清空(表现为: 换股即空仓、现金恒为兜底 30000)。
     现改为只写标记、不动任何数据文件。 */
  try { fm.writeString(flag, "v5-nodel " + new Date().toISOString()); } catch (e) { }
  return false;
}
// ===== 启运记忆层: 三只代码 + 总资金 =====
const CODES_FILE = "huansu_codes.json";
const CAP_FILE = "huansu_capital.json";
function codesPath() { const fm = FileManager.local(); return fm.joinPath(fm.documentsDirectory(), CODES_FILE); }
function codesLoad() {
  const p = codesPath(); const fm = FileManager.local();
  /* [FIX-EXISTS-5] 同上: 去掉 fileExists 前置拦截, 直接读 */
  var raw = null;
  try { raw = JSON.parse(fm.readString(p)); } catch (e) { return []; }
  if (!raw || !(raw instanceof Array)) return [];
  var out = [];
  for (var i = 0; i < raw.length; i++) {
    var c = String(raw[i] || "").trim();
    if (/^[0-9]{6}$/.test(c) && out.indexOf(c) < 0) out.push(c);
    if (out.length >= 3) break;
  }
  return out;
}
function codesSave(arr) {
  const fm = FileManager.local();
  var out = [];
  var a = arr || [];
  for (var i = 0; i < a.length; i++) {
    var c = String(a[i] || "").trim();
    if (/^[0-9]{6}$/.test(c) && out.indexOf(c) < 0) out.push(c);
    if (out.length >= 3) break;
  }
  try { fm.writeString(codesPath(), JSON.stringify(out)); return true; } catch (e) { return false; }
}
function capPath() { const fm = FileManager.local(); return fm.joinPath(fm.documentsDirectory(), CAP_FILE); }
function capLoad() {
  const p = capPath(); const fm = FileManager.local();
  /* [FIX-EXISTS-6] 同上: 去掉 fileExists 前置拦截, 直接读 */
  var v = 0;
  try { v = parseFloat(fm.readString(p)); } catch (e) { return 0; }
  if (!(v > 0)) return 0;
  return v;
}
/* [FIX-P0-6] 原写法 `try{...}catch(e){return false}` 静默吞错: 写盘失败用户无感知,
   下次启动读回旧值, 用户会以为「总资金设了没生效/莫名回退」。
   现在: 失败原因写进 lastCapErr 并打 tr 日志, 返回值保持 boolean 兼容旧调用点。 */
var lastCapErr = "";
function capSave(v) {
  var n = parseFloat(v);
  if (!(n > 0)) { lastCapErr = "总资金必须为正数, 收到 " + String(v); return false; }
  try {
    const fm = FileManager.local();
    fm.writeString(capPath(), String(n));
    lastCapErr = "";
    return true;
  } catch (e) {
    lastCapErr = "总资金写盘失败: " + String((e && e.message) || e);
    try { tr("capSave.FAIL", lastCapErr); } catch (_eCS) { }
    return false;
  }
}

/* ===== 启运 v0.6: 单笔风险金额设置 (改法二) —— 【已废除, 仅作历史说明】 =====
   原设计: 一个文件一个数字, 存 FileManager.local().documentsDirectory(), 默认 500,
   手机上可通过 riskSave(数) 改。现已整体废除, 见下方 [FIX-P0-8]。 */
/* [FIX-P0-8] 手工风险金额文件已彻底废除: RISK_FILE / riskPath 删除, huansu_risk.json 不再读也不写。
   单笔风险唯一来源 = 当前总资产 x QY_RISK_PCT(2%), 见 qyRiskAmt()。 */

/* ===== [SCAN] 选股扫描结果读写 =====
   落盘位置固定在 Documents/qiyun_scan.json (与 huansu_capital.json 等同一目录)。
   文件结构: { node, time, rows:[{code,name,price,amount,chg,pe,p5,p20,bars}] }。
   读不到/格式不对一律返回 null, 绝不抛错把看盘拖下水。 */
/* 主写路径: Scriptable 自己的 Documents(可读可写)。
   读取时还会回退两个交换路径(便于把脚本产出的 json 直接丢进来, 不必再跑一遍扫描)。 */
function scanPath() {
  const fm = FileManager.local();
  return fm.joinPath(fm.documentsDirectory(), 'qiyun_scan.json');
}
function scanAltPaths() {
  var out = [];
  try {
    const fm = FileManager.local();
    out.push(fm.joinPath(fm.documentsDirectory(), 'qiyun_scan.json'));
  } catch (e) { }
  /* 绝对路径优先: 安卓侧扫描器(qy_run_scan.js / 插件)把 json 直接写在 sdcard 上, */
  /* 而 Documents 目录被 polyfill 指向 .../qiyun/data/, 与真实落盘点不同, 故先试真实位置。 */
  var abs = [
    '/sdcard/Download/stock/qiyun/qiyun_scan.json',
    '/sdcard/Download/qiyun_scan.json',
    '/storage/emulated/0/Download/stock/qiyun/qiyun_scan.json'
  ];
  for (var a = 0; a < abs.length; a++) out.push(abs[a]);
  /* 兜底: iCloud / 沙盒 Documents 下的相对路径(真 iOS 环境用得到) */
  try {
    const fm2 = FileManager.iCloud();
    const icDoc = fm2.documentsDirectory();
    const rel = [
      'Download/stock/qiyun/qiyun_scan.json',
      'Download/qiyun_scan.json',
      'qiyun_scan.json'
    ];
    for (var k = 0; k < rel.length; k++) {
      out.push(fm2.joinPath(icDoc, rel[k]));
    }
  } catch (e2) { }
  return out;
}
/* [JREAD] 直读版本: 不依赖 FileManager(本机实测 typeof FileManager === undefined)。
   完全用 Java.type 读文件, 失败返回 null。页面上没有 Java, 此函数只在宿主侧可用。 */
function jreadScanFile(p){
  try{
    if(typeof Java === "undefined" || !Java) return null;
    var _F = Java.type("java.io.File");
    var _f = new _F(String(p));
    /* [FIX-EXISTS-2] 同上: exists()/length() 在 /sdcard 上不可信(误报 false / 0),
       去掉前置拦截, 直接开流读; 读不到内容再返回 null。 */
    try { if(_f.isDirectory()) return null; } catch(_eD){}
    var _ISR = Java.type("java.io.InputStreamReader");
    var _FIS = Java.type("java.io.FileInputStream");
    var _BR  = Java.type("java.io.BufferedReader");
    var _rd = new _BR(new _ISR(new _FIS(_f), "UTF-8"));
    var _sb = [], _ln;
    while((_ln = _rd.readLine()) !== null) _sb.push(String(_ln));
    _rd.close();
    var _txt = _sb.join("\n");
    if(!_txt || !_txt.length) return null;
    var _j = JSON.parse(_txt.replace(/^\uFEFF/, ""));
    if(!_j || !_j.rows || !_j.rows.length) return null;
    return { node: String(_j.node||""), time: String(_j.time||""), rows: _j.rows,
             boards: (_j.boards && _j.boards.length) ? _j.boards : null };
  }catch(_eJ){ return null; }
}
/* [JREAD] 多路径直读: 依次尝试, 取 time 最新的那份 */
function jloadScan(){
  var _cands = [
    "/sdcard/Download/stock/qiyun/qiyun_scan.json",
    "/sdcard/Download/stock/qiyun/data/qiyun_scan.json",
    "/sdcard/Download/qiyun_scan.json",
    "/storage/emulated/0/Download/stock/qiyun/qiyun_scan.json",
    "/storage/emulated/0/Download/stock/qiyun/data/qiyun_scan.json"
  ];
  var _best = null, _bt = -1, _bp = "";
  for(var _i=0;_i<_cands.length;_i++){
    var _r = jreadScanFile(_cands[_i]);
    if(!_r) continue;
    var _t = Date.parse(String(_r.time||""));
    if(!isFinite(_t)) _t = 0;
    if(_t > _bt){ _bt = _t; _best = _r; _bp = _cands[_i]; }
  }
  return _best;
}

function loadScan() {
  var cand = [];
  try { cand.push(scanPath()); } catch (e0) { }
  try { cand = cand.concat(scanAltPaths()); } catch (e1) { }
  try { tr('loadScan.ENTER', 'cand=' + cand.length + ' :: ' + cand.join(' | ')); } catch (_eX) { }
  /* [SCAN-NEWEST] 旧实现命中第一个可解析文件就 return —— 一旦 data/ 被回写, 会永久挡住
     真实落点的新快照。现改为: 遍历全部候选, 按 time 取最新一份。 */
  var _best = null, _bestT = -1, _bestP = '';
  for (var i = 0; i < cand.length; i++) {
    try {
      const fm = FileManager.local();
      const p = cand[i];
      if (!p) continue;
      var _ex = false;
      try { _ex = fm.fileExists(p); } catch (_eF) { try { tr('loadScan.FEX_ERR', p + ' :: ' + String((_eF && _eF.message) || _eF)); } catch (_eF2) { } _ex = false; }
      try { tr('loadScan.CAND', 'i=' + i + ' exists=' + _ex + ' :: ' + p); } catch (_eC) { }
      /* [SCAN-ROBUST] 不再以 fileExists 为准入条件: 某些运行环境(Operit/安卓 WebView)
         下 java.io.File.exists() 对 /sdcard 绝对路径会误报 false, 但 readString 能读到。
         改为: 存在就直读, 不存在也尝试直读一次, 读到内容就解析。 */
      var _txt = null;
      try { _txt = fm.readString(p); } catch (_eR) { try { tr('loadScan.READ_ERR', p + ' :: ' + String((_eR && _eR.message) || _eR)); } catch (_eR2) { } }
      if (_txt === null || _txt === undefined || String(_txt).length === 0) {
        if (!_ex) { try { tr('loadScan.NOFILE', p); } catch (_eN) { } continue; }
        try { tr('loadScan.EMPTY', p); } catch (_eE) { } continue;
      }
      var j = null;
      try { j = JSON.parse(String(_txt).replace(/^\uFEFF/, '')); } catch (_eJP) { try { tr('loadScan.JSON_ERR', p + ' :: ' + String((_eJP && _eJP.message) || _eJP) + ' :: head=' + String(_txt).slice(0, 60)); } catch (_eJP2) { } continue; }
      if (!j || !j.rows || !j.rows.length) { try { tr('loadScan.NOROWS', p); } catch (_eNR) { } continue; }
      var _t = Date.parse(String(j.time || ''));
      if (!isFinite(_t)) _t = 0;
      try { tr('loadScan.HIT', 'i=' + i + ' rows=' + j.rows.length + ' t=' + _t + ' :: ' + p); } catch (_e2) { }
      if (_t > _bestT) { _bestT = _t; _best = j; _bestP = String(p); }
    } catch (e3) { try { tr('loadScan.PARSE_ERR', String((e3 && e3.message) || e3) + ' :: ' + String(cand[i])); } catch (_e3b) { } }
  }
  if (!_best) { try { tr('loadScan.MISS', cand.join(' | ')); } catch (_e4) { } return null; }
  try { tr('loadScan.PICK', 'rows=' + _best.rows.length + ' t=' + _bestT + ' :: ' + _bestP); } catch (_e5) { }
  /* [SCAN-SYNC] 主路径与选中的不是同一份时, 把选中那份回写到 data/, 使下次首查即中 */
  try {
    var _sp = scanPath();
    if (_bestP !== String(_sp)) {
      var _fm2 = FileManager.local();
      _fm2.writeString(_sp, _fm2.readString(_bestP));
      tr('loadScan.SYNC', _sp);
    }
  } catch (_eS) { try { tr('loadScan.SYNC_FAIL', String((_eS && _eS.message) || _eS)); } catch (_eS2) { } }
  var _bd = (_best.boards && _best.boards.length) ? _best.boards : null;
  return { node: String(_best.node || ''), time: String(_best.time || ''), tradeDate: String(_best.tradeDate || ''), rows: _best.rows, boards: _bd };
}
function saveScan(obj) {
  try {
    if (!obj || !obj.rows || !obj.rows.length) { try { tr('saveScan.SKIP', 'empty rows'); } catch (_e0) { } return false; }
    const fm = FileManager.local();
    const p = scanPath();
    const out = { node: String(obj.node || ''), time: String(obj.time || new Date().toISOString()), rows: obj.rows };
    if (obj.boards && obj.boards.length) out.boards = obj.boards;
    fm.writeString(p, JSON.stringify(out));
    try { tr('saveScan.OK', 'rows=' + out.rows.length + ' node=' + out.node); } catch (_e1) { }
    return true;
  } catch (e) {
    try { tr('saveScan.FAIL', String((e && e.message) || e)); } catch (_e2) { }
    return false;
  }
}

function riskLoad() {
  /* 保留函数名仅供旧调用点兼容, 一律现算, 不读任何文件。 */
  try { return qyRiskAmt(); } catch (e) { return 0; }
  /* [FIX-P0-7] 兜底不再用写死的 QY_RISK_PER_TRADE: 算不出来就返回 0, 由上层按「风险未知」挡单。 */
}
function riskSave(v) {
  /* [FIX-P0-8] 已停写: 只做参数校验供调用方拿 boolean, 不落盘(写盘对象已被删除)。 */
  var n = parseFloat(v);
  return (n > 0);
}
function ymd(d) { const y = d.getFullYear(); const m = (d.getMonth()+1<10?"0":"")+(d.getMonth()+1); const dd = (d.getDate()<10?"0":"")+d.getDate(); return y+"-"+m+"-"+dd; }
function todayYmd() { return ymd(new Date()); }
// T+1: 买入当日不可卖

/* [V05-REPLACE] STOP_RATIO 旧固定比率已删除, 止损一律 min(low20,low60)*0.98 */
// 真实止损: 结构止损(按买点+该股自身价位自动算) > 自适应兜底
/* ===== holdAdvice: 持仓期「今天该做什么」单句结论 =====
   输入 posCalc 结果 + 现价/结构, 输出一句话动作 + 明细, 供 packWeb 与前端共用同一套 tone。
   优先级: 破止损 > T+1锁定(当日买入, 破位也不动手) > 贴近止损 > 浮亏持有 > 保本/浮盈持有
   无持仓返回 {show:false}。 */
var HOLD_NEAR = 0.02; /* 距止损 2% 内视为贴近 */
// ===== p7_ui.js 输出层: UITable 输入 / 列表展示 =====
// 持仓录入: 第一格固定为股票代码, 弹窗标题也把代码写进去, 避免"不知道录的是哪只"
/* ===== [ALERT-U] 弹窗取值多路兼容层 =====
   本机实测: Alert 能弹出, addTextField 能显示, 但两类返回值不可靠:
     1) presentAlertSync()/present() 有时返回 undefined (用户确实按了保存);
     2) textFieldValue(i) 有时读不到值 (连预填值也读不到)。
   旧代码把这两种情况一律当"取消", 用户填的持仓就被丢掉了 —— 这不是取消, 是读失败。
   本层只做三件事: 返回值归一成按钮索引; 取值多路回退; 读不到值时明确不动数据。 */

/* 把 presentAlertSync()/present() 的返回形态归一成按钮索引:
   数字 -> 数字; 字符串数字 -> 数字; 对象 -> .index/.buttonIndex/.buttonIndexNumber/.selectedIndex;
   认不出 -> null (调用方按"认不出"处理, 不等于取消) */
function _alertIdxOf(raw) {
  if (raw === null || raw === undefined) return null;
  if (typeof raw === "number") return isNaN(raw) ? null : raw;
  if (typeof raw === "string") { var t = raw.trim(); if (!t) return null; var n = Number(t); return isNaN(n) ? null : n; }
  if (typeof raw === "object") {
    var cand = [raw.index, raw.buttonIndex, raw.buttonIndexNumber, raw.selectedIndex];
    for (var i = 0; i < cand.length; i++) { if (cand[i] !== undefined && cand[i] !== null && !isNaN(Number(cand[i]))) return Number(cand[i]); }
  }
  return null;
}
/* [ALERT-W] 单一输入格多路取值 —— 真机 textFieldValue(i) 可能读空/undefined,
   逐条路径试, 任一条拿到非空字符串就用。这是首屏读不到 601212 的根因修补。 */
function _tfPick(v) {
  if (v === undefined || v === null) return undefined;
  if (typeof v === "string") return v;
  if (typeof v === "number") return String(v);
  if (typeof v === "object") {
    var c = [v.value, v.text, v.stringValue, v.currentValue];
    for (var i = 0; i < c.length; i++) {
      if (c[i] !== undefined && c[i] !== null && String(c[i]) !== "") return String(c[i]);
    }
  }
  return undefined;
}
function _tfRead(a, i) {
  /* [ALERT-W] 关键: 空串不算“读到值”。真机上 textFieldValue(i) 常返回 "" 或 undefined,
     若把 "" 当成功, 就永远停在第1路, 后面几条能读到 601212 的路都不会被走到。
     所以这里先收集全部路径的候选值: 任一路拿到非空串, 立即返回;
     全都为空时返回空串(保留“第4/5格允许留空”的语义)。 */
  var firstEmpty = undefined;
  /* [DIAG] 记录本次读取每一路的原始结果, 供失败弹窗展示 */
  try {
    if (!globalThis.__TFD) globalThis.__TFD = {};
    if (!globalThis.__TFD[i]) globalThis.__TFD[i] = [];
  } catch (_eD0) { }
  function diag(tag, v) {
    try {
      var _d = (v === undefined) ? "undefined" : (v === null ? "null" : (typeof v + ":" + String(v).slice(0, 12)));
      globalThis.__TFD[i].push(tag + "=" + _d);
    } catch (_eD) { }
  }
  function take(v) {
    v = _tfPick(v);
    if (v === undefined) return false;
    if (String(v) !== "") return v;
    if (firstEmpty === undefined) firstEmpty = v;
    return false;
  }
  var v;
  /* 1) textFieldValue(i) */
  try { v = a && a.textFieldValue ? a.textFieldValue(i) : undefined; diag("A.tfv", v); var s1 = take(v); if (s1 !== false) return s1; } catch (_e1) { diag("A.tfv", "THROW:" + _e1); }
  /* 2) textFields[i].value / .text / .stringValue */
  try { if (a && a.textFields && a.textFields[i] !== undefined) { diag("B.tfs", a.textFields[i]); var t = take(a.textFields[i]); if (t !== false) return t; } else { diag("B.tfs", "NOFLDS"); } } catch (_e2) { diag("B.tfs", "THROW:" + _e2); }
  /* 3) textField(i).value */
  try { if (a && typeof a.textField === "function") { var _tv = a.textField(i); diag("C.tf", _tv); var u = take(_tv); if (u !== false) return u; } else { diag("C.tf", "NOFN"); } } catch (_e3) { diag("C.tf", "THROW:" + _e3); }
  /* 4) 整体数组 textFieldValues / values */
  try {
    if (a) {
      var arr = a.textFieldValues || a.values;
      if (arr && typeof arr.length === "number" && arr[i] !== undefined) { var w = take(arr[i]); if (w !== false) return w; }
    }
  } catch (_e4) { }
  /* 5) 首屏预填值兜底(_qySeed) —— 仅用于“框里原本就显示着的代码”。
     防误读: 代码框(0..2)的原预填值必须是合法 6 位才认; 否则视为“用户改过但读不到”,
     宁可不猜, 也绝不静默回落到旧股票导致看错票。 */
  try {
    if (a && a._qySeed && a._qySeed[i] !== undefined && a._qySeed[i] !== null) {
      var _sd = String(a._qySeed[i]).trim();
      if (i < 3 && !/^[0-9]{6}$/.test(_sd)) _sd = "";
      var q = take(_sd);
      if (q !== false) { try { tr("tfRead.seed", "i=" + i + " v=" + _sd); } catch (_eT) { } return q; }
    }
  } catch (_e5) { }
  return firstEmpty;
}


/* 读弹窗输入框的值, 多路回退:
   1) 逐格 textFieldValue(0..7), 遇 undefined/null 才停 (空串保留, 因为第4/5格允许留空);
   2) 不够则整体回退 raw.textFieldValues / raw.values / raw.textFields;
   全读不到返回空数组, 由调用方判定"读取失败" */
function _alertValsOf(a, raw) {
  var out = [];
  try {
    for (var i = 0; i < 8; i++) {
      var v;
      /* [ALERT-W] 统一走多路回退取值, 与首屏保持一致 */
      try { v = _tfRead(a, i); } catch (_e) { v = undefined; }
      if (v === undefined || v === null) break;
      out.push(String(v));
    }
  } catch (_e2) { }
  if (out.length === 0 && raw && typeof raw === "object") {
    var arr = raw.textFieldValues || raw.values || raw.textFields;
    if (arr && typeof arr.length === "number") {
      for (var j = 0; j < arr.length; j++) { out.push(String(arr[j] === undefined || arr[j] === null ? "" : arr[j])); }
    }
  }
  return out;
}

/* 统一弹窗执行: 返回 { idx, values, presented }
   idx: -1=取消; 0..n=按钮序号; null=认不出(按取消处理)
   presented: 同步版已弹过框后, 绝不再调一次 present() */
async function alertRun(a, opt) {
  opt = opt || {};
  var raw = undefined, presented = false;
  if (!presented && a && typeof a.present === "function") {
    try { raw = await a.present(); } catch (_eP) { raw = undefined; }
  }
  var idx = _alertIdxOf(raw);
  var vals = _alertValsOf(a, raw);
  /* [ALERT-V2] 读到值就当用户按了主按钮(保存=索引0), 不再因为是 undefined 丢掉已填数据 */
  if (presented && raw === undefined && vals.length === 0) { idx = null; }
  else if (idx === null && vals.length > 0) { idx = 0; }
  return { idx: idx, values: vals, presented: presented, raw: raw };
}

async function askPositionAsync(cur, code) {
  cur = cur || {};
  var _c = String(code || cur.code || (typeof _CODE !== "undefined" && _CODE ? _CODE : "") || "");
  const a = new Alert();
  a.title = "持仓录入";
  a.message = "只保存这一只, 不影响其他股票。留空成本/股数 = 清仓。";
  a.addTextField("股票代码", _c);
  a.addTextField("成本价", cur.cost ? String(cur.cost) : "");
  a.addTextField("股数", cur.shares ? String(cur.shares) : "");
  a.addTextField("买入日期", cur.buyDate ? String(cur.buyDate) : "");
  a.addTextField("买点编号(2/3/4/空)", cur.buyNo ? String(cur.buyNo) : "");
  a.addAction("保存"); a.addCancelAction("取消");
  const _r0 = await alertRun(a, {});
  /* 只有明确点了取消/关闭才放弃 */
  if (_r0.idx === -1) return cur;
  /* [ALERT-V] 读不到值 = 读取失败, 不是清仓: 弹个提示, 本次不保存, 持仓原样保留 */
  var _noRead = false;
  if (_r0.values.length === 0) {
    _noRead = true;
    for (var _t = 0; _t < 5; _t++) {
      var _pv; try { _pv = _tfRead(a, _t); } catch (_eQ) { _pv = undefined; }  /* [ALERT-W] 多路回退探测 */
      if (_pv !== undefined && _pv !== null) { _noRead = false; break; }
    }
  }
  if (_noRead) {
    try {
      var _w = new Alert();
      _w.title = "未能读取输入";
      _w.message = "这一版的弹窗内容读取失败, 本次没有保存, 持仓保持原样。\n可以再点一次重试; 若反复失败, 可在首屏点“改持仓”重填。";
      _w.addAction("知道了");
      await alertRun(_w, {});
    } catch (_eW) { }
    return cur;
  }
  return fillPos(a, cur, _r0.values);
}

// 把弹窗里的五个输入框读成持仓对象(第0格=股票代码); 成本或股数缺失视为该股清仓
function fillPos(a, cur, vals) {
  cur = cur || {};
  var _v = (vals && vals.length) ? vals : _alertValsOf(a, null);
  var _gotAny = (_v && _v.length > 0);
  function g(i) { var x = (_v && i < _v.length) ? _v[i] : ""; return String(x === undefined || x === null ? "" : x).trim(); }
  const ks = g(0);
  const cs = g(1);
  const ss = g(2);
  const ds = g(3);
  const ns = g(4);
  var _kc = ks || cur.code || (typeof _CODE !== "undefined" ? _CODE : null);
  /* [P16] stop 一并带过来: 已锁定的锁定止损绝不因重新录入而丢失 */
  var _st0 = (cur && typeof cur.stop === "number" && cur.stop > 0) ? cur.stop : null;
  /* [P18] 首次录入时可用 cur.stopHint 作为锁定止损来源(来自买点表), 已锁定值优先 */
  if (!(_st0 > 0) && cur && typeof cur.stopHint === "number" && cur.stopHint > 0) { _st0 = Math.round(cur.stopHint * 100) / 100; }
  /* [ALERT-V] 连一格都没读到时, 不许把持仓写成空 —— 静默清仓是这里最后一道闸 */
  if (!_gotAny) return cur;
  const o = { cost: cs ? parseFloat(cs) : null, shares: ss ? parseInt(ss, 10) : 0, stop: _st0, buyDate: ds || null, buyNo: ns ? parseInt(ns, 10) : null, code: _kc ? String(_kc) : null };
  if (!o.cost || !o.shares) { o.cost = null; o.shares = 0; o.stop = null; o.buyDate = null; o.buyNo = null; }   /* [P16b] 清仓同时清掉锁定止损 */
  return o;
}
function askPosition(cur, code) {
  cur = cur || {};
  var _c2 = String(code || cur.code || (typeof _CODE !== "undefined" ? _CODE : "") || "");
  var a = new Alert();
  a.title = "持仓录入";
  a.message = "只保存这一只, 不影响其他股票。留空成本/股数 = 清仓。";
  a.addTextField("股票代码", _c2);
  a.addTextField("成本价", cur.cost ? String(cur.cost) : "");
  a.addTextField("股数", cur.shares ? String(cur.shares) : "");
  a.addTextField("买入日期", cur.buyDate ? String(cur.buyDate) : "");
  a.addTextField("买点编号(2/3/4/空)", cur.buyNo ? String(cur.buyNo) : "");
  a.addAction("保存"); a.addCancelAction("取消");
  var _rs = alertRunSync(a);
  if (_rs.idx === -1) return cur;
  if (_rs.values.length === 0) return cur;
  return fillPos(a, cur, _rs.values);
}

/* 同步版弹窗执行(给同步调用点用): 只走 presentAlertSync, 返回同 alertRun 结构 */
function alertRunSync(a) {
  var raw = undefined, presented = false;
  if (a && typeof a.presentAlertSync === "function") {
    try { raw = a.presentAlertSync(); presented = true; } catch (_eS) { raw = undefined; presented = false; }
  }
  var idx = _alertIdxOf(raw);
  var vals = _alertValsOf(a, raw);
  if (presented && raw === undefined && vals.length === 0) { idx = null; }
  else if (idx === null && vals.length > 0) { idx = 0; }
  return { idx: idx, values: vals, presented: presented, raw: raw };
}

function fx2(x, d) { return (Math.round(x * Math.pow(10,d)) / Math.pow(10,d)).toFixed(d); }
async function showTable(ctx) {
  const t = new UITable(); t.showSeparators = true;
  function row(txt, opts) {
    const r = new UITableRow();
    const c = r.addText(txt);
    c.font = opts && opts.bold ? Font.boldSystemFont(14) : Font.systemFont(13);
    if (opts && opts.color) c.titleColor = opts.color;
    if (opts && opts.head) r.backgroundColor = new Color("#eef2f7");
    t.addRow(r); return r;
  }
  /* [A2] showTable 为 WebView 失败回退路径, 自带一份买点可用性判定, 与 packWeb 内 _usable 语义等价 */
  function buyUsable(r, price) {
    if (!r) return false;
    if (r.enabled === false) return false;
    if (!(r.trig > 0)) return false;
    if (r.state === "不可做" || r.state === "无触发价") return false;
    if (r.shares > 0) return true;
    return false;
  }
  row(ctx.code + " " + ctx.name + "   现价 " + fx2(ctx.price,2), { bold:true, head:true });
  row("【持仓】" + (ctx.pos && ctx.pos.hold ? "" : "空仓"), { bold:true, head:true });
  /* [V7-文案统一] ctx.top1 已是 decision 对象(无 text/side/tier 字段), 不再读旧链语义。
     决策层只出一个动作: 有股数就报唯一动作, 没股数就明确说今天没有可做的买点 */
  if (ctx.top1 && ctx.top1.shares > 0) {
    var a1 = ctx.top1;
    var _acT = (a1.buyName || "档位") + " · " + a1.shares + "股 · 止损 " +
               fx2(a1.stop,2) + " (距 " + ((a1.distPct || 0) * 100).toFixed(2) + "%)" +
               (a1.capped ? " · 限现金" : "") + " · 人工确认后手动下单";
    row("【现在就做】" + _acT, { bold: true, color: new Color("#c0392b"), head: true });
  } else {
    row("【现在就做】今天没有可做的买点, 按纪律等待", { bold: true, color: new Color("#555555"), head: true });
  }
  if (ctx.pos && ctx.pos.hold) {
    const p = ctx.pos;
    const col = p.pnl >= 0 ? new Color("#c0392b") : new Color("#27784a");
    var _px = (ctx.price > 0) ? ctx.price : p.cost;
    row("  成本 / 股数 " + fx2(p.cost,3) + " × " + p.shares + "   现价 " + fx2(_px,3));
    row("  浮动盈亏 " + (p.pnl>=0?"+":"") + fx2(p.pnl,2) + " 元  (" + ((p.pnlPct||0)>=0?"+":"") + fx2(p.pnlPct||0,2) + "%)", { color: col, bold:true });
    /* [NATIVE-FIX-1] 止损位: 括号内不再写死"结构位", 按 stopWhy 有无决定 */
    var _sw = (typeof p.stopWhy === "string" && p.stopWhy) ? p.stopWhy : ((p.stop > 0) ? "结构位" : "未定");
    row("  止损位 " + fx2(p.stop,3) + "  (" + _sw + ")");
    /* [NATIVE-FIX-2] 距止损: 现价-止损, 同时给百分比(按现价), 不再除以止损价 */
    if (p.stop > 0 && _px > 0) {
      row("  距止损 " + fx2(_px - p.stop,3) + " 元  (" + fx2((_px - p.stop) / _px * 100,2) + "%)");
    } else {
      row("  距止损 --  (止损位未定)");
    }
    /* [NATIVE-FIX-3] 保本位: 含手续费口径, 原生表格此前完全没有这一行 */
    var _sh = p.shares > 0 ? p.shares : 0;
    if (_sh > 0 && p.cost > 0) {
      var _amt = p.cost * _sh;
      var _buyFee = Math.max(_amt * 0.00025, 5);
      var _sellFee = Math.max(_amt * 0.00025, 5) + _amt * 0.001;
      var _be = (_amt + _buyFee + _sellFee) / _sh;
      row("  保本位 " + fx2(_be,3) + "  (已含佣金与印花税)");
    } else {
      row("  保本位 --  (股数或成本缺失)");
    }
    /* [TIER-STOP] 主止损 = 档位止损(holdLine.stop/stopWhy), 结构止损降为最后防线,
       两价不同才单列一行, 同价不重复。 */
    var _hlS = ctx.holdLine || {};
    var _stS = (typeof _hlS.stopStruct === "number") ? _hlS.stopStruct : 0;
    if (_stS > 0 && _px > 0 && Math.abs(_stS - p.stop) > 1e-6) {
      row("  最后防线 " + fx2(_stS,3) + "  (结构止损: 20日最低/60日高-2.5% 取低 · 距现价 " + fx2((_px - _stS) / _px * 100,2) + "%)", { color: Color.gray() });
    }
      /* [TIER-STOP-LINE] 档位止损单独成行: 与主止损、结构止损都不同才单列 */
      var _tS = (typeof _hlS.stopTier === "number") ? _hlS.stopTier : 0;
      if (_tS > 0 && Math.abs(_tS - p.stop) > 1e-6 && Math.abs(_tS - _stS) > 1e-6) {
        row("  止损档位 " + fx2(_tS,3) + "  (" + (_hlS.stopTierName ? String(_hlS.stopTierName) : "档位") + " · 距现价 " + (_px > 0 ? fx2((_px - _tS) / _px * 100,2) + "%" : "--") + ")", { color: Color.gray() });
      }
    /* [NATIVE-FIX-4] 止盈首档: 双基准(距现价/距成本) + [COST-TP] 成本止盈独立成行
       口径: 首档 = 成本止盈/压力止盈中更近的有效档; 低于保本位的一律不算止盈 */
    var _hl = ctx.holdLine || {};
    var _tp = (typeof _hl.tp === "number") ? _hl.tp : 0;
    var _beRef = (typeof _be === "number" && _be > 0) ? _be : 0;
    if (_tp > 0) {
      var _tpS = "  止盈首档 " + fx2(_tp,3) + "  ";
      if (_px > 0) _tpS += "距现价 " + fx2((_tp - _px) / _px * 100,2) + "%  ";
      if (_beRef > 0) _tpS += "距成本 " + fx2((_tp - _beRef) / _beRef * 100,2) + "%  ";
      _tpS += "[" + (((typeof _hl.tpKind === "string") && _hl.tpKind) ? _hl.tpKind : "目标位") + "]";
      row(_tpS, { color: new Color("#c0392b") });
    } else {
      row("  止盈首档 --  (无高于保本位的目标位)", { color: Color.gray() });
    }
    /* [COST-TP] 成本止盈: 以成本+手续费为基准算出的止盈, 与压力止盈并存, 谁先到算谁 */
    var _tc = (typeof _hl.tpCost === "number") ? _hl.tpCost : 0;
    if (_tc > 0) {
      var _tcS = "  成本止盈 " + fx2(_tc,3) + "  ";
      if (_px > 0) _tcS += "距现价 " + fx2((_tc - _px) / _px * 100,2) + "%  ";
      if (_beRef > 0) _tcS += "距成本 " + fx2((_tc - _beRef) / _beRef * 100,2) + "%  ";
      _tcS += "(" + (((typeof _hl.tpCostBase === "string") && _hl.tpCostBase) ? _hl.tpCostBase : "成本基准") + ")";
      row(_tcS, { color: new Color("#c0392b") });
    } else {
      row("  成本止盈 --  (成本或股数缺失)", { color: Color.gray() });
    }
    /* [FIX-TPPLAN] 分批止盈三档 + 移动止盈线. 解决"到了第一档之后不知道还看哪儿" */
    var _t2v = (typeof _hl.tp2 === "number") ? _hl.tp2 : 0;
    var _t3v = (typeof _hl.tp3 === "number") ? _hl.tp3 : 0;
    var _trv = (typeof _hl.trail === "number") ? _hl.trail : 0;
    if (_t2v > 0 || _t3v > 0) {
      var _planS = "  分批止盈 ";
      if (_t2v > 0) _planS += "二档 " + fx2(_t2v,3) + "  ";
      if (_t3v > 0) _planS += "三档 " + fx2(_t3v,3) + "(清仓)  ";
      row(_planS, { color: new Color("#a04000") });
      if (_px > 0 && _t2v > 0) row("     二档距现价 " + fx2((_t2v - _px) / _px * 100,2) + "%   三档距现价 " + fx2(((_t3v - _px) / _px * 100),2) + "%", { color: Color.gray() });
    }
    if (_trv > 0) {
      var _tS = "  移动止盈 " + fx2(_trv,3);
      if (_px > 0) _tS += "  距现价 " + fx2((_trv - _px) / _px * 100,2) + "%";
      if (typeof _hl.trailPct === "number") _tS += "  较成本 " + ( _hl.trailPct >= 0 ? "+" : "") + fx2(_hl.trailPct,2) + "%";
      row(_tS, { color: new Color("#1a5276") });
    }
    if (typeof _hl.tpStage === "string" && _hl.tpStage) {
      row("  止盈进度 " + _hl.tpStage + ( (typeof _hl.tpTip === "string" && _hl.tpTip) ? ("  · " + _hl.tpTip) : ""), { color: Color.gray() });
    }
  } else {
    row("  当前空仓, 可用现金 " + fx2(ctx.cash,0) + " 元");
  }
  var _bt = ctx.st.lastType === "H" ? "向上笔(比高点)" : (ctx.st.lastType === "L" ? "向下笔(比低点)" : "笔未定");
  var _sn = ctx.st.state === "A" ? ((ctx.st.lastType === "L") ? "(结构成立,本笔向下破前低)" : "(结构成立,方向看最后一笔)") : (ctx.st.state === "B" ? "(无中枢)" : (ctx.st.state === "C" ? "(结构不成立)" : "(中枢已破)"));
  row("【结构】状态 " + ctx.st.state + _sn + "  最后一笔 " + _bt + "  MA5 " + fx2(ctx.st.ma5,2) + "/" + fx2(ctx.st.ma10,2) + "/" + fx2(ctx.st.ma20,2), { head:true });
  row("  中枢 " + (ctx.zs ? fx2(ctx.zs.zd,2) + " ~ " + fx2(ctx.zs.zg,2) : "无") + "   道氏 " + (ctx.pb.pb ? "次级折返" : "非折返"));
  /* [V7-分层] 旧【优先级】区(alerts)已废止: 主链 alerts 恒为 [], 该块只打印空表头。
     观察区信息已在 capTxt 与【现在就做】行内报到, 不再单列。 */
  row("【买点明细】", { head:true });
  // 与卡片/地图/头条同源: 只列当前适用的买点, 失效点不占位
  var _tb = ctx.rank.filter(function (x) { return buyUsable(x, ctx.price); });
  if (!_tb.length) {
    row("  当前无适用买点 · 按纪律等待", { color: Color.gray() });
  }
  _tb.forEach(function (x) {
    var col = x.state === "可做" ? new Color("#c0392b") : new Color("#555555");
    row("  #" + x.no + " " + x.name + "  触" + fx2(x.trig,2) + " 损" + fx2(x.stop,2) + " 比1:" + fx2(x.rr,1) + "  " + x.shares + "股", { color: col });
    row("      → " + x.tag);
  });
  if (ctx.pos && ctx.pos.hold) {
    row("【卖点提示】", { head:true });
    if (ctx.pos.t1) row("  T+1 锁定中, 今日不可卖 (信号仅作明日参考)", { color: Color.orange() });
    else if (ctx.price <= ctx.pos.stop) row("  已跌破止损 " + fx2(ctx.pos.stop,3) + ", 应执行卖出", { color: new Color("#c0392b"), bold:true });
    else row("  未破止损, 继续持有; 破 " + fx2(ctx.pos.stop,3) + " 离场", { color: new Color("#27784a") });
  }
  row("【提示】收盘决策工具, 盘中信号存活率低", { head:true });
  return await t.present();
}

// ===== 第5层: WebView 动态界面 (与 showTable 二选一, 失败回退 showTable) =====
// 设计: HTML 骨架内置, 数据用 evaluateJavaScript 推入; 推失败则整页 loadHTML 重画

var _WEB_BODY = `<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,maximum-scale=1,user-scalable=no">
<meta name="apple-mobile-web-app-capable" content="yes">
<title>缠论看盘</title>
<style>
*{box-sizing:border-box;-webkit-tap-highlight-color:transparent}
body{margin:0;padding:0 0 40px;background:#0e1116;color:#dfe4ea;
 font:14px/1.5 -apple-system,"PingFang SC","Helvetica Neue",sans-serif}
.wrap{max-width:760px;margin:0 auto;padding:8px}
/* ===== 顶部价格条 ===== */
#top{position:sticky;top:0;z-index:20;background:#151a22;border-bottom:1px solid #232a35;padding:8px 10px}
.trow1{display:flex;align-items:baseline;gap:8px;flex-wrap:wrap}
#topCode{font-weight:700;font-size:16px;color:#fff}
#topName{color:#8b96a5;font-size:13px}
#topPrice{font-size:26px;font-weight:700;color:#fff;margin-left:auto;
 font-variant-numeric:tabular-nums;transition:color .3s}
#topPrice.flash{color:#ffd93b}
#topChg{font-size:15px;font-weight:600;font-variant-numeric:tabular-nums}
#topChg.up{color:#e5484d}#topChg.dn{color:#2eb872}
#swBtn{margin-left:8px;padding:4px 9px;border-radius:8px;border:1px solid #2c3542;
 background:#1c222c;color:#9fb0c4;font-size:12px;font-weight:600;cursor:pointer}
#swBtn:active{background:#26303d}
#swBox{position:fixed;left:0;top:0;right:0;bottom:0;z-index:9999}
#swBox .swMask{position:absolute;left:0;top:0;right:0;bottom:0;background:rgba(0,0,0,.6)}
#swBox .swPanel{position:absolute;left:16px;right:16px;top:50%;transform:translateY(-50%);background:#151a22;border:1px solid #2c3542;border-radius:14px;padding:16px}
#swBox .swTitle{font-size:15px;font-weight:700;color:#e6edf5;margin-bottom:10px}
#swBox .swInput{width:100%;box-sizing:border-box;background:#0f131a;border:1px solid #2c3542;border-radius:10px;color:#e6edf5;font-size:20px;letter-spacing:3px;padding:10px 12px;text-align:center;font-family:ui-monospace,Menlo,monospace}
#swBox .swTip{font-size:11px;color:#6f8199;margin-top:8px;line-height:1.5}
#swBox .swErr{font-size:12px;color:#ff6b6b;margin-top:6px;min-height:16px}
#swBox .swRow{display:flex;gap:8px;margin-top:8px}
#swBox .swBtn2{flex:1;padding:10px 0;border-radius:10px;border:1px solid #2c3542;background:#1c222c;color:#9fb0c4;font-size:14px;font-weight:600}
#swBox .swBtn2.primary{background:#1f6feb;border-color:#1f6feb;color:#fff}
.trow2{display:flex;align-items:center;gap:8px;margin-top:5px;flex-wrap:wrap;font-size:11px;color:#8b96a5}
.live{display:inline-flex;align-items:center;gap:4px}
.live i{width:6px;height:6px;border-radius:50%;background:#2eb872;animation:bp 1.6s infinite}
.live.off i{background:#6b7280;animation:none}
.live.ok i{background:#2eb872;animation:bp 1.6s infinite}
.live.warn i{background:#e0a020;animation:none}
.live.bad i{background:#e04b4b;animation:none}
@keyframes bp{0%,100%{opacity:1}50%{opacity:.25}}
/* ===== 动作横幅 ===== */
#act{margin:8px 0;border-radius:12px;padding:11px 13px;font-size:15px;font-weight:700;
 border:1px solid #232a35;background:#151a22;display:flex;align-items:center;gap:9px}
#act .ic{font-size:20px;line-height:1}
#act.buy{background:#1b2a1e;border-color:#2f6b3f;color:#5fe08a}
#act.sell{background:#2b1c1c;border-color:#7a3030;color:#ff7b7b}
#act.warn{background:#2b2416;border-color:#7a5a20;color:#ffcf5c}
#act.hold{background:#1a2028;border-color:#2c3543;color:#9aa6b5}
#act.alert{animation:ablink 1s infinite}
/* ===== 持仓动作建议(holdAdvice) ===== */
#holdBox{margin:6px 0 2px;border-radius:12px;padding:10px 12px;font-size:13px;line-height:1.5;
  border:1px solid #2c3543;background:#151a22;display:none}
#holdBox.on{display:block}
#holdBox.sell{border-color:#7a3030;background:#2b1c1c}
#holdBox.warn{border-color:#7a5a20;background:#211d14}
#holdBox.hold{border-color:#2c3543;background:#151a22}
#holdBox .ht{font-weight:700;font-size:14px}
#holdBox.sell .ht{color:#ff7b7b}
#holdBox.warn .ht{color:#ffcf5c}
#holdBox.hold .ht{color:#dfe4ea}
#holdBox .hs{color:#8d99a8;font-size:12px;margin-top:3px}
#holdBox .hm{display:flex;flex-wrap:wrap;gap:4px 14px;margin-top:6px;font-size:11px;color:#8d99a8}
#holdBox .hm b{color:#c8d0da;font-weight:600}
@keyframes ablink{0%,100%{opacity:1}50%{opacity:.55}}
/* ===== 卡片 ===== */
.card{background:#151a22;border:1px solid #232a35;border-radius:12px;margin:8px 0;padding:10px 11px 12px}
.card h3{margin:0 0 9px;font-size:12.5px;font-weight:600;color:#8b96a5;letter-spacing:.6px;
 display:flex;align-items:center;gap:6px}
.card h3 b{color:#dfe4ea;font-size:13px}
/* ===== 价格地图 ===== */
#map{position:relative}
/* [FIX-MAPH] 高度不再写死 330px: 用 min() 按视口宽自适应, 保证纵向有足够像素画 K 线实体(小屏不低于 240, 大屏不超过 400)。 */
.pmap{position:relative;height:clamp(240px, 68vw, 400px);margin:2px 0 0;
  border-left:1px solid #2b3340;border-right:1px solid #232a35}
.pmap .grid{position:absolute;left:0;right:0;height:1px;background:#1b222c;pointer-events:none}
.pmap .glab{position:absolute;left:2px;transform:translateY(-50%);
  font-size:9px;color:#4b5563;font-variant-numeric:tabular-nums;pointer-events:none}
 /* [FIX-ZSBAND-R5] 中枢区间只保留填充(rgba(122,63,242,.14)), 不再画 border-top/bottom。
    原因: zsband 的下边界与「中枢下沿」那条 lv 虚线落在完全相同的 y 像素上,
    两段 1px 虚线叠在一起就成了 2px, 看起来比别的虚线粗一截(用户反馈)。 */
.pmap .zsband{position:absolute;left:0;right:0;background:rgba(122,63,242,.22);
  pointer-events:none;z-index:1}
.pmap .lv{position:absolute;left:0;right:0;height:0;transition:top .5s ease}
.pmap .lv i{position:absolute;left:0;height:2px;border-radius:1px}
.pmap .lv i.dash{height:0;border-top:1px dashed currentColor;border-radius:0;background:transparent !important}
.pmap .lv span{position:absolute;left:4px;font-size:11px;font-weight:600;
  top:-14px;white-space:nowrap;background:#151a22;
  padding:0 3px;border-radius:3px}
/* [GUTTER] 价位数字原先是 left:calc(50% - 4px) + translateX(-100%) + data-pin=r,
   被 pinRight 钉在可视区右端, 不透明深底正好压在右侧几根蜡烛上(用户第五轮反馈)。
   改为: 数字不画在画布内, 由 paintGutter() 统一画到 swbox 右侧固定竖条(.mgut)里。 */
.pmap .lv b{display:none}
.pmap .lv.hit{animation:hitpulse 1.2s infinite}
/* [TIER-1] 视觉分层: 三层字号/字重/层级分开, 让眼睛先看到动作层。 */
.pmap .lv.t2 span{font-size:10px;font-weight:500}
.pmap .lv.t3 span{font-size:9px;font-weight:400}
.pmap .lv.t2{z-index:2}
.pmap .lv.t3{z-index:1}
.pmap .lv.t1{z-index:3}
@keyframes hitpulse{0%,100%{opacity:1}50%{opacity:.4}}
/* [NOWL] 现价线: 用户拍板 白色细实线。原先 2px 纯白实线 z-index:6 整幅横穿把蜡烛全挡住(已废)。
   现为 1px 白色实线 + z-index:4, 层级仍在网格/中枢带之上、蜡烛(z-index:5)之下, 柱子画在线上面, 线在柱子间隙可见。 */
.pmap .nowline{position:absolute;left:0;right:0;height:0;border-top:1px solid rgba(255,255,255,.85);z-index:4;
 transition:top .45s ease}
/* [TAGB] 原为 background:#fff 不透明白块 + color:#151a22, z-index:7 且定位在图表正中,
   实测直接把中间 3~4 根蜡烛整个盖住(真机截图 603536 现价 9.81)。
   改为半透明深底 + 白字 + 细白边: 数字依旧清楚, 底下柱子能透出来。 */
/* [GUTTER] 现价价签也搬出画布: 画布内隐藏, 改画在右侧竖条里。
   上一轮把它从正中挪到右端(pinRight), 遮挡只是从中间转移到右侧, 治不了根。 */
.pmap .nowtag{display:none}
.pmap .nowtri{position:absolute;left:0;transform:translateY(-50%);z-index:7;width:0;height:0;border-top:5px solid transparent;border-bottom:5px solid transparent;border-right:8px solid rgba(255,255,255,.85)}
/* ===== 右侧价格竖条(新增): 价位数字与现价价签全部画在这里 ===== */
.mgut{position:absolute;right:0;top:0;width:46px;height:100%;pointer-events:none;z-index:9;overflow:hidden}
.mgut .g{position:absolute;right:2px;transform:translateY(-50%);font-variant-numeric:tabular-nums;
  font-size:10px;line-height:1.15;padding:0 3px;border-radius:3px;white-space:nowrap;
  background:rgba(16,20,27,.80);border:1px solid rgba(255,255,255,.10)}
.mgut .gnow{font-size:12px;font-weight:800;color:#fff;background:rgba(21,26,34,.88);
  border:1px solid rgba(255,255,255,.78);padding:1px 5px}
/* [VZOOM-OUT] 离群价标记: 不参与自动定标、不画横线, 只在竖条顶/底标指向 */
.mgut .gout{font-size:8.5px;color:#8A94A6;border:1px dashed rgba(138,148,166,.75);
  background:rgba(16,20,27,.72);opacity:.92;transform:none;line-height:1.05}
.mgut .goutUp{top:6px !important}
.mgut .goutDn{transform:none}
/* ===== [SWIPE] 价格地图 + 走势图 合并为横向滑动卡 ===== */
.swipe{padding:0 0 4px}
/* 横向连续滑动: 画布比容器宽, 手指拖多少就走多少, 无吸附无分页 */
.swipe .swbox{position:relative;overflow:hidden;touch-action:pan-y;-webkit-overflow-scrolling:touch}
/* [FIX4-A] 画布宽度改由变量 --sw-wide 控制(默认 200%), JS 侧 measure() 会校验实际像素宽并把偏差写回变量,
  避免「样式写 200% 但 JS 按别的基准推导坐标」这类隐性错位。 */
/* [FIX-SWWIDE] 原 200% 使画布宽=容器两倍, 加上高度只有 330px, 真机上表现为「又宽又扁、K线挤成一根窄柱」。
   改回 100%: 一屏放得下全部可见 K 线, 横滑交给 kz 缩放承担。 */
.swipe{--sw-wide:100%}
.swipe .swcanvas{position:relative;will-change:transform;width:var(--sw-wide)}
.swipe .swover{position:absolute;left:0;top:0;right:0;pointer-events:none;z-index:4}
.swipe .swbox::-webkit-scrollbar{display:none}
/* 画布宽度=容器宽的 SW_WIDE 倍, 超出部分靠横滑露出 */
.swipe .swsticky{position:sticky;left:0;right:0;top:0;z-index:12;pointer-events:none}
.swipe .swhead{display:flex;align-items:center;justify-content:space-between;margin:0 0 9px;}
.swipe .swhead h3{margin:0;font-size:12.5px;font-weight:600;color:#8b96a5;letter-spacing:.6px;display:flex;align-items:center;gap:6px}
.swipe .swhead h3 b{color:#dfe4ea;font-size:13px;font-weight:700}
/* ===== 走势图 ===== */
.trendwrap{position:absolute;left:0;top:0;right:0;pointer-events:none}
.trendwrap .tgrid{position:absolute;left:0;right:0;height:1px;background:#1b222c;}
.trendwrap .tnow{position:absolute;left:0;right:0;height:0;border-top:1px dashed #fff;opacity:.75;}
.trendwrap svg{position:absolute;left:0;top:0;overflow:visible;}
.trendwrap .tcap{position:absolute;right:2px;font-size:10px;color:#8b96a5;transform:translateY(-50%);background:#151b24;padding:0 2px;}
.trendwrap .tcapb{position:absolute;font-size:10px;color:#bd7fd4;transform:translateY(-50%);}
/* [FIX-LEGEND] 图例原为 flex-wrap 不限高: 手机上 8~10 条 legend 会换行成 3~4 排,
   把价格地图挤下去一大截(用户截图里图例占左下半屏)。
   改为: 单行不换行 + 横向可滚动 + 限高 18px, 想全看就横向拖。 */
.mapfoot{display:flex;flex-wrap:nowrap;gap:4px 10px;margin-top:7px;font-size:10px;color:#8b96a5;
  height:18px;line-height:18px;overflow-x:auto;overflow-y:hidden;white-space:nowrap;
  -webkit-overflow-scrolling:touch;scrollbar-width:none}
.mapfoot::-webkit-scrollbar{display:none}
.mapfoot em{flex:0 0 auto;white-space:nowrap}
.mapfoot em{font-style:normal;display:inline-flex;align-items:center}
.mapfoot em i{display:inline-block;width:12px;height:3px;border-radius:2px;margin-right:4px;vertical-align:middle}
.mapfoot em i.dot{width:8px;height:8px;border-radius:50%;background:transparent !important;box-sizing:border-box}
.mapfoot em i.ln{height:2px}
.mapfoot em i.zz{width:12px;height:10px;border-radius:2px;box-sizing:border-box}
/* ===== 表格 ===== */
table.tb{width:100%;border-collapse:collapse;font-variant-numeric:tabular-nums}
/* [SCAN-NARROW] 扫描候选表在手机窄屏的专用布局: 先保证不横向溢出, 再谈信息量。
   原因: 原七列(股票/现价/今日/5日/20日/成交额/门槛)在 360~400px 屏必超宽,
   门槛列被推到屏外, 成交额被压到只剩单位。改法: 六列 + 列车宽, 门槛变成股票格内的小角标。
   百分比不再带 % 号(表头已说明单位), 留出宽度给成交额。 */
.scanTb{table-layout:fixed;width:100%}
.scanTb th,.scanTb td{padding:6px 2px;font-size:12px;line-height:1.25;white-space:normal;overflow:hidden;text-overflow:clip;vertical-align:top}
.scanTb col.cName{width:32%}.scanTb col.cPx{width:13%}.scanTb col.cD1{width:14%}.scanTb col.cD5{width:14%}.scanTb col.cD20{width:14%}.scanTb col.cAmt{width:13%}
.scanTb th{font-size:10px;font-weight:600;text-align:right;white-space:nowrap}
.scanTb th:first-child{text-align:left}
.scanTb td{text-align:right}
.scanTb td.scName{text-align:left;white-space:normal;word-break:break-all;line-height:1.3}
.scanTb .scNm{display:block;font-size:12px;line-height:1.25;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.scanTb .scCd{font-size:10px;opacity:.5;margin-right:4px}
.scanTb .scGt{display:inline-block;font-size:10px;font-weight:600;padding:0 3px;border-radius:3px;background:rgba(255,255,255,.06);white-space:nowrap;line-height:1.5}
.scanTb td.scPx,.scanTb td.scAmt{white-space:nowrap;font-variant-numeric:tabular-nums}
.scanTb td.scAmt{font-size:11px}
.tb th,.tb td{padding:5px 3px;font-size:12px;border-bottom:1px solid #1c222c;white-space:normal;word-break:break-word}
.tb td.nw,.tb th.nw{white-space:nowrap}
.tb td.cellNote{white-space:normal;word-break:break-word;line-height:1.45}
.buysTb{table-layout:fixed;width:100%}
.buysTb col.cB{width:30%}
.buysTb col.cN{width:14%}
.buysTb col.cS{width:14%}
.buysTb col.cR{width:12%}
.buysTb col.cQ{width:12%}
.buysTb col.cT{width:18%}
.tb th{color:#8b96a5;font-weight:600;text-align:right;font-size:11px}
.tb td{text-align:right}
.tb th:first-child,.tb td:first-child{text-align:left}
.tb tr:last-child td{border-bottom:0}
/* 状态色 */
.ok{color:#5fe08a}.bad{color:#ff7b7b}.near{color:#ffcf5c}.mute{color:#6b7280}
.pk{color:#bd7fd4}
/* ===== 卖点 ===== */
.sellrow{display:flex;align-items:center;gap:8px;padding:6px 0;border-bottom:1px solid #1c222c;font-size:12.5px}
.sellrow:last-child{border-bottom:0}
.sellrow .nm{flex:1;min-width:0;overflow:hidden;text-overflow:ellipsis}
.sellrow .pv{font-weight:700;font-variant-numeric:tabular-nums}
.sellrow .dg{font-size:11px;width:52px;text-align:right}
/* 持仓块 */
.kv{display:flex;justify-content:space-between;padding:4px 0;font-size:12.5px;border-bottom:1px solid #1c222c}
.kv:last-child{border-bottom:0}
.kv span:first-child{color:#8b96a5}
.kv span:last-child{font-weight:700;font-variant-numeric:tabular-nums}
.kvcap{padding:6px 0;font-size:12.5px;border-bottom:1px solid #1c222c}
.kvcap:last-child{border-bottom:0}
.kvcap .k{color:#8b96a5;display:block;margin-bottom:3px}
.kvcap .v{font-weight:700;line-height:1.55;word-break:break-word;white-space:normal;font-variant-numeric:tabular-nums}
.bdList{margin:2px 0 8px;overflow-x:hidden}
.bdRow{display:flex;flex-wrap:wrap;align-items:center;gap:2px 6px;padding:3px 0;font-size:12px;border-bottom:1px dashed #1c222c}
.bdRow:last-child{border-bottom:0}
.bdTag{flex:0 0 auto;font-size:10.5px;padding:0 4px;border-radius:3px;background:#232b37;color:#8b96a5;white-space:nowrap}
.bdName{flex:1 1 auto;min-width:0;color:#d5dce6;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.bdPct{flex:0 1 auto;white-space:nowrap;font-variant-numeric:tabular-nums;color:#8b96a5}
.bdPct i{font-style:normal;margin-right:2px;font-size:10.5px;color:#6c7684}
.bdPct b{font-weight:700}
/* [KDJ-JUDGE-UI] 阶段二判定标签 */
.kdTag{flex:0 0 auto;font-size:10.5px;padding:0 5px;border-radius:3px;white-space:nowrap;margin-left:2px}
.kdYes{background:#123a26;color:#4ade80;font-weight:700}
.kdWait2{background:#3a2c12;color:#e0a33c;font-weight:700}
.kdNo{background:#2a2a2e;color:#8b8b93}
.kdNone{background:#232b37;color:#6c7684}
 .kdL2{background:#2c2038;color:#a78bfa}
.kdWait{background:#20262f;color:#5c6674}
.bdRow.bdTop{background:rgba(255,255,255,.04);border-radius:4px}
.bdHot{flex:0 0 auto;white-space:nowrap;font-size:9.5px;padding:0 3px;border-radius:3px;background:#7a2320;color:#ffd9d6;font-weight:700}
.bdTri{flex:0 0 auto;white-space:nowrap;font-size:9.5px;padding:0 3px;border-radius:3px;background:#123a2a;color:#7fe0b0;font-weight:700}
.bdLead{flex:0 1 auto;font-size:10.5px;color:#8b96a5;max-width:96px;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.hotBar{display:flex;flex-wrap:wrap;align-items:center;gap:8px;padding:8px 10px;margin:0 0 8px;border-radius:8px;background:linear-gradient(90deg,rgba(122,35,32,.28),rgba(122,35,32,.06));border-left:3px solid #c0392b}
.hotBarT{font-size:11.5px;color:#e8b4b0;font-weight:700;letter-spacing:.5px}
.hotItem{display:inline-flex;align-items:baseline;gap:4px}
.hotName{font-size:12.5px;color:#f0f4f9;font-weight:600}
.hotPct{font-style:normal;font-size:12px;font-weight:700;font-variant-numeric:tabular-nums}
.hotPct.up{color:#ff6b5e}
.empty{color:#6b7280;font-size:12.5px;padding:4px 0}
/* 底部提示 */
#foot{font-size:11px;color:#5c6675;text-align:center;padding:10px 8px 0;line-height:1.7}
/* 改C5: 常驻红条, sticky 在顶栏下方, 免滚动可见(foot 会被表格挤出可视区) */
#alertBar{display:none;position:sticky;top:0;z-index:60;background:#3a1418;border-bottom:1px solid #7a2530;color:#ff8080;font-size:12.5px;line-height:1.5;padding:7px 10px;word-break:break-all}
#alertBar .ab{display:flex;align-items:center;gap:8px}
#alertBar .abt{flex:1;min-width:0}
#alertBar .abb{flex:none;background:#7a2530;color:#ffe0e0;border:0;border-radius:5px;font-size:12px;padding:5px 10px;font-weight:700}
#alertBar .abx{flex:none;background:transparent;color:#a05661;border:0;font-size:16px;padding:0 4px}
</style>
</head>
<body>
<div id="top">
  <div class="trow1">
    <span id="topCode">--</span>
    <span id="topName"></span>
    <span id="topChg"></span>
    <span id="topPrice">--</span>
  </div>
  <div class="trow2">
    <span class="live" id="liveDot"><i></i><span id="liveTxt">连接中</span></span>
    <span id="upTime">--</span>
    <span id="stBadge"></span>
    <button id="swBtn" onclick="askSwitch()">换股</button>
    <button id="scanBtn" onclick="openScan()">扫描</button>
  </div>
</div>
<div id="alertBar"><div class="ab"><span class="abt" id="alertTxt"></span><button class="abb" type="button" onclick="alertRetry()">立即重试</button><button class="abx" type="button" onclick="alertHide()">×</button></div></div>
<div class="wrap">
  <div id="act" class="hold"><span class="ic">·</span><span id="actTxt">加载中…</span></div>
  <div id="holdBox"></div>
  <!-- [SWIPE] 价格地图 / 走势图 合并为一张卡, 左右滑动切换 -->
  <div class="card swipe">
    <div class="swhead" style="margin-bottom:6px"><h3>价格地图 <b id="mapHint"></b></h3></div>
    <div class="swbox" id="swbox">
      <div class="swcanvas" id="swcanvas">
        <div id="map"></div>
        <div id="trend" style="position:absolute;left:0;top:0;right:0;pointer-events:none"></div>
      </div>
      <div class="mgut" id="mgut"></div>
    </div>
    <div id="mapfoot" class="mapfoot"></div>
    <!-- [VP-DESC-2] 量能分布的事实描述: VP 横条图的文字注解, 灰字小一号, 常显不折叠。
         只罗列区间/最厚档/覆盖占比/现价定位四行数字, 不出结论、不进 levels[]、不参与买卖判定。
         数据由 vpDescribe(d.vp, d.price) 现算, price 用宿主注入的 d.price(盘中实时), 不用日K收盘。 -->
    <div id="vptxt" style="margin-top:7px;font-size:10px;line-height:1.55;color:#7f8b99;white-space:pre-line;display:none"></div>
  </div>
  <div class="card"><h3>选股扫描</h3><div id="scanBox"></div></div>
  <div class="card"><h3>盘口验真</h3><div id="flowl3"></div><div id="fvgbox" style="margin-top:6px"></div></div>
  <div class="card"><h3>买点状态</h3><div id="buys"></div></div>
  <div class="card"><h3>卖点状态</h3><div id="sells"></div></div>
  <div class="card"><h3>持仓与风控</h3><div id="pos"></div></div>
  <div class="card"><h3>结构</h3><div id="struct"></div></div>
  <div class="card"><h3>形态判据</h3><div id="types"></div></div>
  <div id="foot">收盘决策工具 · 盘中信号存活率低<br>结构不到位不做 · 到位但裸K不确认不买 · 无结构止损不做</div>
</div>

<script>
/* ================= 工具 ================= */
function $(id){return document.getElementById(id);}
function f2(x,d){ if(d===undefined)d=2; if(x===null||x===undefined||isNaN(x))return '--';
  return Number(x).toFixed(d); }
function sgn(x,d){ if(d===undefined)d=2; var v=f2(x,d); return (x>0?'+':'')+v; }
function esc(s){ return String(s==null?'':s).replace(/[&<>]/g,function(c){
  return c==='&'?'&amp;':c==='<'?'&lt;':'&gt;'; }); }

/* ================= 换股 ================= */
/* 点击顶栏「换股」: 弹出内置输入层, 校验 6 位代码后写入 window.__switch,
   Scriptable 侧轮询到后关闭 WebView 并用新代码重跑整条链路。
   之所以不用 prompt(): iOS WebView 里 prompt 常被禁用/无回调。 */
function askSwitch(){
  var old = ST.code || '';
  var box = document.createElement('div');
  box.id = 'swBox';
  box.innerHTML = '<div class="swMask"></div>'
    + '<div class="swPanel">'
    + '<div class="swTitle">切换股票</div>'
    + '<input id="swInput" class="swInput" type="tel" inputmode="numeric" maxlength="6" placeholder="输入 6 位代码" value="' + esc(old) + '">'
    + '<div class="swTip">如 601212 白银有色、600519 贵州茅台、000858 五粮液</div>'
    + '<div class="swErr" id="swErr"></div>'
    + '<div class="swRow"><button class="swBtn2" data-act="cancel" type="button">取消</button>'
    + '<button class="swBtn2 primary" data-act="go" type="button">确定</button></div>'
    + '</div>';
  document.body.appendChild(box);
  /* 事件委托: iOS WebView 里内联 onclick 可能被沙盒拦掉,
     这里在面板容器上统一监听 click + touchend, 只处理一次 */
  var fired = false;
  function dispatch(e){
    var t = e.target || e.srcElement;
    while(t && t !== box){
      if(t.getAttribute){
        var act = t.getAttribute('data-act');
        if(act){
          if(fired) return;
          fired = true;
          setTimeout(function(){ fired = false; }, 400);
          if(e.preventDefault) e.preventDefault();
          if(act === 'go') swGo();
          else swCancel();
          return;
        }
      }
      t = t.parentNode;
    }
  }
  box.addEventListener('click', dispatch, false);
  box.addEventListener('touchend', dispatch, false);
  var inp = $('swInput');
  if(inp){ try{ inp.focus(); inp.select(); }catch(e){}
    inp.addEventListener('keydown', function(e){ if(e.key==='Enter'){ if(e.preventDefault)e.preventDefault(); swGo(); } });
  }
}
function swCancel(){
  var b = $('swBox'); if(b && b.parentNode) b.parentNode.removeChild(b);
}
function swGo(){
  try { tr('swGo.click'); } catch (e0) {}
  var inp = document.getElementById('swInput');
  var raw = inp ? inp.value : '';
  var v = String(raw == null ? '' : raw).replace(/[^0-9]/g,'');
  var err = document.getElementById('swErr');
  if(v.length !== 6){
    if(err) err.textContent = '请输入 6 位数字代码(当前 ' + v.length + ' 位)';
    return;
  }
  if(err) err.textContent = '';
  var box = document.getElementById('swBox');
  if(box){ box.innerHTML = '<div class="swMask"></div><div class="swPanel">'
      + '<div class="swTitle">正在切换到 ' + esc(v) + '</div>'
      + '<div class="swTip" id="swTip">正在取数…</div>'
      + '<div id="swErrW" style="display:none;color:#ff5555;font-size:14px;font-weight:600;line-height:1.5;margin:8px 0 0;word-break:break-all;"></div>'
      + '<div class="swRow" id="swRowW" style="display:none;"><button class="swBtn2" data-act="cancel" type="button">关闭</button></div>'
      + '</div>'; }
  /* 版A: 前端自治。不再写任何 __switch 通道, 直接由本页 fetch+计算+渲染。
     超时兜底由 hsSwitch 内部负责(取数超时会回 swFail), 这里不再起 8s 自杀定时器。 */
  try{
    if(typeof window.hsSwitch === 'function'){ window.hsSwitch(v); }
    else { if(window.swFail) window.swFail('启动器未就绪, 请关闭页面重开'); }
  }catch(e){
    if(window.swFail) window.swFail(String((e&&e.message)||e));
  }
}

/* ===== 换股回调: 供宿主 evaluateJavaScript 调用 ===== */
window.swBusy = function(on){
  var t = document.getElementById('swTip');
  if(t){ t.textContent = on ? '正在取数…' : ''; t.style.color = ''; }
  if(on){
    var e = document.getElementById('swErrW') || document.getElementById('swErr');
    if(e){ e.textContent = ''; e.style.display = 'none'; }
    var row = document.getElementById('swRowW');
    if(row) row.style.display = 'none';
  }
};
window.swFail = function(msg){
  if(window.__swTmo){ clearTimeout(window.__swTmo); window.__swTmo = null; }
  var txt = '切换失败: ' + (msg||'未知');
  /* 优先写等待面板里的 swErrW(swGo 替换后只剩它), 退回输入面板的 swErr */
  var e = document.getElementById('swErrW') || document.getElementById('swErr');
  if(e){
    e.textContent = txt;
    e.style.color = '#ff5555';
    e.style.fontSize = '14px';
    e.style.lineHeight = '1.5';
    e.style.fontWeight = '600';
    e.style.margin = '8px 0 0';
    e.style.display = 'block';
    e.style.wordBreak = 'break-all';
    try{ e.scrollIntoView(false); }catch(_){}
  }
  var t = document.getElementById('swTip');
  if(t){ t.textContent = '失败, 原页面保留 · 请关闭后重试'; t.style.color = '#888'; }
  /* 把「关闭」按钮亮出来, 让用户自己决定何时关 */
  var row = document.getElementById('swRowW');
  if(row){ row.style.display = 'flex'; row.style.justifyContent = 'flex-end'; }
  /* 已移除 setTimeout(swCancel, 1800): 红字常驻, 不再 1.8 秒自动撤浮层 */
};

/* ================= 全局状态 ================= */
var ST = {
  code:'', name:'', price:0, prev:0, chgPct:0,
  map:null,       /* 地图渲染缓存: 价位分组, 用于平滑过渡 */
  lastKey:'',     /* 上次提醒指纹, 防重复轰炸 */
  alertAt:0,
  first:true
};
/* [FIX-MAPH] 与 .pmap{height:clamp(240px,68vw,400px)} 同步: 运行时按实际容器高度取, 取不到再退回 330。 */
  var MAP_H = 330;   /* [FIX-MAPH] 兜底值。实际高度由 [FIX-MAPH-RT] 运行时从 .pmap 的 clientHeight 读取回写 */

/* ================= 价格地图 ================= */
/* 数据约定:
   d.price  现价
   d.levels  [{p,label,tone,kind}]  tone: buy(绿) sell(红) ma(蓝) zs(紫) neutral(灰)
   d.zs      {zd,zg} 中枢区间, 可为 null
*/
/* [GUTTER] 把右侧价位数字 + 现价价签画到 swbox 的固定竖条(.mgut)里。
   该层在 swcanvas 之外, 所以不随画布左右平移, 也就永远不会压在蜡烛上。
   数据由 renderMap 末尾写入 window.__MGUT, 这里只负责排版。 */
function paintGutter(){
  var host = $("mgut");
  if(!host) return;
  var G = window.__MGUT;
  if(!G || !G.items){ host.innerHTML = ""; return; }
  var H = G.H || 420;
  var list = G.items.slice();
  /* 按 y 自上而下排, 便于做防重叠: 间距不足 13px 就往下推 */
  list.sort(function(a,b){ return a.y - b.y; });
  var GAP = 13, lastY = -999;
  var h = "";
  for(var i=0;i<list.length;i++){
    var it = list[i];
    var yy = Math.max(9, Math.min(H-4, it.y));
    if(yy - lastY < GAP) yy = lastY + GAP;
    if(yy > H-4) yy = H-4;
    lastY = yy;
    var st = "top:"+yy.toFixed(1)+"px;color:"+it.col+";";
    if(it.near) st += "font-weight:800;border-color:"+it.col+";";
    h += '<div class="g" title="'+esc(it.name)+'" style="'+st+'">'+f2(it.p,2)+'</div>';
  }
  /* 现价价签: 白底粗体, 放在最上层, 与画布内的 nowline 同高 */
  if(G.price>0){
    var py = Math.max(9, Math.min(H-4, G.py));
    h += '<div class="g gnow" style="top:'+py.toFixed(1)+'px">'+f2(G.price,2)+'</div>';
  }
  /* [VZOOM-OUT] 离群价: 不参与自动定标、不画在画布里, 只在这里标个指向。
     例: 移动止盈 14.93 远超现价, 以前它把画布撑成一条线。
     画法: 竖条顶部一个小三角 + 数值, 点一下(resetVZoom)回自动视窗。 */
  var _outs = (G.out && G.out.length) ? G.out : [];
  if(_outs.length){
    var _ov = (window.__VW && window.__VW.c>0) ? window.__VW.c : 0;
    var _above = [], _below = [];
    for(var _oi=0;_oi<_outs.length;_oi++){
      var _pv = Number(_outs[_oi]);
      if(!(_pv>0)) continue;
      if(_ov>0 && _pv < _ov) _below.push(_pv); else _above.push(_pv);
    }
    if(_above.length){
      _above.sort(function(a,b){return a-b;});
      h += '<div class="g gout goutUp" title="离群价位(不参与自动定标) '+esc(_above.join(' / '))+'" '
         + 'style="top:6px;color:#8A94A6;border-color:#8A94A6;font-size:8.5px;padding:0 3px;">↑'+f2(_above[0],2)+( _above.length>1 ? ('+'+(_above.length-1)) : '' )+'</div>';
    }
    if(_below.length){
      _below.sort(function(a,b){return b-a;});
      h += '<div class="g gout goutDn" title="离群价位(不参与自动定标) '+esc(_below.join(' / '))+'" '
         + 'style="top:'+(H-14).toFixed(1)+'px;color:#8A94A6;border-color:#8A94A6;font-size:8.5px;padding:0 3px;">↓'+f2(_below[0],2)+( _below.length>1 ? ('+'+(_below.length-1)) : '' )+'</div>';
    }
  }
  host.innerHTML = h;
}
window.paintGutter = paintGutter;
/* [GUT-AVOID] 右侧价位竖条(.mgut, 46px)是覆盖层, 画布内容必须在其左侧结束。
 横滑到底时画布右缘对齐可视区右缘(vw), 故 CX 最大百分比须 <= 1 - GUT/cw。
 这里按真实像素反算一个右余量百分比 R, 供两处 CX() 共用。 */
function __cxRightPct(){
  var box = document.getElementById("swbox");
  var cv  = document.getElementById("swcanvas");
  var vw = (box && box.clientWidth) || 0;
  var cw = (cv && cv.offsetWidth) || 0;
  if(!(vw > 0) || !(cw > 0)) return 2;
  var GUT = 46 + 8;            /* 46px 竖条 + 8px 呼吸(含蜡烛实体半宽余量) */
  var r = (GUT / cw) * 100;    /* 换算成占画布宽的百分比 */
  if(!(r > 0)) r = 2;
  if(r < 2) r = 2;
  if(r > 12) r = 12;
  return r;
};
function renderMap(d){
  var host = $("map");
  /* [FIX-MAPH-RT] MAP_H 原为全局定值 330, 而 .pmap 高度已改为 clamp(240px,68vw,400px),
     坐标若仍用 330 就会与容器错位(线画在框外或挤在框顶)。
     这里每帧读一次真实容器高度, 取不到才退回 330, 并回写全局给 paintGutter 用。 */
  try{
    var _pmb = host && host.parentNode && host.parentNode.className && host.parentNode.className.indexOf("pmap")>=0 ? host.parentNode : null;
    if(!_pmb){ _pmb = document.getElementById("pmapBox"); }
    var _hReal = _pmb ? _pmb.clientHeight : 0;
    if(_hReal > 80){ MAP_H = _hReal; }
  }catch(_eMH){}
  var lv = (d.levels||[]).filter(function(x){ return x.p>0; });
  if(!d.price && !lv.length){ host.innerHTML='<div class="empty">暂无可绘制的价位</div>'; return; }

  /* --- 60日收盘价: 并入同一 Y 轴, 这样折线才能真叠在地图上 --- */
  var kl = (d && d.kline) ? d.kline : [];
  var pts = [], i;
  for(i=0;i<kl.length;i++){
    var b0 = kl[i]; if(!b0) continue;
    var c0 = Number(b0.c); if(!(c0>0)) continue;
    /* [CANDLE] 蜡烛需要开/高/低。数据由宿主 kline 注入提供(o/h/l), 缺了就退成只用收盘的单点。
       高低于收盘价纠正(个别接口高低失真): 高不高于实体顶, 低不低于实体底。 */
    var o0 = Number(b0.o), h0 = Number(b0.h), l0 = Number(b0.l);
    var hasHL = (h0>0 && l0>0);
    if(hasHL){
      if(!(o0>0)) o0 = c0;
      if(h0 < (o0>c0?o0:c0)) h0 = (o0>c0?o0:c0);
      if(l0 > (o0<c0?o0:c0)) l0 = (o0<c0?o0:c0);
      if(l0 <= 0) hasHL = false;
    }
    pts.push({ d:String(b0.d||""), o:hasHL?o0:c0, h:hasHL?h0:c0, l:hasHL?l0:c0, c:c0, hasHL:hasHL });
  }
  var haveLine = pts.length>=2;

  /* --- 计算价格区间: 覆盖所有价位 + 现价 + 60日收盘, 上下各留 8% ---
     [VZOOM] 纵向视窗: 引入 __VW = {c:中心价, h:半幅} 作为「价格轴视窗」。
     规则: 离群值(移动止盈 14.93 之类, 离现价过远的线)不参与自动定标,
     否则 span 被撑到 10 以上, 4.4~7.7 的真实成交区只占画布一小条, K 线挤成一点(用户反馈“太小/别扭”)。
     离群值仍在右侧竖条(paintGutter)留标记, 只是不进画布区间。
     用户手动缩放后(__VW.manual=1)以用户视窗为准, 不再被自动定标覆盖。 */
  var lo=Infinity, hi=-Infinity;
  for(i=0;i<lv.length;i++){ if(lv[i].p<lo)lo=lv[i].p; if(lv[i].p>hi)hi=lv[i].p; }
  if(d.price>0){ if(d.price<lo)lo=d.price; if(d.price>hi)hi=d.price; }
  if(d.zs){ if(d.zs.zd>0&&d.zs.zd<lo)lo=d.zs.zd; if(d.zs.zg>0&&d.zs.zg>hi)hi=d.zs.zg; }
  /* [V05-REPLACE] 我的止盈/止损线参与 Y 轴区间计算, 但 [VZOOM] 起改为「近的先算, 远的进离群池」。
     为什么: 移动止盈 14.93 离现价 4.67 有 220%, 无条件纳入会把 span 撑到 10+, 把有效区压成一条细缝。
     策略: 先收集全部线到 _hlAll, 等下面按「现价 ± 有效区」判定哪些算离群, 只把非离群的并进 lo/hi。 */
  var _hlAll=[];
  if(d.holdLine){
    var _hlKeys=["tp","stop","tp2","tp3","trail","stopTier"];
    for(i=0;i<_hlKeys.length;i++){
      var _hv=Number(d.holdLine[_hlKeys[i]]);
      if(_hv>0) _hlAll.push(_hv);
    }
  }
  /* [FIX-YWINDOW] 蜡烛全画, 但 Y 轴只用“近期窗口”的收盘价定标。
     原因: 60 根蜡烛常跨越一整轮大跌(601212: 8 月最高 7.68 -> 现价 4.97),
     历史极值把 Y 轴撑到 4.185~7.885, 近 10 根 4.44~5.30 的有效区间
     只占画布底部约 20%, 三条买入线 y=330/349/378 挤成一堆分不开。
     解法: 不删任何蜡烛数据(仍全画), 只用最近 YWIN 根的 close 参与 lo/hi;
     超出窗口的蜡烛在绘制时钳到画布上下缘(见下方 [CANDLE-CLAMP])。 */
  var YWIN = 20;
  var visFrom = (haveLine && pts.length>YWIN) ? (pts.length-YWIN) : 0;
  if(haveLine){ for(i=visFrom;i<pts.length;i++){ if(pts[i].c<lo)lo=pts[i].c; if(pts[i].c>hi)hi=pts[i].c; } }
  if(!isFinite(lo) || !isFinite(hi)){
    var pr = (d.price>0)? d.price : 10;
    lo = pr*0.94; hi = pr*1.06;
  }
  var span = hi-lo;
  if(!(span>0)){ span = Math.max(hi*0.02, 0.02); lo=hi-span/2; hi=lo+span; }
  /* [FIX-YWINDOW-GUARD] 安全阀: 若窗口定标后把任一条 levels 线/现价挤出画布,
     则回退为全量 close 定标 —— 宁可蜡烛挤一点, 也不能让关键价位看不见。 */
  /* [FVG-YAXIS] FVG 缺口边界必须进 Y 轴区间, 否则缺口带被画到画布外看不见 */
  var _fvgNeed=[];
  if(d.fvg && d.fvg.length){
    for(i=0;i<d.fvg.length;i++){
      var _gi = d.fvg[i];
      if(!_gi) continue;
      var _gf2 = Number(_gi.from), _gt2 = Number(_gi.to);
      if(_gf2>0) _fvgNeed.push(_gf2);
      if(_gt2>0) _fvgNeed.push(_gt2);
    }
  }
  /* [VZOOM] ===== 纵向视窗定标 =====
     目标: 打开即让 K 线填满画布, 而不是被 14.93 这种远端线撑成一条缝。
     三级取舍:
       1) 基准区间 base: 现价 + 近期 close + levels + FVG, 先算出来;
       2) 离群判定: 任何价位离 base 中位数超过 OUT_MULT 倍的 base 半幅, 移出初始视窗,
          只在右侧竖条留标记(paintGutter 用 __MGUT.items, 不受画布区间限制);
       3) 用户在界面上捏合/拖动过(manual=1), 则沿用用户视窗, 不再自动定标。
     这样自动看得到全貌, 手动又拉得动, 两者不打架。 */
  var _baseSet=[];
  for(i=0;i<lv.length;i++){ if(lv[i].p>0) _baseSet.push(lv[i].p); }
  for(i=0;i<_fvgNeed.length;i++){ _baseSet.push(_fvgNeed[i]); }
  if(d.price>0) _baseSet.push(d.price);
  /* [FIX-KLINE-IN-SCALE] 旧版只把收盘价 c 灌进定标, 但绘制用的是 h/l(含影线)。
     结果定标区间比实际要画的蜡烛更窄, 影线被顶到画布外。这里改为灌 h/l 区间端点。 */
  if(haveLine){ for(i=visFrom;i<pts.length;i++){ _baseSet.push(pts[i].c); if(pts[i].hasHL){ _baseSet.push(pts[i].h); _baseSet.push(pts[i].l); } } }
  if(!_baseSet.length) _baseSet.push((d.price>0)?d.price:10);
  _baseSet.sort(function(a,b){return a-b;});
  var _bn = _baseSet.length;
  var _bMid = _baseSet[Math.floor(_bn/2)];
  var _bLo = _baseSet[0], _bHi = _baseSet[_bn-1];
  /* [VZOOM-PCT] 离群判定必须用「分位区间」而不是「极值区间」。
     教训: 最初 _bHalf 取 (_bHi-_bLo)/2, 但 _bHi 本身就被 14.93 撑高,
     于是半幅=5.25、阈值=_bHalf*2.2=11.55, 14.93 离中位数 5.64 只有 9.29,
     判不出离群 -> 整段改造全部失效(实测 4.43~7.68 仍只占画布 27%)。
     改用四分位区间(IQR)做主体幅度: 对离群值免疫, 一个 14.93 改不了 Q1/Q3。 */
  var _q = function(f){ var k = Math.min(_bn-1, Math.max(0, Math.round(f*(_bn-1)))); return _baseSet[k]; };
  var _q1 = _q(0.25), _q3 = _q(0.75);
  var _iHalf = Math.max((_q3-_q1)/2, _bMid*0.01);   /* 主体半幅: 免疫离群 */
  var _bHalf = _iHalf;

  /* 离群阈值: 离中位数超过「主体半幅 × OUT_MULT」判定为离群。
     OUT_MULT 取 3.0: 相当于「比主体一半再远 3 倍」, 正常价位(现价±30%以内)不会被误杀。 */
  var OUT_MULT = 4.5;   /* [VZOOM-TUNE] 实测 3.0 会把 FVG 6.37~6.75 与 POC 6.94 误杀,
                           而这些是本股真实的「上方压力区」, 必须画出来。
                           放宽到 4.5: 只把真远端(14.93 这类离现价 200%+)剔出去。 */
  var _outLimit = Math.max(_iHalf * OUT_MULT, _bMid*0.30);   /* 再兜一个 30% 地板, 防主体过窄误杀 */
  /* [VZOOM-KEEP] 保护名单: FVG 边界必须在画布内(否则缺口带消失, 相当于丢信息),
     现价附近 35% 内的价位一律不判离群。只有真的「离现价远到画不进来」的才剔。 */
  /* [FIX-KEEPSET] 旧版把全部 FVG 边界无条件豁免离群判定, 结果是: 只要有一个远端缺口
     (本例 6.37~6.75, 离现价 +36%~+45%), 视窗就被撑到 6.94, 而 109 根近期 K 线只有 6% 高。
     FVG 是「压力区背景」, 不该跟 K 线抢同一个纵轴。
     新口径: 不再豁免, 一律走离群判定; 被剔出的缺口在画布边缘画压边色带 + 竖条标 ↑。
     _keepSet 保留为空对象, 仅为兼容旧引用。 */
  var _keepSet = {};
  var _isOut = function(v){
    if(_keepSet[String(v)]) return false;
    if(d.price>0 && Math.abs(v-d.price)/d.price < 0.35) return false;
    return Math.abs(v-_bMid) > _outLimit;
  };

  /* 把 lv / fvg / holdLine 里非离群的价位并进视窗; 离群的记进 _outList 供竖条标注 */
  /* [FIX-NEEDINIT] 初值本来就是 _bLo/_bHi, 而 _bSet 含 lv 全部条目(含 14.93 这类离群价),
     于是离群判定形同虚设: _needPush 只能抬高 _needHi, 判出离群也降不回来,
     实测 601212 真实数据 hi 被顶到 15.77, K 线只在底部占 6%。
     改法: 初值给 ±Infinity, 视窗完全由非离群价累积; 极端情况(全离群)下面有兜底。 */
  var _outList=[];
  var _needLo=Infinity, _needHi=-Infinity, _needAny=false;
  var _needPush = function(v){
    if(!(v>0)) return;
    if(_isOut(v)){ _outList.push(v); return; }
    _needAny = true;
    if(v<_needLo) _needLo=v;
    if(v>_needHi) _needHi=v;
  };
  for(i=0;i<lv.length;i++){ _needPush(lv[i].p); }
  /* [FIX-FVG-PAIR] FVG 有上下两条边界, 必须成对进出视窗。
     旧口径逐条 _needPush: 6.37 留在窗内、6.75 被剔离群 -> 缺口带缺一半, 语义损坏。
     新口径: 一对里只要有一个被判离群, 整对一起进离群池(竖条标 6.37/6.75), 一起压边显示。 */
  for(i=0;i<_fvgNeed.length;i+=2){
    var _fa=_fvgNeed[i], _fb=(i+1<_fvgNeed.length)?_fvgNeed[i+1]:_fa;
    if(_isOut(_fa) || _isOut(_fb)){ _outList.push(_fa); if(_fb!==_fa) _outList.push(_fb); continue; }
    _needPush(_fa); if(_fb!==_fa) _needPush(_fb);
  }
  for(i=0;i<_hlAll.length;i++){ _needPush(_hlAll[i]); }
  /* [FIX-KLINE-NEED] K 线高低也要进视窗, 否则蜡烛被画到画布外。
     只取 visFrom 之后的(近期窗口), 远端老 K 线已经由上面的 clamp/跳过处理。 */
  if(haveLine){ for(i=visFrom;i<pts.length;i++){ if(pts[i].hasHL){ _needPush(pts[i].h); _needPush(pts[i].l); } } }
  if(d.price>0) _needPush(d.price);

  /* [FIX-OUTDEDUP] 离群池会有重复项: lv 路径(_needPush)与 FVG 成对路径各推一次, 14.93 还会被 _hlAll 再推一次。
     竖条只显示前几个+计数, 重复会挤掉真正不同的价位, 这里按数值去重。 */
  (function(){ var _seen={}, _uniq=[]; for(var _i=0;_i<_outList.length;_i++){ var _v=_outList[_i]; var _k=String(_v); if(_seen[_k]) continue; _seen[_k]=1; _uniq.push(_v); } _outList=_uniq; })();
  /* [FIX-VPAD] 视窗上下各留 6% 余量: 否则近 20 根最高/最低正好压在画布顶/底边, 蜡烛贴边发糊。 */
  if(_needHi>_needLo){ var _pad=(_needHi-_needLo)*0.06; _needLo-=_pad; _needHi+=_pad; }
  /* 视窗最终取值: 优先用户手动视窗, 否则自动
     [VZOOM-STATE] 状态存在 window.__VW 上, 供手势层与重绘共用:
       c = 中心价, h = 半幅, autoLo/autoHi = 自动定标结果(双击复位用) */
  var _pc = (d.price>0)? d.price : _bMid;
  var _autoLo = _needLo, _autoHi = _needHi;
  if(!(_autoHi>_autoLo)){ _autoLo=_pc*0.98; _autoHi=_pc*1.02; }
  /* 自动区间过窄时给个最小幅度, 避免 1 分钱的波动撑满全屏 */
  var _autoSpan = _autoHi-_autoLo;
  var _minSpan = Math.max(_pc*0.02, 0.02);
  if(_autoSpan < _minSpan){ var _mid0=(_autoLo+_autoHi)/2; _autoLo=_mid0-_minSpan/2; _autoHi=_mid0+_minSpan/2; }

  var _vwPrev = window.__VW || null;
  var _manual = !!(_vwPrev && _vwPrev.manual);
  if(_manual){
    lo = _vwPrev.c - _vwPrev.h;
    hi = _vwPrev.c + _vwPrev.h;
  }else{
    lo = _autoLo; hi = _autoHi;
  }

  var pad = (hi-lo)*0.08; lo-=pad; hi+=pad; span=hi-lo;

  /* [VZOOM-STATE] 记录视窗, 供手势层读写。autoLo/autoHi 存 pad 前值, 复位用 */
  window.__VW = {
    c:(lo+hi)/2, h:(hi-lo)/2,
    autoLo:_autoLo, autoHi:_autoHi,
    autoC:(_autoLo+_autoHi)/2, autoH:(_autoHi-_autoLo)/2,
    manual:_manual,
    out:_outList, mid:_bMid, H:MAP_H
  };

  function y(v){ return (hi-v)/span*MAP_H; }

  /* --- 网格: 选一个好看的步长, 约 7 档 --- */
  var rawS = span/7, mag = Math.pow(10, Math.floor(Math.log(rawS)/Math.LN10));
  var norm = rawS/mag, step;
  if(norm<=1)step=1; else if(norm<=2)step=2; else if(norm<=2.5)step=2.5;
  else if(norm<=5)step=5; else step=10;
  step*=mag;

  var h = '<div class="pmap" id="pmapBox">';
  var gl = Math.ceil(lo/step)*step;
  for(; gl<=hi; gl+=step){
    h += '<div class="grid" style="top:'+y(gl).toFixed(1)+'px"></div>';
    var gy = Math.max(8, Math.min(MAP_H-8, y(gl)));
    h += '<div class="glab" style="top:'+gy.toFixed(1)+'px">'+f2(gl, gl<10?2:1)+'</div>';
  }

  /* --- 中枢带(数据层给的) --- */
  if(d.zs && d.zs.zd>0 && d.zs.zg>0 && d.zs.zg>d.zs.zd){
    var yt=y(d.zs.zg), yb=y(d.zs.zd);
    /* [C-ZS-5] 失效中枢: 填充块改灰色虚线框、不填色, 防止被误认成当前有效震荡区 */
    var _zbOff = (d.zs.valid === false);
    var _zbStyle = _zbOff
      ? ('background:none;border-top:1px dashed rgba(154,165,177,.55);border-bottom:1px dashed rgba(154,165,177,.55)')
      : '';
    h += '<div class="zsband" style="top:'+yt.toFixed(1)+'px;height:'+(yb-yt).toFixed(1)+'px;'+_zbStyle+'"></div>';
  }

  /* --- [FVG-MAP] FVG 缺口区间带: 画在中枢带之后、价位线之前 ---
     口径: 只画未填满的缺口(fillPct<100), 区间 = [from, to]。
     向上缺口(up)用绿色(支撑侧), 向下缺口用红色(压力侧), 与 A 股涨跌色一致。
     为什么画成带而不是线: 缺口本质是一段价格区间, 画线会退化成两条普通价位线,
     失去「这段没人成交过」这一语义。
     Y 轴已在上方 [FVG-YAXIS] 纳入缺口边界, 这里只负责画。 */
  if(d.fvg && d.fvg.length){
    for(i=0;i<d.fvg.length;i++){
      var _g = d.fvg[i];
      if(!_g) continue;
      var _gf = Number(_g.from), _gt = Number(_g.to);
      if(!(_gf>0) || !(_gt>0) || !(_gt>_gf)) continue;
      var _gy1 = y(_gt), _gy2 = y(_gf);
      /* [VZOOM-CLAMP] 纵向缩放后缺口可能落在视窗外: 先夹到 [0,MAP_H] 再算高,
         否则 top 为负数、height 超出画布, 会出现一条盖住标题区的色块。
         夹完完全在窗外(高<=0)就整段不画。 */
      /* [FIX-EDGEBAND] 缺口整个落在视窗外时, 旧版 continue 直接丢弃 -> 图上完全没有这个缺口。
         新口径: 不丢, 改为在画布顶部/底部画一条压边色带, 竖条同时标 ↑, 一点纵轴空间都不占。 */
      var _gcol0 = _g.up ? '#00E676' : '#FF3D5A';
      if(_gy2 < 0){
        h += '<div class="fvgband" style="position:absolute;left:0;right:0;top:0;height:3px;background:'+_gcol0+';opacity:.55;z-index:4"></div>';
        continue;
      }
      if(_gy1 > MAP_H){
        h += '<div class="fvgband" style="position:absolute;left:0;right:0;top:'+(MAP_H-3)+'px;height:3px;background:'+_gcol0+';opacity:.55;z-index:4"></div>';
        continue;
      }
      if(_gy1 < 0) _gy1 = 0;
      if(_gy2 > MAP_H) _gy2 = MAP_H;
      var _gh = Math.max(1, _gy2-_gy1);
      var _gcol = _g.up ? '#00E676' : '#FF3D5A';
      /* 已部分填充的缺口: 减淡透明度, 让「还剩多少没填」一眼可见 */
      var _gop = (_g.fillPct>0 ? 0.10 : 0.16);
      h += '<div class="fvgband" style="position:absolute;left:0;right:0;top:'+_gy1.toFixed(1)+'px;height:'+_gh.toFixed(1)+'px;'
         + 'background:'+_gcol+';opacity:'+_gop+';border-top:1px solid '+_gcol+';border-bottom:1px solid '+_gcol+'"></div>';
      /* 只在带宽足够(>=6px)时才标文字, 否则两条虚线挤在一起看不清 */
      if(_gh>=6){
        h += '<div style="position:absolute;right:52px;top:'+(_gy1+1).toFixed(1)+'px;font-size:9px;color:'+_gcol
           + ';opacity:.85;line-height:1">FVG '+_gf.toFixed(2)+'~'+_gt.toFixed(2)+'</div>';
      }
    }
  }

  /* --- 价位线: 同价±0.6% 合并成一行 --- */
  lv.sort(function(a,b){ return b.p-a.p; });
  var groups=[], cur=null;
  for(i=0;i<lv.length;i++){
    var it=lv[i];
    /* [FIX-MERGE] 只在同一 tone 内合并: 中枢(zs)与均线(ma)即使价格几乎相同也各画各的,
       否则 zs 会抢走 ma 的颜色(MA10变紫), 两条 1px 线还会叠成 2px(中枢下沿变粗)。 */
    var _sameTone = cur && (cur.items[0].tone||"neutral")===(it.tone||"neutral");
    if(cur && _sameTone && Math.abs(cur.p-it.p)/cur.p<=0.006){ cur.items.push(it); }
    else { cur={p:it.p, items:[it]}; groups.push(cur); }
  }
  var toneColor = {buy:"#00E676", sell:"#FF3D5A", ma:"#29B6F6", zs:"#C77DFF", zsOff:"#7E8A99", neutral:"#9AA5B1"};
  /* [TIER-1] 视觉分层(第一阶段, 纯减法): 不再把所有价位线平铺成同一档粗细与透明度。
     1 = 动作层: 现在就照着做的那几条(档位触发/止损、我的止盈止损、结构止损、移动止盈) —— 实线满色带文字。
     2 = 次位层: 有意义但非当下动作(MA5/10/20、中枢上下沿、止盈二/三档、卖点目标) —— 淡虚线，文字保留。
     3 = 参考层: 背景参考(若买·触发/止损) —— 极淡虚线，默认只留数值不堆文字。
     分层只改画法，不改任何决策数值；levels[] 一条不删。 */
  var KIND_TIER = {
    /* [TIER-2] 只看“该照着做的”与“不用管的”两类:       t1 = 真正要执行的价位(我的止损/结构止损/止损档位/我的止盈)       t2 = 候选与结构(档位触发/档位止损/中枢/均线) —— 屏幕占比最大, 必须压下去       t3 = 参考(若买/止盈第二三档/移动止盈/目标) */
    stop:1, stopstruct:1, tierstop:1, tp:1,
    /* [FIX-SUP-TIER] sup = 买入侧关键支撑位(levels 里 kind:'sup', tone:'buy'),
       是“到位就照着买”的动作层价位, 必须与 stop/tp 同级用实线满色。
       此前表中无 sup 键 -> __tierOf 返默认 2 -> 三条买入支撑线画成淡虚线 0.5, 看不清。 */
    sup:1,
    bt:2, bs:2, ma:2, zs:2, zsOff:2,
    reft:3, refs:3, tp2:3, tp2b:3, tp3b:3, tgt:3, trail:3,
    chandelier:2
  };
  function __tierOf(kinds){
    var t = 9;
    for(var _k=0;_k<kinds.length;_k++){
      var v = KIND_TIER[kinds[_k]];
      if(v && v<t) t=v;
    }
    return t===9 ? 2 : t;
  }
  /* 标签纵向夹取上限: 上沿不进入标题区, 下沿不出画布 */
  var LAB_MIN = 18, LAB_MAX = MAP_H - 4;
  /* [VZOOM-SKIP] 离群价(如移动止盈 14.93)不参与自动定标, 但当它仍出现在 groups 里时
     yy 会被 Math.max(LAB_MIN, ...) 夹到画布顶边, 于是在顶边残留一条横线。
     口径: 离群价不画线, 只在右侧竖条标 ↑14.93。判定看 __VW.out 是否含该价(容忍 0.001)。 */
  var _outArr = (window.__VW && window.__VW.out) ? window.__VW.out : [];
  function __isOutPrice(_p){
    for(var _j=0;_j<_outArr.length;_j++){
      if(Math.abs(Number(_outArr[_j]) - Number(_p)) < 0.001) return true;
    }
    return false;
  }
  for(i=0;i<groups.length;i++){
    var g=groups[i];
    /* [VZOOM-SKIP] 离群价整组跳过, 不在画布上留横线 */
    if(__isOutPrice(g.p)) continue;
    var tones = g.items.map(function(x){return x.tone||"neutral";});
    var main = tones.indexOf("sell")>=0 ? "sell" : (tones.indexOf("buy")>=0 ? "buy"
             : (tones.indexOf("zsOff")>=0 ? "zsOff" : (tones.indexOf("zs")>=0 ? "zs" : (tones.indexOf("ma")>=0 ? "ma" : "neutral"))));
    var col = toneColor[main];
    var kinds = g.items.map(function(x){return x.kind||"";});
    /* 中枢上下沿用紫色虚线, 均线(MA5/10/20)用橙色虚线, 两者分色分层,
       避免同色虚线混成一片看不出哪条是中枢边界。 */
    var hasZs = kinds.indexOf("zs")>=0;
    var hasMa = kinds.indexOf("ma")>=0;
    var isDash = (hasZs || hasMa);
    var DASH_ORANGE = "#FFA733";
    var DASH_PURPLE = "#C77DFF";
    /* [C-ZS-5] 失效中枢线改灰虚线, 与有效中枢的紫虚线区分 */
    var ZS_OFF_GRAY = "#7E8A99";
    var _isOffZs = (tones.indexOf("zsOff")>=0);
    if(isDash) col = _isOffZs ? ZS_OFF_GRAY : (hasZs ? DASH_PURPLE : DASH_ORANGE);
    var names = g.items.map(function(x){return x.label;}).join(" / ");
    var yy = y(g.p);
     var yyL = Math.max(LAB_MIN, Math.min(LAB_MAX, yy));
    var dist = (d.price>0)? Math.abs(g.p-d.price)/d.price : 1;
     /* [FIX-W2] 原先 w 按距现价远近取 42/55/70/85/100 档, 任何线画到档位就断,
        在屏上表现为右侧空一截、看着像没画完(用户反馈: 止损线拖到最右也是断的)。
        线在这里的语义就是“这条价位横跨个图”, 统一拉到 100%;
        右侧价格数字 <b> 自带 #151a22 不透明底, 不会被线压住, 无需再留档位。 */
     var w = 100;
    /* [TIER-1] 该组属于第几层(取组内最靠动作的那一条) */
    var _tier = __tierOf(kinds);
    var hit = dist<=0.008 ? " hit":"";
     /* [FIX-W2] 实线透明度原来是 w/100, w 改成一律 100% 后会变成 1.0(过重)。
        改固定档: 虚线 .95 / 实线 .85 / 贴近现价的关键线 1.0, 保证层次不乱。 */
     /* [TIER-1] 三层落成三档画法 */
     var _tcls = (_tier===1?" t1":(_tier===3?" t3":" t2"));
     var _top = (_tier===1?1:(_tier===3?0.26:0.5));
     h += '<div class="lv'+hit+_tcls+'" style="top:'+yyL.toFixed(1)+'px">';
     /* [TIER-1] 第2/3层一律画虚线并降透明度, 动作层(t1)保留实线满色; 贴近现价的动作线才脉冲提亮 */
     h += '<i'+(isDash||_tier>=2?' class="dash"':'')+' style="width:'+w+'%;background:'+col+';color:'+col+';opacity:'+((hit&&_tier===1)?1:_top)+'"></i>';
     /* [TIER-2] 文字同步降透明度, 否则左侧一排文字仍是一片同亮度 */
     h += '<span style="color:'+col+';opacity:'+(_tier===1?1:(_tier===3?0.3:0.55))+'">'+esc(names)+'</span>';
     h += '<b data-pin="r" style="color:'+col+'">'+f2(g.p,2)+'</b>';
     h += '</div>';
  }

  /* ===== 叠加层: 60日收盘折线, 直接用同一套 y() 坐标 ===== */
  if(haveLine){
    var n = pts.length;
    var CXW = 200;
    /* [GUT-AVOID] 折线/蜡烛横向: 左留 2% 给网格标签, 右留 __cxRightPct() 百分比
       避让右侧 46px 价位竖条, 使最右一根蜡烛不被遮挡。 */
    var _cR = __cxRightPct();
    var _cSpan = 96 - (_cR - 2);
    if(_cSpan < 70) _cSpan = 70;
    function CX(k){ return 2 + (k/(n-1))*_cSpan; }
    /* [CANDLE] 原先是 <svg preserveAspectRatio="none"> 画的 60 日收盘折线,
       非等比拉伸会把细线拉粗细不均, 更画不出实体与影线。
       改为 HTML 绝对定位逐根画蜡烛: 每根 = 一条影线(1px 竖条) + 一个实体(竖条)。
       颜色沿用 A 股习惯: 涨红 #ff5470 / 跌绿 #2ee6a0 / 平灰 #7E8A99。 */
    var hExtra = "";   /* HTML 图元(蜡烛/极值正圆)暂存, 延后拼到最上层 */
    /* [CANDLE-W] 实体宽 0.62 -> 0.34: 60 根挤在画布里实体相邻粘连, 真机看着像 25 根的粗柱。
       影线宽度单独算: 原先影线直接复用实体的 cwPct, 两者一样粗,
       靠 opacity .85/.95 区分肉眼根本看不出, 所以上下影线全变成了粗柱。 */
    var CW = 0.34;     /* 实体宽度占单根间距的比例 */
    /* [GUT-AVOID] 分母改用 _cSpan(实际横向跨度), 否则避让后蜡烛实体宽于间距, 最右一根外溢压到竖条 */
    var cwPct = (n>1) ? (_cSpan/(n-1))*CW : 0.6;
    if(cwPct < 0.22) cwPct = 0.22;
    var bwPct = cwPct * 0.22;   /* 影线宽度: 实体的 22%, 就是一根细线 */
    var upC = "#ff5470", dnC = "#2ee6a0", eqC = "#7E8A99";
    for(i=0;i<n;i++){
      var Q = pts[i];
      if(!Q.hasHL) continue;
      var col = (Q.c>Q.o) ? upC : (Q.c<Q.o ? dnC : eqC);
      var yH = y(Q.h), yL = y(Q.l);
      var yT = y(Q.c>Q.o?Q.c:Q.o), yB = y(Q.c>Q.o?Q.o:Q.c);
      /* [CANDLE-CLAMP] Y 轴改用近期窗口定标后, 窗口外的老蜡烛会被算到画布外。
         不删数据、也不让它溢出画布: 整体夹到 [0, MAP_H]。
         高位蜡烛只在顶部留一小截(顶=0), 低位蜡烛在底部留一小截(底=MAP_H),
         这样“历史在哪里”仍能看出来, 但不再挤压当前价位区间。 */
      /* [FIX-OOFCANDLE] 整根都在视窗外的蜡烛直接不画。
         旧版把它夹到 y=0 并强制撑成 1px, 结果 08-25~09-09 那 11 根高位蜡烛
         全糊在画布顶端一条灰带里, 看着像“顶上压着一排方块”, 反而干扰判读。
         只有“有一部分在视窗内”的蜡烛才夹边保留。 */
      if(yH<0 && yL<0) continue;          /* 整根在视窗上方 */
      if(yL>MAP_H && yH>MAP_H) continue;  /* 整根在视窗下方 */
      if(yH<0) yH=0; if(yH>MAP_H) yH=MAP_H;
      if(yL<0) yL=0; if(yL>MAP_H) yL=MAP_H;
      if(yT<0) yT=0; if(yT>MAP_H) yT=MAP_H;
      if(yB<0) yB=0; if(yB>MAP_H) yB=MAP_H;
      if(yL-yH < 1) yL = yH + 1;   /* 一字板/极窄日至少 1px, 否则看不见 */
      if(yL>MAP_H){ yL=MAP_H; yH=MAP_H-1; }
      if(yB-yT < 1){ var _m=(yT+yB)/2; yT=_m-0.5; yB=_m+0.5; }
      if(yB>MAP_H){ yB=MAP_H; yT=MAP_H-1; }
      if(yT<0){ yT=0; yB=1; }
      /* [CANDLE-CLAMP] 窗口外被压到边缘的老蜡烛必须降不透明度。
         否则顶部那堆 1px 细条会被误读成“股价在上方密集震荡”, 真相是那一整段被压扁了。
         淡出 = 背景信息; 正常不透明度 = 真实幅度。 */
      var _inWin = (i>=visFrom);
      var _opW = _inWin ? 0.9 : 0.32;
      var _opB = _inWin ? 0.95 : 0.4;
      var cxC = CX(i);
      var xE = (cxC-cwPct/2).toFixed(2), cw2 = cwPct.toFixed(2);
      var xW = (cxC-bwPct/2).toFixed(2), bw2 = bwPct.toFixed(2);
      /* [CANDLE-W] 影线用 bwPct(细线), 不再复用实体宽度 */
      hExtra += '<div style="position:absolute;left:'+xW+'%;width:'+bw2+'%;top:'+yH.toFixed(1)+'px;height:'+(yL-yH).toFixed(1)+'px;background:'+col+';opacity:'+_opW+';z-index:5;pointer-events:none"></div>';
      /* 实体 */
      hExtra += '<div style="position:absolute;left:'+xE+'%;width:'+cw2+'%;top:'+yT.toFixed(1)+'px;height:'+(yB-yT).toFixed(1)+'px;background:'+col+';opacity:'+_opB+';z-index:5;pointer-events:none"></div>';
    }
    /* 极值圈: 只标最近 60 日里真正的高点低点, 且不压现价线 */
    var marks=[];
    /* 首尾也要查, 否则最左边/最右边的极值永远漏标 */
    for(i=0;i<n;i++){
      var B=pts[i].c;
      var A=(i>0)? pts[i-1].c : B;
      var C=(i<n-1)? pts[i+1].c : B;
      var isHi=(B>=A && B>=C) && (i===0 || B>A || i===n-1);
      var isLo=(B<=A && B<=C) && (i===0 || B<A || i===n-1);
      if(isHi) marks.push({i:i,v:B,t:"H"});
      else if(isLo) marks.push({i:i,v:B,t:"L"});
    }
    /* 相邻并列点只留一个, 避免平台上叠三四个圈 */
    var mk=[];
    for(i=0;i<marks.length;i++){
      var pv=mk[mk.length-1];
      if(pv && pv.t===marks[i].t && marks[i].i-pv.i<=1){ if(marks[i].t==="H"?marks[i].v>pv.v:marks[i].v<pv.v) mk[mk.length-1]=marks[i]; }
      else mk.push(marks[i]);
    }
    marks = mk;
    /* 极值点: 用 HTML 正圆代替 SVG circle, 避免 viewBox 非等比拉伸把圆拉成椭圆 */
    /* [DOTS-OFF] 极值红圈/绿圈已按用户要求全部去掉，不再绘制。 */
    h += hExtra;   /* 蜡烛 + 极值正圆叠在图底之上、现价线之下 */
    /* [VP-2] 成交量分布渲染: 纯背景叠加层, z-index 3, 在蜡烛(5)之下、图底之上。
       数据来 d.vp(packWeb 算好注入), 这里只负责画, 不做任何计算。
       拿不到 d.vp 或为空时整块跳过, 不影响原有任何绘制。 */
    var hVp = '';
    if(d.vp && d.vp.bins && d.vp.bins.length){
      try{
        /* [VP-3-FIX] 原写法: _vpSpan = 96-(R-2) 是“占画布宽的百分比”且最长条只取 28%,
           而画布(swcanvas)宽=容器 200%, VP 横条实际只铺在画布左 27% 左右,
           横滑到右半区就一根条都没有(用户真机反馈“拖到最右看不见”)。
           改为: 按 bins 数量等分整幅地图宽度, 每条占一个槽位的 _vpBarMax,
           与价格刻度同一个 y(), 与蜡烛同一片横向区域, 横滑到哪都有条。 */
        /* [VP-6-HBAR] 横向浮动条 + 共用基线 + 随画布拖动。
           口径(用户拍板):
             1) 形态同图二: 横向条, 长度=该价位成交量。
             2) 所有条共用同一条左基线, 长度可直接比较, 不做阶梯、不拆散。
             3) 纵向由 y(p±step/2) 定位 -> 位的价格区间, 与蜡烛/刻度同一坐标系。
             4) 横向用 % 定位于 .pmap 内, 画布横滑时条跟着动, 不会跑出视野。
           为什么不把横向位置也交给价位: 一旦横向按价位错开, 条的起点就不再一致,
           长度失去可比性(读不出“哪档量更大”), 与 2) 直接冲突。价位信息由纵向承担已足够。
           基线位置: 取画布 50% 处(画布宽=容器 200%, 即可视区的中心),
           条最长 40% 画布宽, 即横跨 30%~70%; 横滑到任一位置都有 50%~100% 条在视野内。 */
        var _vpN = d.vp.bins.length || 1;
        var _vpMaxW = 40;                /* 最长条占总画布宽百分比 */
        var _vpBaseX = 3;                /* [VP-7-PIN] 左基线(占画布宽%): 画布宽=可视区200%, 3%画布=1.5%可视区, 靠左不出屏 */
        var _vpGutPct = (typeof __cxRightPct === "function") ? __cxRightPct() : 6.9;
        /* 右侧让出价格轴与竖条, 避免条压到刻度/被 mgut 盖住 */
        var _vpRightLimit = 100 - _vpGutPct;
        /* 若基线+最长条会越过右限, 按比例收窄, 保证不越界 */
        var _vpAvail = _vpRightLimit - _vpBaseX;
        if(_vpAvail < 8) _vpAvail = 8;
        if(_vpMaxW > _vpAvail) _vpMaxW = _vpAvail;
        /* 条宽上界: 每个桶的高度, 保证条不高于自己的价位区间 */
        /* [VP-7-PIN] B1: 所有横条套进一个容器, 容器带 data-pin=v,
           由 initSwipe 的 pinRight() 施加 translateX(-off) 反向补偿,
           使条组始终钉在可视区内——拖动时既跟着画布走、又不会跑出屏幕。
           容器本身不改 y 坐标, 纵向价位定位仍由每个桶的 top/height 承担。 */
        var _vpH = 0;
        hVp += '<div class="vpwrap" data-pin="v" style="position:absolute;left:0;right:0;top:0;height:'+MAP_H+'px;z-index:3;pointer-events:none">';
        for(var _vi=0;_vi<d.vp.bins.length;_vi++){
          var _vb = d.vp.bins[_vi]; if(!_vb) continue;
          var _vr = Number(_vb.r); if(!(_vr>0)) continue;
          if(_vr > 1) _vr = 1;
          var _vy0 = y(Number(_vb.p) + (d.vp.step||0)/2);
          var _vy1 = y(Number(_vb.p) - (d.vp.step||0)/2);
          var _vtop = Math.min(_vy0,_vy1), _vhgt = Math.abs(_vy1-_vy0);
          if(_vhgt < 1) _vhgt = 1;
          if(_vtop < 0) _vtop = 0;
          if(_vtop > MAP_H) continue;
          /* 长度 = 归一化量 x 最大宽; 下限 0.6% 保证极小量也有一线可见 */
          var _vw = _vpMaxW * _vr;
          if(_vw < 0.6) _vw = 0.6;
          /* 共用基线: left 固定为 _vpBaseX, 仅宽度随量变 -> 长度可比 */
          hVp += '<div style="position:absolute;left:'+_vpBaseX.toFixed(2)+'%;width:'+_vw.toFixed(2)+'%;top:'+_vtop.toFixed(1)+'px;height:'+(_vhgt-0.5).toFixed(1)+'px;background:rgba(120,225,240,.30);z-index:3;pointer-events:none"></div>';
          _vpH++;
        }
        hVp += '</div>';   /* [VP-7-PIN] 关闭横条容器 */
        /* POC 虚线: 横贯全屏, 1px 虚线, 进 t2 层(与 ma 同视觉档) */
        if(d.vp.poc > 0){
          var _py = y(d.vp.poc);
          if(_py>=0 && _py<=MAP_H){
            hVp += '<div style="position:absolute;left:0;right:0;top:'+_py.toFixed(1)+'px;border-top:1px dashed rgba(80,200,220,.55);z-index:3;pointer-events:none"></div>';
            hVp += '<div style="position:absolute;right:2px;top:'+(_py-11).toFixed(1)+'px;font-size:9px;color:rgba(80,200,220,.85);z-index:6;pointer-events:none">POC '+f2(d.vp.poc,2)+'</div>';
          }
        }
        /* VA 70% 价值区上下界: 极淡实线, 进 t3 层 */
        var _vas = [[d.vp.vaLo,'VA下'], [d.vp.vaHi,'VA上']];
        for(var _vk=0;_vk<_vas.length;_vk++){
          var _vv = Number(_vas[_vk][0]); if(!(_vv>0)) continue;
          var _vay = y(_vv); if(_vay<0 || _vay>MAP_H) continue;
          hVp += '<div style="position:absolute;left:0;right:0;top:'+_vay.toFixed(1)+'px;border-top:1px solid rgba(80,200,220,.22);z-index:3;pointer-events:none"></div>';
          hVp += '<div style="position:absolute;right:2px;top:'+(_vay-10).toFixed(1)+'px;font-size:8px;color:rgba(80,200,220,.5);z-index:6;pointer-events:none">'+_vas[_vk][1]+'</div>';
        }
      }catch(_eVP2){ hVp=''; }
    }
    h += hVp;   /* [VP-2] 分布横条 + POC + VA: 先铺底, 再让蜡烛与价格线压上去 */
/* [VWAP-2] 成交量加权均价线 —— [VWAP-9-INST] 三线版: 持仓锚(紫,0.85) + 20日锚(绿,0.72) + 窗内低锚(蓝,0.42), 透明度分级, 各带右侧标值, 常显
   两线共用同一 y()/CX() 坐标系, 与蜡烛严格对齐。锚点固定、不漂移、不参与买卖判定。 */
var hVwap = "";
try{
  if(d.vwap && d.vwap.lines && d.vwap.lines.length && haveLine){
    var _wSvg = "", _wTag = "";
    for(var _li = 0; _li < d.vwap.lines.length; _li++){
      var _ln = d.vwap.lines[_li];
      if(!_ln || !_ln.line || !_ln.line.pts || _ln.line.pts.length < 2) continue;
      var _wp = "";
      for(var _wj = 0; _wj < _ln.line.pts.length; _wj++){
        var _wpt = _ln.line.pts[_wj];
        /* [VWAP-4-FIX] _wpt.i 是窗口内下标(0..n-1), CX() 分母 n-1, 天然对齐, 直接 CX(_wpt.i)。
           [VWAP-6-FIX] 计算层已把 pts 铺满全窗口(0..n-1), 紫线横向与蜡烛同范围。
           [VWAP-3-FIX] 横向 CX() 返回百分比(0~100)×10 -> 0~1000, 与 viewBox 宽 1000 对齐;
           纵向 y() 已是像素(0~MAP_H=430), 不乘 10。 */
        var _wxx = CX(_wpt.i);
        var _wyy = y(_wpt.p);
        if(_wyy < 0) _wyy = 0;
        if(_wyy > MAP_H) _wyy = MAP_H;
        _wp += (_wj ? "L" : "M") + (_wxx * 10).toFixed(2) + " " + _wyy.toFixed(2) + " ";
      }
      _wSvg += "<path d='" + _wp + "' fill='none' stroke='" + _ln.color + "' stroke-width='1.4' opacity='" + (_ln.op!=null?_ln.op:0.78) + "' vector-effect='non-scaling-stroke' stroke-linejoin='round'/>";
      /* 标签: 贴线尾右侧, 显示 名称 + 当前值 + 锚点日期(月-日) */
      var _wnowY = y(_ln.line.now);
      if(_wnowY < 0) _wnowY = 0;
      if(_wnowY > MAP_H) _wnowY = MAP_H;
      var _wLast = _ln.line.pts[_ln.line.pts.length - 1];
      var _wEndX = CX(_wLast.i);
      var _ad = String((_ln.line.anchor && _ln.line.anchor.d) || "");
      if(_ad.length >= 10) _ad = _ad.slice(5);
      var _txt = _ln.label + " " + f2(_ln.line.now, 2) + (_ad ? (" @" + _ad) : "");
      _wTag += "<div style='position:absolute;left:" + (_wEndX - 4) + "%;top:" + (_wnowY + 1) + "px;transform:translateX(-100%);font-size:9px;color:" + _ln.color + ";opacity:.85;z-index:6;pointer-events:none;white-space:nowrap;'>" + _txt + "</div>";
    }
    if(_wSvg){
      hVwap = "<div style='position:absolute;left:0;top:0;width:100%;height:100%;z-index:6;pointer-events:none;'>"
            + "<svg viewBox='0 0 1000 430' preserveAspectRatio='none' style='width:100%;height:100%;overflow:visible;'>"
            + _wSvg
            + "</svg></div>"
            + _wTag;
    }
  }
}catch(_eVW2){ hVwap = ""; }
h += hVwap;
    /* ===== [OVERLAY] 收盘折线本体: 与蜡烛共用同一 y() 与同一 CX() 坐标系 =====
       之前只有蜡烛与零散标注, 折线并不存在。现在把 n 个收盘价连成一条折线,
       1.6px 无底色不挡读数; 用 SVG 而非逐段 div, 否则 60 段会拖慢平移。 */
    if(n>=2){
      var PW = 1000, PH = MAP_H;
      var pth = '';
      for(i=0;i<n;i++){
        var px = CX(i)/100*PW;
        var py = Math.max(0, Math.min(PH, y(pts[i].c)));
        pth += (i===0 ? 'M' : 'L') + px.toFixed(1) + ' ' + py.toFixed(1) + ' ';
      }
      h += '<svg viewBox="0 0 '+PW+' '+PH+'" preserveAspectRatio="none"'
         + ' style="position:absolute;left:0;top:0;width:100%;height:'+PH+'px;overflow:visible">'
         + '<path d="'+pth+'" fill="none" stroke="rgba(255,214,102,.92)" stroke-width="1.6"'
         + ' stroke-linejoin="round" stroke-linecap="round" vector-effect="non-scaling-stroke"'
         + ' style="z-index:6"/></svg>';
    }
    /* 折线自带的小中枢框: 密集震荡区, 用地图坐标画 */
    var ZT=0.015, bands=[], cb=null;
    for(i=0;i<n;i++){
      var cc=pts[i].c;
      if(cb && Math.abs(cc-cb.last)/cb.last<=ZT){
        cb.i1=i; if(cc<cb.lo)cb.lo=cc; if(cc>cb.hi)cb.hi=cc; cb.last=cc;
      } else { if(cb) bands.push(cb); cb={i0:i,i1:i,hi:cc,lo:cc,last:cc}; }
    }
    if(cb) bands.push(cb);
    var wide=[];
    for(i=0;i<bands.length;i++){ if(bands[i].i1>bands[i].i0) wide.push(bands[i]); }
    for(i=0;i<wide.length;i++){
      var wb=wide[i];
      var yt2=y(wb.hi), yb2=y(wb.lo);
      if(yb2-yt2<6){ var mid=(yt2+yb2)/2; yt2=mid-3; yb2=mid+3; }
      h += '<div style="position:absolute;left:'+CX(wb.i0).toFixed(2)+'%;width:'+(CX(wb.i1)-CX(wb.i0)).toFixed(2)+'%;top:'+yt2.toFixed(1)+'px;height:'+(yb2-yt2).toFixed(1)+'px;background:rgba(255,235,130,.26);border:1px solid rgba(255,225,110,.78);z-index:3;pointer-events:none"></div>';
    }
    h += '<div style="position:absolute;left:'+CX(n-1).toFixed(2)+'%;top:'+y(pts[n-1].c).toFixed(1)+'px;transform:translate(-100%,-50%);font-size:9.5px;color:#9fb0c4;background:rgba(21,26,34,.85);padding:0 3px;border-radius:3px;z-index:5;pointer-events:none">'+f2(pts[n-1].c,2)+'</div>';
  }

  /* --- 现价线(最上层) --- */
  if(d.price>0){
    var yp = y(d.price);
    var ypL = Math.max(LAB_MIN, Math.min(LAB_MAX, yp));
    h += '<div class="nowline" style="top:'+yp.toFixed(1)+'px"></div>';
    h += '<div class="nowtri" style="top:'+ypL.toFixed(1)+'px"></div>';
    h += '<div class="nowtag" data-pin="r" style="top:'+ypL.toFixed(1)+'px">'+f2(d.price,2)+'</div>';
  }
  h += "</div>";
  host.innerHTML = h;

  /* --- 图例 --- */
  /* [V05-REPLACE] 持仓时图例多一条: 绿实线=我的止盈, 红实线=我的止损(与 levels 里的两条线同色) */
  var _hl = (d && d.holdLine) ? d.holdLine : null;
  var _hlLg = (_hl && (_hl.tp>0 || _hl.stop>0))
            ? ('<em><i class="ln" style="background:#00E676"></i>我的止盈'+( _hl.tp>0?(' '+f2(_hl.tp,2)):'')+'</em>'
             + '<em><i class="ln" style="background:#FF3D5A"></i>我的止损'+(_hl.stop>0?(' '+f2(_hl.stop,2)):'')+'</em>'
             + ((_hl.tp2>0||_hl.tp3>0)?'<em><i class="ln"></i>二/三档 '+( _hl.tp2>0?f2(_hl.tp2,2):'--')+' / '+( _hl.tp3>0?f2(_hl.tp3,2):'--')+'</em>':'')
             + ((_hl.trail>0)?'<em><i class="ln" style="background:#1ABC9C"></i>移动止盈 '+f2(_hl.trail,2)+'</em>':'')
              + ((_hl.stopTier>0 && Math.abs(_hl.stopTier-_hl.stop)>0.000001)?'<em><i class="ln dash" style="border-top:1px dashed #FF8A65"></i>止损档位 '+f2(_hl.stopTier,2)+(_hl.stopTierName?(' '+_hl.stopTierName):'')+'</em>':''))
            : '';
  var lg = '<em><i class="ln" style="background:#00E676"></i>可以买</em>'
          + (_hlLg ? '' : '<em><i class="ln" style="background:#FF3D5A"></i>该卖/止损</em>')
          + _hlLg
          + '<em><i class="ln dash" style="border-top:1px dashed #FFA733"></i>橙虚线=中枢/均线</em>'
          + '<em><i class="zz" style="background:rgba(255,235,130,.42);border:1px solid rgba(255,225,110,.78)"></i>淡黄块=小中枢</em>'
          + '<em><i class="ln" style="background:#FF5470"></i>红烛=当日涨</em>'
          + '<em><i class="ln" style="background:#2EE6A0"></i>绿烛=当日跌</em>'
          + '';
  if($("mapfoot")) $("mapfoot").innerHTML = lg;
  if($("mapHint")) $("mapHint").textContent = (haveLine? ("近"+pts.length+"根日K已叠加 · ") : "") + "白线=" + f2(d.price,2);
  /* [VP-DESC-2] 成交量分布的文字注解: 紧跟 VP 横条图, 一次性念成四行平话。
     调用 packWeb 返回对象上的 vpDescribe(d.vp, d.price): d 就是 packWeb 的返回体, 函数挂在它身上, 端内可直接调。
     price 传 d.price = 宿主注入的现价(与现价线/价签同一来源), 盘中即时; 绝不取日K最后一根收盘。
     只在有数据时显示, 空串则整块隐藏, 不占位、不留空白。 */
  try{
    var _vtx = (typeof d.vpDescribe === "function") ? d.vpDescribe(d.vp, d.price) : "";
    var _vbox = $("vptxt");
    if(_vbox){ if(_vtx){ _vbox.textContent = _vtx; _vbox.style.display = "block"; } else { _vbox.textContent = ""; _vbox.style.display = "none"; } }
  }catch(_eVT){}

  window.__MAPY = y;   /* 供调试/其它层复用 */
  /* [GUTTER] 右侧价格竖条: 价位数字 + 现价价签都画到 swbox 的固定层, 不跟着画布平移。
     数据源直接用刚算好的 y()/LAB_MIN/LAB_MAX 与 lv(groups), 不再重复算坐标。 */
  /* [GUTTER-DATA] 竖条数据源: 用合并后的 groups(不是原始 lv),
     颜色/虚线规则与画布内完全一致, 避免两处各算一套。 */
  var _gItems = [];
  for(i=0;i<groups.length;i++){
    var _g=groups[i];
    var _tones=_g.items.map(function(x){return x.tone||"neutral";});
    var _main = _tones.indexOf("sell")>=0 ? "sell" : (_tones.indexOf("buy")>=0 ? "buy"
             : (_tones.indexOf("zsOff")>=0 ? "zsOff" : (_tones.indexOf("zs")>=0 ? "zs" : (_tones.indexOf("ma")>=0 ? "ma" : "neutral"))));
    var _kinds=_g.items.map(function(x){return x.kind||"";});
    var _hasZs=_kinds.indexOf("zs")>=0, _hasMa=_kinds.indexOf("ma")>=0;
    var _isDash=(_hasZs||_hasMa);
    var _isOffZs=(_tones.indexOf("zsOff")>=0);
    var _col=toneColor[_main];
    if(_isDash) _col = _isOffZs ? "#7E8A99" : (_hasZs ? "#C77DFF" : "#FFA733");
    var _yyL=Math.max(LAB_MIN, Math.min(LAB_MAX, y(_g.p)));
    _gItems.push({
      p:_g.p, col:_col, y:_yyL, dash:_isDash,
      name:_g.items.map(function(x){return x.label;}).join(" / "),
      near:(d.price>0) ? (Math.abs(_g.p-d.price)/d.price<=0.008) : false
    });
  }
  window.__MGUT = {
    items: _gItems,
    price: (d.price>0) ? d.price : 0,
    py: Math.max(LAB_MIN, Math.min(LAB_MAX, y(d.price))),
    H: MAP_H, MIN: LAB_MIN, MAX: LAB_MAX,
    out: (window.__VW && window.__VW.out) ? window.__VW.out.slice() : []   /* [VZOOM-OUT] 离群值交给竖条标注 */
  };
  paintGutter();                                  /* 立刻画出竖条 */
  if(window.__swRepin) window.__swRepin(false);   /* 价签重新钉回可视区右端 */
  /* [FIX4-E] 内容已就位, 按真实像素宽重算横滑范围与缩放基准。
     applyData 里 initSwipe() 跑在 renderMap 之前, 那时画布是空的, measure 只能估算;
     这里补正, 否则 200% 宽的画布会拖不动(或可拖距离错误)。 */
  if(window.__swRemeasure) { try{ window.__swRemeasure(); }catch(_eM){} }
}

/* ================= 走势图(折线+中枢框) ================= */
var TREND_H = 170;
function renderTrend(d){
  /* [叠加版] 折线本体已经在 renderMap 里用同一套 y() 画好了。
     这里只给叠加层补读得出的辅助标注, 不再自己建坐标系。 */
  var host = $("trend");
  if(!host) return;
  var kl = (d && d.kline) ? d.kline : [];
  var pts = [], i;
  for(i=0;i<kl.length;i++){
    var b=kl[i]; if(!b) continue;
    var c=Number(b.c); if(!(c>0)) continue;
    pts.push({ d:String(b.d||""), c:c });
  }
  if(pts.length<2){ host.innerHTML=""; return; }
  var y = window.__MAPY;
  if(typeof y !== "function"){ host.innerHTML=""; return; }
  var n = pts.length;
  var _cR2 = (typeof __cxRightPct === "function") ? __cxRightPct() : 2;
  var _cSpan2 = 96 - (_cR2 - 2);
  if(_cSpan2 < 70) _cSpan2 = 70;
  function CX(k){ return 2 + (k/(n-1))*_cSpan2; }
  var h = "";
  var t0 = Math.min(MAP_H-12, Math.max(2, y(pts[0].c)+8));
  h += '<div style="position:absolute;left:'+CX(0).toFixed(2)+'%;top:'+t0.toFixed(1)+'px;font-size:9px;color:#5b6676;z-index:5">'+esc(String(pts[0].d||'').slice(5))+'</div>';
  var t1 = Math.min(MAP_H-12, Math.max(2, y(pts[n-1].c)+8));
  h += '<div style="position:absolute;left:'+CX(n-1).toFixed(2)+'%;top:'+t1.toFixed(1)+'px;font-size:9px;color:#5b6676;transform:translateX(-100%);z-index:5">'+esc(String(pts[n-1].d||'').slice(5))+'</div>';
  host.innerHTML = h;
}

/* ================= 动作横幅 ================= */
function renderAct(d){
  var box=$('act'), tx=$('actTxt');
  if(!box) return;
  var ic=box.querySelector ? box.querySelector('.ic') : null;
  var a = d.act;
  box.className = a && a.tone ? a.tone : 'hold';
  if(a && a.alert) box.className += ' alert';
  if(ic) ic.textContent = a ? (a.icon||'·') : '·';
  if(tx) tx.textContent = a ? a.text : '无动作';
}

/* ================= 持仓动作建议 ================= */
function renderHold(d){
  var box = $('holdBox');
  if(!box) return;
  var hd = d.hold;
  /* 空仓: 整段隐藏, 不占位 */
  if(!hd || !hd.show){
    box.className = '';
    box.innerHTML = '';
    return;
  }
  box.className = 'on ' + (hd.tone || 'hold');
  var h = '';
  h += '<div class="ht">'+esc(hd.text||'')+'</div>';
  if(hd.sub) h += '<div class="hs">'+esc(hd.sub)+'</div>';
  h += '<div class="hm">';
  h += '<span>成本 <b>'+f2(hd.cost,3)+'</b></span>';
  h += '<span>止损 <b>'+f2(hd.stop,3)+'</b></span>';
  if(typeof hd.stopDistPct === 'number') h += '<span>距止损 <b>'+sgn(hd.stopDistPct,2)+'%</b></span>';
  if(typeof hd.pnlPct === 'number') h += '<span>盈亏 <b>'+sgn(hd.pnlPct,2)+'%</b></span>';
  h += '<span>保本 <b>'+f2(hd.bePrice,3)+'</b></span>';
  if(hd.sellable === false) h += '<span style="color:#ffcf5c">T+1 锁定</span>';
  h += '</div>';
  box.innerHTML = h;
}
/* ================= [L3-UI2] 盘口验真: 订单流 L3 + FVG ================= */
/* 设计要点(为什么单独一张卡, 而不塞进买点表):
   1) 买点表只在「有买点」时才有行, 而 L3/FVG 与有没有买点无关 ——
      今天一条买点都不成立, 主动买占多少、缺口在哪, 仍然是客观事实, 必须看得到。
      旧做法把 L3 塞进买点行, 导致「无买点 = L3 消失」, 已改。
   2) L3 是从不否决的提示层, 与买点表的「可做/不可做」是两种语义, 混排会让人误以为是买点属性。
   3) 三态恒显示: 真 / 假 / 未判。未判也是信息 —— 取不到数 ≠ 行情好, 不能静默隐藏。 */
function renderFlowL3(d){
  var box = $('flowl3');
  if(!box) return;
  var l3 = d.l3 || null;
  var tag = l3 && l3.tag ? String(l3.tag) : 'L3 未判';
  var txt = l3 && l3.text ? String(l3.text) : 'L3 未判';
  var lvl = l3 ? l3.lvl : null;
  /* 三态映射: true=真(绿) / false=假(灰) / 其它=未判(黄) */
  var cls, mk, col;
  if(lvl === true){ cls='ok'; mk='\u2714'; col='#00E676'; }
  else if(lvl === false){ cls='mute'; mk='\u2717'; col='#9AA5B1'; }
  else { cls='near'; mk='\u25cb'; col='#FFCF5C'; }
  var h = '';
  h += '<div style="display:flex;align-items:baseline;gap:6px;flex-wrap:wrap">'
     + '<span style="color:'+col+';font-weight:600">'+mk+' '+esc(txt)+'</span>'
     + '</div>';
  /* 未判时把原因写明: 「为什么没判」比「没判」本身更有用 */
  if(lvl === null && l3 && l3.detail){
    h += '<div style="font-size:11px;opacity:.7;margin-top:3px">· '+esc(String(l3.detail))+'</div>';
  } else if(l3 && l3.detail){
    h += '<div style="font-size:11px;opacity:.7;margin-top:3px">· '+esc(String(l3.detail))+'</div>';
  }
  box.innerHTML = h;

  /* ---- FVG ---- */
  var fb = $('fvgbox');
  if(!fb) return;
  var fl = (d.fvg && d.fvg.length) ? d.fvg : [];
  var ftxt = d.fvgText ? String(d.fvgText) : '';
  if(!fl.length && !ftxt){
    fb.innerHTML = '<div style="font-size:11px;opacity:.7">FVG 无(近120日无未填缺口)</div>';
    return;
  }
  var fh = '<div style="font-size:11px;opacity:.85">'+esc(ftxt || ('FVG '+fl.length+'个'))+'</div>';
  if(fl.length){
    fh += '<div style="font-size:11px;opacity:.7;margin-top:2px">';
    var _shown = 0;
    for(var i=0;i<fl.length && _shown<4;i++){
      var g = fl[i];
      if(!g) continue;
      var gf = Number(g.from), gt = Number(g.to);
      if(!(gf>0) || !(gt>0)) continue;
      var gc = g.up ? '#00E676' : '#FF3D5A';
      var gname = g.up ? '上向' : '下向';
      var gleft = (g.fillPct ? (100 - Math.round(g.fillPct)) : 100);
      if(_shown) fh += '　';
      fh += '<span style="color:'+gc+'">'+gname+' '+gf.toFixed(2)+'~'+gt.toFixed(2)+'</span>'
          + ' <span style="opacity:.6">剩'+gleft+'%</span>';
      _shown++;
    }
    fh += '</div>';
  }
  fb.innerHTML = fh;
}

/* [QY-DECIDE] 启运决策层: 唯一动作 + 唯一股数 + 唯一止损。
   纯函数, 不读全局、不写 DOM、不打日志。输入全部显式传入。
   入参: { price, A, pc, L2, riskAmount }
     price      现价
     A          宿主返回的买点集合 { rows:[...], picks:[...] } (可为空)
     pc         持仓 { cost, shares, stop } 或 null
     L2         订单流/评分门 { grade, ... } 或 null
     riskAmount 单笔风险额 = 当前总资产 x 2%
   返回: { act, why, size, stop }  act 仅四种: 买 / 等 / 不买 / 卖
   铁律: act !== '买' 时 size、stop 恒为 0 —— 调用方不再二次判断。 */
function qyDecide(ctx){
  var r = { act:'等', why:'', size:0, stop:0 };
  try{
    ctx = ctx || {};
    var price = Number(ctx.price)||0;
    var A = ctx.A || null;
    var pc = ctx.pc || null;
    var L2 = ctx.L2 || null;
    var riskAmount = Number(ctx.riskAmount)||0;

    /* 1) 持仓优先: 破止损就卖, 不再看买点 */
    if (pc && Number(pc.stop)>0 && price>0 && price <= Number(pc.stop)){
      r.act='卖'; r.stop=Number(pc.stop);
      r.why='现价 '+price+' 已跌破止损 '+r.stop;
      return r;
    }

    /* 2) 门层否决: L2 回避/不做 直接不买 */
    if (L2 && (L2.grade === '回避' || L2.grade === '不做')){
      r.act='不买'; r.why='L2 判「'+L2.grade+'」，形态层面不建议动手';
      return r;
    }

    /* 3) 取候选档 */
    var pick = null;
    var picks = (A && A.picks) || [];
    for (var i=0;i<picks.length;i++){
      if (picks[i] && picks[i].state === '可做'){ pick = picks[i]; break; }
    }
    if (!pick){
      var ref = null, rows = (A && A.rows) || [];
      for (var j=0;j<rows.length;j++){
        if (rows[j] && rows[j].state !== '禁用' && rows[j].state !== '已错过'){ ref = rows[j]; break; }
      }
      r.act='等';
      r.why = ref ? ('等回到 '+ref.trig) : '无适用买点';
      return r;
    }

    /* 4) 止损距离门槛: >10% 淘汰 */
    var stop = Number(pick.stop)||0;
    var trad = (pick.trig!==undefined && pick.trig!==null) ? Number(pick.trig) : price;
    if (!(trad>0) || !(stop>0) || stop>=trad){
      r.act='不买'; r.why='止损价异常，无法计算风险'; return r;
    }
    var dist = (trad - stop) / trad;
    if (dist > 0.10){
      r.act='不买';
      r.why='止损距 '+(dist*100).toFixed(1)+'%，超过 10% 上限';
      return r;
    }

    /* 5) L3 否决 */
    if (pick.l3Lvl === false){
      r.act='不买'; r.why='L3 判假（盘口与结构不符）'; return r;
    }

    /* 6) 成交: 股数 = 风险额 / 每股风险 */
    var perShare = trad - stop;
    if (!(perShare>0) || !(riskAmount>0)){
      r.act='等'; r.why='风险额或止损距离无效，无法算股数'; return r;
    }
    var size = Math.floor(riskAmount / perShare);
    size = size - (size % 100);
    if (size <= 0){
      r.act='不买'; r.why='按 2% 风险算不足 100 股'; return r;
    }
    r.act='买'; r.size=size; r.stop=Math.round(stop*100)/100;
    r.why = (pick.l3Lvl===true ? 'L3 判真' : 'L3 未判') + ' · 止损距 '+(dist*100).toFixed(1)+'%';
    return r;
  }catch(e){
    r.act='等'; r.why='判定异常'; r.size=0; r.stop=0;
    return r;
  }
}

/* ================= 买点状态 ================= */
function renderBuys(d){
  var rows = d.buys||[];
  /* [QY-DECIDE] 决策层结果在本块再算一次(纯函数, 无副作用), 只用于决定"股数"列是否可显示。
     act 为 买 时才给真实股数; 不买/等/卖 一律显示 -- , 避免旧分档算出的股数误导下单。 */
  var _decRow = null;
  try {
    var _rAmt = 0;
    try { _rAmt = (Number(d.total)>0) ? Number(d.total) * QY_RISK_PCT : 0; } catch(_eA1){ _rAmt = 0; }
    _decRow = qyDecide({ price: d.price, A: d.blist, pc: d.pos, L2: d.L2, riskAmount: _rAmt });
  } catch(_eDR){ _decRow = null; }
  if(!rows.length){ $('buys').innerHTML='<div class="empty">当前无适用买点 · 按纪律等待</div>'; return; }
  var h='<table class="tb buysTb"><colgroup><col class="cB"><col class="cN"><col class="cS"><col class="cR"><col class="cQ"><col class="cT"></colgroup><tr><th>买点</th><th>触发</th><th>止损</th><th>盈亏比</th><th>股数</th><th>状态</th></tr>';
  /* [QY-DECIDE] 决策层采用的那个档: 规则与 qyDecide 一致——第一个 state==='可做'。
     只有这一行需要跟着决策变状态, 其余行保持旧分档原样。 */
  var _pkIdx = -1;
  for (var _pi=0; _pi<rows.length; _pi++){ if (rows[_pi] && rows[_pi].state === '可做'){ _pkIdx = _pi; break; } }
  rows.forEach(function(r, _ri){
    var cls = r.state==='可做'?'ok':(r.state==='禁用'||r.state==='已错过'?'mute':'near');
    h += '<tr><td>'+r.no+' '+esc(r.name)+'</td>'
       + '<td class=\"nw\">'+f2(r.trig,2)+'</td>'
       + '<td class=\"nw\">'+f2(r.stop,2)+'</td>'
       + '<td class=\"nw\">1:'+f2(r.rr,1)+'</td>'
       + '<td class=\"nw\">'+((_decRow && _decRow.act === '买') ? (_decRow.size||0) : '--')+'</td>'
       + (function(){
           if (_ri !== _pkIdx || !_decRow) return '<td class="'+cls+'">'+esc(r.state)+'</td>';
           if (_decRow.act === '买') return '<td class="ok">可做</td>';
           var _dg = (_decRow.act === '不买') ? '已否决' : '未成交';
           return '<td class="mute" title="'+esc(_decRow.why||'')+'">'+esc(r.state)+' · '+_dg+'</td>';
         })()
       + '</tr>';
    // [FIX-L2-UI] 仅附加一行小字提示, 不改 enabled / 不挪列表位置
    //   (状态色已由上方 [QY-DECIDE] 块接管, 仅影响被决策采用的那一行)
    if (r.l2Blocked && r.l2Hint) {
      h += '<tr><td colspan="6" class="near cellNote" style="font-size:11px;opacity:.8;padding-left:8px">\u26a0 '+esc(r.l2Hint)+'</td></tr>';
    }
  });
  h+='</table>';
  var hold = d.buysHold || [];
  if (hold.length) {
    h += '<div class="empty" style="margin-top:10px;text-align:left">'
       + '以下档位本轮不成立 <span style="opacity:.7">(仅观察, 0 股, 不可下单)</span></div>';
    h += '<table class="tb buysTb"><colgroup><col class="cB"><col class="cN"><col class="cS"><col class="cR"><col class="cT"></colgroup><tr><th>买点</th><th>触发</th><th>止损</th><th>盈亏比</th><th>占用原因</th></tr>';
    hold.forEach(function(r){
      h += '<tr class="mute"><td>'+r.no+' '+esc(r.name)+'</td>'
         + '<td class=\"nw\">'+f2(r.trig,2)+'</td>'
         + '<td class=\"nw\">'+f2(r.stop,2)+'</td>'
         + '<td class=\"nw\">1:'+f2(r.rr,1)+'</td>'
         + '<td>'+esc(r.enReason || r.reason || '已被其它买点占用')+'</td></tr>';
    });
    h += '</table>';
  }
  $('buys').innerHTML=h;
}

/* ================= 选股扫描 [SCAN] ================= */
/* 数据约定(宿主落盘 qiyun_scan.json, 经 __HSCFG.scan / packWeb().scan 下发):
   { node:'new_glql', time:'ISO', rows:[{code:'sh601188',name,price,amount,chg,pe,p5,p20,bars}] }
   code 带市场前缀 sh/sz, 点击行直接切到该股(前缀已剥掉再交给 hsSwitch) */
function scanCode6(c){
  var v = String(c==null?'':c).replace(/[^0-9]/g,'');
  return /^[0-9]{6}$/.test(v) ? v : '';
}
function scanAmtTxt(a){
  a = Number(a)||0;
  /* [AMT-UNIT] 已核实: 快照 amt 字段单位是万元。
     中际旭创 1336582 = 133.7亿, 浦发 73141 = 7.31亿, 与真实成交额相符。
     旧版按元分级, 导致 9.5万 实际是 9.5亿, 少四个量级。
     显示规则: >=10000万 转亿(>=10亿取整, 否则两位); 其余显示整数万。 */
  if(a >= 10000) return (a/10000).toFixed(a>=100000?0:2)+'亿';
  return String(Math.round(a))+'万';
}
/* [QY-GATE v2] 启运门槛判定。
   数据边界(已核实 qiyun_scan.json 真实字段):
     c/s/n/p/p1/amt/mc/hs/p5/p20/klLast/b —— 没有 20日最低、没有 60日最高、没有 K 线。
   所以「止损距离 = 买入价 - 结构止损位」在本卡片里算不出来。
   本函数只做能证伪的淘汰, 不给「可做」结论; 能算的只有「涨幅已走完 → 止损必然 >10%」。 */
function qyGate(r){
  /* [QY-GATE-ALIAS] 快照原始字段是 p1(今日涨幅)/n(名称), 渲染层才有 chg/name 别名。
     本函数可能被原始 rows 直接调用, 必须双兼容, 否则 涨停/暴跌/退市 三类判定会整条失效。 */
  var p20=Number(r&&r.p20), p5=Number(r&&r.p5);
  var chg=Number((r&&(r.chg!=null?r.chg:r.p1)));
  var name=String((r&&(r.name!=null?r.name:r.n))||"");
  if(/ST|退/.test(name)) return {k:"x",t:"剔",c:"#8a8a8a",tip:"ST/退市"};
  if(!isNaN(p20) && p20>=45) return {k:"x",t:"高位",c:"#c0392b",tip:"20日已涨"+p20.toFixed(1)+"%, 结构止损位离现价远超10%, 不做"};
  if(!isNaN(chg) && chg>=9.7) return {k:"x",t:"涨停",c:"#c0392b",tip:"今日近涨停, 明日易跳空, 条件单按市价成交, 不做"};
  if(!isNaN(chg) && chg<=-5) return {k:"x",t:"暴跌",c:"#c0392b",tip:"今日跌超5%, 结构可能已破, 需裸K收回确认再做"};
  if(!isNaN(p20) && p20<0) return {k:"!",t:"走弱",c:"#c07a12",tip:"20日"+p20.toFixed(1)+"%, 方向未转, 非买点"};
  if(!isNaN(p5) && p5<0) return {k:"!",t:"5日负",c:"#c07a12",tip:"5日"+p5.toFixed(1)+"%, 短周期未站稳, 非买点"};
  /* [QY-GATE v3 成功分支] 原 v2 只有淘汰分支、没有成功分支, 任何未被淘汰的股票一律落「待核」,
     于是页面永远没有「可做」。自扫描上线后 lo20/hi60 已能真实算出, 这里补上启运口径:
       止损位 = min(20日最低, 60日最低)   [V05] 结构位取两段最低中更低者
       止损距离 = (现价 - 止损位) / 现价
       dist <= 10%  -> 可做(附止损位/距离/单笔风险股数参考)
       dist >  10%  -> 距远(淘汰, 不做)
     取不到 lo20/hi60 时仍如实落「待核」, 绝不编造。 */
  var px  = Number((r && (r.p!=null?r.p:r.price)));
  var lo20 = Number(r && r.lo20), hi60 = Number(r && r.hi60);
  var lo60 = Number(r && r.lo60);   /* [V05-REPLACE] v05 需 60日最低 */
  var hasK = (lo20 > 0) && (px > 0);   /* [V05-REPLACE] 不再依赖 hi60, lo60 缺失时退化为 lo20 */
  if(hasK){
    var sLo = lo20;                                  /* 结构位A: 20日最低 */
    var sHi = (lo60 > 0) ? lo60 : sLo;               /* [V05-REPLACE] 结构位B: 60日最低 (原 hi60*0.975 旧口径已废) */
    var stop = Math.min(sLo, sHi);                   /* 取更低=离现价更远 */
    if(stop > 0 && stop < px){
      var dist = (px - stop) / px;                   /* 止损距离比例 */
      var distPct = dist * 100;
      if(distPct <= 10){
        return {k:"v", t:"可做", c:"#1e9b5a",
                stop: Math.round(stop*1000)/1000, dist: Math.round(distPct*100)/100,
                tip: "止损位 "+stop.toFixed(2)+" · 距现价 "+distPct.toFixed(1)+"% (≤10%)"};
      }
      return {k:"x", t:"距远", c:"#c0392b",
              stop: Math.round(stop*1000)/1000, dist: Math.round(distPct*100)/100,
              tip: "止损位 "+stop.toFixed(2)+" · 距现价 "+distPct.toFixed(1)+"% >10%, 淘汰不做"};
    }
    if(stop >= px){
      return {k:"!", t:"破位", c:"#c07a12",
              stop: Math.round(stop*1000)/1000, dist: 0,
              tip: "结构止损位 "+stop.toFixed(2)+" 已高于现价 "+px.toFixed(2)+", 结构已破, 非买点"};
    }
  }
  return {k:"?",t:"待核",c:"#1e9b5a",tip:"未触发硬淘汰, 但缺 20日最低/60日最高(未补到K线), 算不出止损距离, 能否做须另核"};
}


function renderScan(d){
  var box = $('scanBox');
  /* [FOLD-DEF-1] 折叠分发定义提到函数顶部: 收起态首帧就会绑定 sdispatch,
     原位置在 if(!box.__scanReady) 内且晚于首帧绑定点, var 提升使绑定拿到 undefined,
     导致「候选与板块」行点不动。 */
  var _keepScan = function(){ return (window.__SCAN_LAST || ((window.__HSCFG && window.__HSCFG.scan) ? window.__HSCFG.scan : null)) ? {scan:(window.__SCAN_LAST || window.__HSCFG.scan)} : null; };
  var _doCnt = function(){ window.__CNT_OPEN = !(window.__CNT_OPEN===true); window.__BD_OPEN = window.__CNT_OPEN; try{ renderScan(_keepScan()); }catch(_e1){} };
  var _doSec = function(){
    var _nv = !(window.__SEC_OPEN===true);
    window.__SEC_OPEN = _nv;
    if(_nv){ window.__CNT_OPEN = false; window.__BD_OPEN = false; window.__ROW_OPEN = false; window.__ROW_N = 80; }
    try{ renderScan(_keepScan()); }catch(_e0){}
  };
  var _doBd  = function(){ window.__BD_OPEN = !(window.__BD_OPEN===true); try{ renderScan(_keepScan()); }catch(_e2){} };
  var _doRow = function(){
    var _tot = 0;
    try{
      if(window.__SCAN_LAST && window.__SCAN_LAST.rows) _tot = window.__SCAN_LAST.rows.length;
      if(!_tot && window.__HSCFG && window.__HSCFG.scan && window.__HSCFG.scan.rows) _tot = window.__HSCFG.scan.rows.length;
      if(!_tot && typeof _SNAP!=='undefined' && _SNAP && _SNAP.rows) _tot = _SNAP.rows.length;
    }catch(_eh){ _tot = 0; }
    if(window.__ROW_OPEN!==true){ window.__ROW_OPEN = true; window.__ROW_N = 280; }
    else { var _nx = (window.__ROW_N||280) + 200; if(_nx >= _tot){ window.__ROW_OPEN = false; window.__ROW_N = 80; } else { window.__ROW_N = _nx; } }
    try{ renderScan(_keepScan()); }catch(_e3){}
  };
  var sdispatch = function(e){
    /* [FIX-HIT-9] 不依赖 e.target 的祖先链(innerHTML 重绘后节点可能已脱离文档,
       导致命中的是上一行)。改为用纵坐标定位落在哪一行, 再按行类型分发。 */
    try{
      var _cy = (e.changedTouches && e.changedTouches[0]) ? e.changedTouches[0].clientY : e.clientY;
      if(typeof _cy === 'number'){
        var _hs = box.querySelectorAll('[data-sec-toggle],[data-cnt-toggle],[data-bd-toggle],[data-row-toggle]');
        for(var _hi=0; _hi<_hs.length; _hi++){
          var _r = _hs[_hi].getBoundingClientRect();
          if(_cy >= _r.top && _cy <= _r.bottom){
            if(_hs[_hi].getAttribute('data-sec-toggle')){ if(e.preventDefault) e.preventDefault(); _doSec(); return; }
            if(_hs[_hi].getAttribute('data-cnt-toggle')){ if(e.preventDefault) e.preventDefault(); _doCnt(); return; }
            if(_hs[_hi].getAttribute('data-bd-toggle')){ if(e.preventDefault) e.preventDefault(); _doBd(); return; }
            if(_hs[_hi].getAttribute('data-row-toggle')){ if(e.preventDefault) e.preventDefault(); _doRow(); return; }
          }
        }
      }
    }catch(_hx){}
    var t = e.target || e.srcElement;
while(t && t !== box){
      if(t.getAttribute){
        /* [KDJ-JUDGE-BTN] 阶段二按钮: 启动判定后直接返回, 不往下冒泡 */
        if(t.getAttribute('data-kdjudge')){
          if(e.preventDefault) e.preventDefault();
          if(e.stopPropagation) e.stopPropagation();
          if(window.qyKDJudgeStart) window.qyKDJudgeStart();
          return;
        }
        /* [FOLD-COUNT] 候选数/板块总表头: 点一下同时切换候选数与板块明细的显示 */
        if(t.getAttribute('data-sec-toggle')){
          if(e.preventDefault) e.preventDefault();
          _doSec();
          return;
        }
        if(t.getAttribute('data-cnt-toggle')){
          if(e.preventDefault) e.preventDefault();
          var _nv = !(window.__CNT_OPEN===true);
          window.__CNT_OPEN = _nv;
          window.__BD_OPEN = _nv;
          try{ renderScan(
            (window.__SCAN_LAST || ((window.__HSCFG && window.__HSCFG.scan) ? window.__HSCFG.scan : null)) ? {scan:(window.__SCAN_LAST || window.__HSCFG.scan)} : null
          ); }catch(_ec){}
          return;
        }
        /* [FOLD-BOARD] 板块表头点击: 翻转折叠状态后重渲染, 不跳转、不切股 */
        if(t.getAttribute('data-bd-toggle')){
          if(e.preventDefault) e.preventDefault();
          window.__BD_OPEN = !(window.__BD_OPEN===true);
          try{ renderScan(
            (window.__SCAN_LAST || ((window.__HSCFG && window.__HSCFG.scan) ? window.__HSCFG.scan : null)) ? {scan:(window.__SCAN_LAST || window.__HSCFG.scan)} : null
          ); }catch(_eb){}
          return;
        }
        /* [FOLD-ROWS] 候选表头点击: 折叠态->展开到 80; 展开态->再加 200 只, 到顶后再点则收起 */
        if(t.getAttribute('data-scan-refresh')){
          if(e.preventDefault) e.preventDefault();
          if(window.__SCAN_AUTO && window.__SCAN_AUTO.busy) return;
          window.__SCAN_AUTO = { done:false, busy:true, err:'', ts:0 };
          try{ renderScan(_keepScan()); }catch(_eR0){}
          window.hsScanOnline({}).then(function(_o){
            var _n = hsNormScan(_o);
            if(!_n || !_n.rows || !_n.rows.length) throw new Error('空结果');
            _n.auto = true;
            try{ _HS_SCAN_CACHE = _n; }catch(_eR1){}
            window.__SCAN_LAST = _n;
            window.__SCAN_AUTO = { done:true, busy:false, err:'', ts:Date.now() };
            try{ if(window.__HSCFG) window.__HSCFG.scan = _n; }catch(_eR2){}
            try{ if(window.__INIT__) window.__INIT__.scan = _n; }catch(_eR3){}
            try{ renderScan({ scan:_n }); }catch(_eR4){}
          }).catch(function(_er){
            window.__SCAN_AUTO = { done:true, busy:false, err:String((_er&&_er.message)||_er||'失败').slice(0,40), ts:Date.now() };
            try{ renderScan(_keepScan()); }catch(_eR5){}
          });
          return;
        }
        if(t.getAttribute('data-row-toggle')){
          if(e.preventDefault) e.preventDefault();
          /* [FIX-ROWTOT] _tot 不能只认宿主的 __HSCFG.scan（真机常为空，导致 __ROW_N 永远停在 80） */
          var _tot = 0;
          try{
            if(window.__SCAN_LAST && window.__SCAN_LAST.rows) _tot = window.__SCAN_LAST.rows.length;
            if(!_tot && window.__HSCFG && window.__HSCFG.scan && window.__HSCFG.scan.rows) _tot = window.__HSCFG.scan.rows.length;
            if(!_tot && typeof _SNAP!=='undefined' && _SNAP && _SNAP.rows) _tot = _SNAP.rows.length;
          }catch(_eh){ _tot = 0; }
          if(window.__ROW_OPEN!==true){
            window.__ROW_OPEN = true;
            window.__ROW_N = Math.min(Math.min(_tot||80, 280), _tot||280);
          } else {
            var _nx = (window.__ROW_N||80) + 200;
            if(_nx >= _tot){ window.__ROW_OPEN = false; window.__ROW_N = 80; }
            else { window.__ROW_N = _nx; }
          }
          try{ renderScan(
            (window.__SCAN_LAST || ((window.__HSCFG && window.__HSCFG.scan) ? window.__HSCFG.scan : null)) ? {scan:(window.__SCAN_LAST || window.__HSCFG.scan)} : null
          ); }catch(_er){}
          return;
        }
        var cd = t.getAttribute('data-code');
        if(cd){
          if(sfire) return;
          sfire = true;
          setTimeout(function(){ sfire = false; }, 400);
          if(e.preventDefault) e.preventDefault();
          try{ if(typeof window.hsSwitch === 'function') window.hsSwitch(cd); }catch(_e){}
          return;
        }
      }
      t = t.parentNode;
    }
  }  /* [PROBE-SCAN-2] 页面内无 FileManager/Java, 无法直接落盘。
     改为把三路 scan 来源写进 box 的 data 属性, 供宿主 evaluateJavaScript 读取。
     零外部依赖, 不会再因少括号而静默失败。
     上一版 FileManager.local.readString(...) 少一对括号(应 local()),
     且页面内本无 FileManager, 故 scan_probe.txt 从未生成, 已废弃。 */
  try{
    if(box){
      box.setAttribute("data-scan-probe",
          "d="   + ((d&&d.scan&&d.scan.rows)?("rows"+d.scan.rows.length):"no")
        + " cfg=" + ((window.__HSCFG&&window.__HSCFG.scan&&window.__HSCFG.scan.rows)?("rows"+window.__HSCFG.scan.rows.length):"no")
        + " ini=" + ((window.__INIT__&&window.__INIT__.scan&&window.__INIT__.scan.rows)?("rows"+window.__INIT__.scan.rows.length):"no")
        + " t="   + new Date().toISOString());
    }
  }catch(_eP){ }
  if(!box) return;

  var sc = (d && d.scan) ? d.scan : null;
  if(!sc){ try{ sc = window.__HSCFG ? window.__HSCFG.scan : null; }catch(e){ sc = null; } }
  /* [FIX-SCAN-4] 收紧闸门: __HSCFG.scan 可能是 {} 这类真值但无 rows 的对象, 旧写法会让下面取 __INIT__ 的兜底整段跳过。 */
  if(sc && (!sc.rows || !sc.rows.length)) sc = null;
  /* [FIX-SCAN-3] 三级兜底: 页面自治(hsBoot)路径下 applyData 收到的是 hsCompute 的 payload,
     其中不含 scan; 而 __HSCFG.scan 只在页面初始化那一刻由 __HSCFG_INIT 决定, 之后恒为同一个值。
     若注入侧那一刻取不到(loadScan 返回 null), 卡片就永远停在「尚未扫描」。
     这里补一条不依赖注入时序的通道: 直接读 buildHTML 写进页面的 window.__INIT__(payload 快照),
     它由宿主在 showWeb 时与 cfg 一并写入, 是同一份数据, 生命周期与页面相同。 */
  if(!sc || !sc.rows || !sc.rows.length){
    try{
      var _ini = window.__INIT__;
      if(_ini && _ini.scan && _ini.scan.rows && _ini.scan.rows.length) sc = _ini.scan;
    }catch(_eS3){ }
  }
  /* [FIX-SNAP4] 第四级兜底: 三级注入通道全空时, 直接用源码内置的 _SNAP 全量快照(5023只)。
     它随文件一起存在, 不依赖宿主注入时序/FileManager/fetch, 保证卡片任何时候都有数据。
     仅在 sc 仍为空时生效, 不覆盖任何真实来源。 */
  if((!sc || !sc.rows || !sc.rows.length)){
    try{ if(typeof _SNAP!=='undefined' && _SNAP && _SNAP.rows && _SNAP.rows.length){ sc = _SNAP; } }catch(_eS4){ }
  }
  /* [FIX-SCAN-5] 已删除: 页面内不存在 loadScan(它定义在宿主侧第 1439 行),
     typeof loadScan === "function" 在 WebView 里恒 false, 整段是死代码。 */
  if(!sc || !sc.rows || !sc.rows.length){

    /* [FIX-SCAN-9] 不再无条件写空态。hsBoot 用自 fetch 的 payload 调 applyData 时不含 scan,
       会在 [FIX-SCAN-8] 补丁画好扫描卡之后把它刷回「尚未扫描」。
       这里改用三态: 已有真实数据 -> 保持不动; 从未有过 -> 才写空态。 */
    if(!box.getAttribute("data-scan-real")){
      /* [ENV-PROBE-DEL] 环境探针调试串已按用户要求删除(原先拼接 FileManager/Java/inj/cfg 四段), 空态只留正文。 */
      box.innerHTML = '<div class="empty">尚未扫描 · 点顶栏「扫描」看本次结果</div>';
    }
    return;
  }
  var rows = sc.rows;
  /* [SCAN-LAST] 记住本次渲染用的 sc, 折叠重渲染优先用它, 避免 __HSCFG.scan 为空时掉进空态 */
  try{ if(rows && rows.length){ window.__SCAN_LAST = sc; } }catch(_es){}
  /* [FIX-FULLPOOL] 全量数组化解包: fmt="arr8" 时每行为 [c,n,p,p1,p5,p20,amt,b],
     统一还原成渲染层习惯的对象字段, 下游 renderScan 一行都不用改。
     非 arr8(老对象格式/在线数据) 原样透传, 保证兼容。 */
  if(rows && rows.length && Object.prototype.toString.call(rows[0])==='[object Array]'){
    rows = rows.map(function(a){
      return { code:a[0], name:a[1], price:a[2], chg:a[3], p5:a[4], p20:a[5], amount:a[6], b:a[7] };
    });
  }
  /* [FIX-ALIAS] 短字段对象别名: 扫描器落盘的真实快照是 {c,n,p,p1,p5,p20,amt,b},
     而渲染层读 {code,name,price,chg,amount}。之前只处理了数组形态, 漏了这种短字段对象,
     导致代码/名称空、涨幅全 '--%' (真机数据全空的直接原因)。
     在首行检测到有 c 无 code 时统一补别名; 已是长字段的原样不动。 */
  try{
    if(rows && rows.length){
      var _r0 = rows[0];
      if(_r0 && _r0.c!==undefined && _r0.code===undefined){
        for(var _i=0;_i<rows.length;_i++){
          var _r = rows[_i]; if(!_r) continue;
          if(_r.code===undefined) _r.code = _r.c;
          if(_r.name===undefined) _r.name = _r.n;
          if(_r.price===undefined) _r.price = _r.p;
          if(_r.chg===undefined) _r.chg = (_r.p1!==undefined)? _r.p1 : _r.chg;
          if(_r.amount===undefined) _r.amount = _r.amt;
        }
      }
    }
  }catch(_eAL){}

  /* [TRADEABLE] 可交易性筛除 + 优先级排序。
     用户口径: 池子仍是全量 5023 只, 不是缩减标的, 而是把「系统认为能交易」的排到前面、且排除不能交易的。
     筛除(不删数据, 仅不计入可见列表): ①ST/退市/*ST ②现价<=0 或非数字 ③成交额为 0(停牌/无成交)。
     排序键(从主到次): ①5日与20日双正优先 ②双正中按20日涨幅降序 ③非双正按今日涨幅降序 ④最后按成交额降序。
     排序稳定: 均相等时保留原始顺序。 */
  var _allRows = rows;
  var _tradeable = [];
  var _blocked = 0;
  try{
    for(var _ti=0;_ti<_allRows.length;_ti++){
      var _t=_allRows[_ti]; if(!_t) continue;
      var _nm=String(_t.name||'');
      var _pr=Number(_t.price);
      var _am=Number(_t.amount);
      if(/ST|退/.test(_nm)){ _blocked++; continue; }
      if(!(_pr>0)){ _blocked++; continue; }
      if(!(_am>0)){ _blocked++; continue; }
      _tradeable.push(_t);
    }
    var _rank=function(r){
      var p5=Number(r.p5), p20=Number(r.p20), chg=Number(r.chg);
      if(isNaN(p5)) p5=0;
      var p20v=(isNaN(p20)?-9999:p20), chgv=(isNaN(chg)?-9999:chg);
      var am=(isNaN(Number(r.amount))?0:Number(r.amount));
      var dual=(p5>0 && p20v>0)?1:0;
      var crash=(chgv<=-5)?1:0;
      var abr=(p20v>60)?1:0;
      /* [QY-GATE-RANK v2] 修正排序方向(原 v1 把『待核』置顶, 导致首屏永远是待核)。
         口令: 用户打开页面要看到的是『能做的』, 不是『还不知道的』。
         权重: 可做(v)=0 置顶 · 距远(x)=1 · 破位(!)=2 · 待核(?)=3 沉底。 */
      var _gk = qyGate(r).k;
      var gate = (_gk==='v')?0:((_gk==='x')?1:((_gk==='!')?2:3));
      return { gate:gate, dual:dual, crash:crash, abr:abr, p20:p20v, chg:chgv, am:am, idx:0 };
    };
    var _deco=[];
    for(var _di=0;_di<_tradeable.length;_di++){ var _r2=_rank(_tradeable[_di]); _r2.idx=_di; _r2.row=_tradeable[_di]; _deco.push(_r2); }
    _deco.sort(function(a,b){
      if(a.gate!==b.gate) return a.gate-b.gate;
      if(a.crash!==b.crash) return a.crash-b.crash;
      if(a.dual!==b.dual) return b.dual-a.dual;
      if(a.abr!==b.abr) return a.abr-b.abr;
      if(a.dual===1 && b.dual===1 && a.abr===0 && b.abr===0){ if(b.p20!==a.p20) return b.p20-a.p20; }
      if(a.chg!==b.chg) return b.chg-a.chg;
      if(a.am!==b.am) return b.am-a.am;
      return a.idx-b.idx;
    });
    _tradeable = _deco.map(function(o){ return o.row; });
  }catch(_eTR){ _tradeable = _allRows; _blocked = 0; }
  rows = _tradeable;
  window.__SCAN_BLOCKED = _blocked;
  window.__SCAN_FULL = _allRows.length;
  try{ box.setAttribute("data-scan-real", "1"); }catch(_e9m){}   /* [FIX-SCAN-9] 标记已有真实数据, 后续空调用不再覆盖 */
  var h = '<div class="kv"><span>杠块</span><span>'+esc(sc.node||'--')+'</span></div>';
  h += '<div class="kv"><span>扫描时间</span><span>'+esc(String(sc.time||'').replace('T',' ').slice(0,16))+'</span></div>';
  /* [AUTO-UI] 刷新按钮 + 自动扫描状态, 让用户随时可强制重扫 */
  h += (function(){
    var st = window.__SCAN_AUTO || {};
    var tip = st.busy ? '正在联网扫描…' : (st.err ? ('扫描失败: ' + st.err) : (st.done ? '已自动刷新' : '点右侧刷新'));
    var col = st.busy ? '#c07a12' : (st.err ? '#b03030' : '#8a8f99');
    var src = sc.src === 'auto' ? '本机自刷' : (sc.inline ? '内联快照' : '文件快照');
    return '<div class="kv" data-scan-refresh="1" style="cursor:pointer;user-select:none">'
      + '<span style="opacity:.8">'+esc(src)+' · '+esc(tip)+'</span>'
      + '<span style="color:'+col+';font-weight:600">'+(st.busy?'扫描中…':'刷新 ⟳')+'</span></div>';
  })();
  /* [FRESH] 数据新鲜度状态条: 让用户一眼看出这份数据是不是今天的, 不用去猜。
     判定依据 sc.tradeDate(交易日) 与 now 的日期比较; 缺 tradeDate 时退化为用 time 的前 10 位。
     只做展示, 不触发任何网络请求, 保证打开即见、零延时。 */
  h += (function(){
    try{
      var _now = new Date();
      var _d2 = function(n){ return (n<10?'0':'')+n; };
      var _today = _now.getFullYear()+'-'+_d2(_now.getMonth()+1)+'-'+_d2(_now.getDate());
      var _td = String(sc.tradeDate||'').slice(0,10);
      if(!/^\d{4}-\d{2}-\d{2}$/.test(_td)) _td = String(sc.time||'').replace('T',' ').slice(0,10);
      var _ok = (_td === _today);
      var _hm = String(sc.time||'').replace('T',' ').slice(11,16);
      var _label = _ok ? ('已最新 · ' + (_hm||'--')) : ('非当日 · ' + (_td||'--'));
      var _bg = _ok ? 'rgba(34,160,90,.12)' : 'rgba(220,140,30,.16)';
      var _fg = _ok ? '#1e9b5a' : '#c07a12';
      return '<div style="margin:4px 0 6px;padding:4px 8px;border-radius:6px;background:'+_bg+';color:'+_fg+';font-size:12px;display:flex;justify-content:space-between;align-items:center">'
        + '<span>'+(_ok?'数据':'数据')+' '+esc(_td||'--')+' '+esc(_hm||'')+'</span>'
        + '<b>'+esc(_label)+'</b></div>';
    }catch(_eF){ return ''; }
  })();
   /* [KDJ-ONLY] 热门板块条已按用户要求移除(2026-12-07), 只保留 KDJ 金叉 */
  /* [FOLD-OUTER] 「候选与板块」为最外层开关: 默认只显示这一行,
     内部的候选数、股票表头、股票行、筛选板块全部不渲染。点开后才出现子项。 */
  var _oOpen = (window.__SEC_OPEN===true);
  h += '<div class="kv cntHead" data-sec-toggle="1" style="font-size:15px;font-weight:600;padding:12px 10px;margin-bottom:6px;border-radius:8px;background:rgba(255,255,255,.07);cursor:pointer;user-select:none;display:flex;justify-content:space-between;align-items:center">'
     + '<span>候选与 KDJ 金叉 '+(_oOpen?'▾':'▸')+'</span>'
     + '<span style="opacity:.65;font-weight:400;font-size:12px">'+(_oOpen?'点击收起':'点击展开')+'</span></div>';
  if(!_oOpen){
    box.innerHTML = h;
    if(!box.__scBound){ box.__scBound = true; box.addEventListener("click", sdispatch, false); }
    return;
  }
  /* [KDJ-SEL] 本轮筛选: KDJ 金叉且 K>=20 的个股, 按 K 值降序。
     数据来源: 全市场扫描快照 sc.rows(新浪行情 + 腾讯日K), 每行由 qyKDJCross 写入 kJ/dJ/xg。
     参数与交易软件一致 N=9 M1=3 M2=3; 金叉判定 K昨<=D昨 且 K今>D今 且 K今>=20。
     成交额门槛沿用扫描时的 5000 万 (只对达标的票算 KDJ), 未达标的票 xg 为空, 不参与筛选。 */
  var _kjRows = [];
  try{
    var _allR = (sc && sc.rows) ? sc.rows : null;
    if(_allR && _allR.length){
      for(var _ki=0;_ki<_allR.length;_ki++){
        var _kr = _allR[_ki];
        if(!_kr) continue;
        if(_kr.xg !== 1) continue;              /* 只要金叉 */
        var _kv = Number(_kr.kJ);
        if(!isFinite(_kv)) continue;
        if(_kv < 20) continue;                  /* K>=20 */
        _kjRows.push(_kr);
      }
      /* [KDJ-KSORT2] 判定为「可做」的置顶, 组内按 K 升序; 其余(未判/观察/不可做/L2回避)按 K 升序排后 */
      _kjRows.sort(function(x,y){
        var A=Number(x.kJ), B=Number(y.kJ);
        A=isFinite(A)?A:1e9; B=isFinite(B)?B:1e9;   /* 无效 K 值排最后 */
        var _m=window.__KDJ_JD_MAP||{}; var _jx=(x.jd)||_m[String((x.code||x.c)||'')]||null; var _jy=(y.jd)||_m[String((y.code||y.c)||'')]||null;
        var ay=(_jx && _jx.state==='可做')?0:1;
        var by=(_jy && _jy.state==='可做')?0:1;
        if(ay!==by) return ay-by;                    /* 可做组置顶 */
        return A-B;                                  /* 组内 K 升序 */
      });
    }
  }catch(_eKj){ _kjRows = []; }
  window.__KDJ_N = _kjRows.length;
  var _kjLive = 0;
  for(var _kl=0;_kl<_kjRows.length;_kl++){ if(_kjRows[_kl] && _kjRows[_kl].isLive) _kjLive++; }
  window.__KDJ_LIVE = _kjLive;
  if(true){
    var _kOpen = (window.__BD_OPEN===true);
    var kh = '<div class="kv bdHead" data-bd-toggle="1" style="cursor:pointer;user-select:none">'
      + '<span>KDJ 金叉(K≥20) '+_kjRows.length+' 只 '+(_kOpen?'▾':'▸')+'</span>'
      + '<span style="opacity:.65;margin-left:6px">'+(function(){
          if(!_kjRows.length) return '';
          if(_kjLive===_kjRows.length) return '实时';
          if(_kjLive===0) return '隔夜';
          return _kjLive+'/'+_kjRows.length+' 实时';
        })()+'</span>'
      + '<span style="opacity:.65">'+(_kOpen?'点击收起':'点击展开')+'</span>'
      + (function(){
          var _st = window.qyKDJudgeStat ? window.qyKDJudgeStat() : '';
          if(!_st) return '';
          return '<span style="margin-left:8px;color:#c07a12">'+esc(_st)+'</span>';
        })()
      + '</div>';
    if(_kOpen){
      if(!_kjRows.length){
        kh += '<div class="bdRow" style="opacity:.6">'
          + '<span class="bdName">暂无金叉个股(或尚未补齐日K)</span></div>';
      } else {
        kh += '<div class="bdList" data-bd-list="1">';
        /* [KDJ-JUDGE-BTN] 阶段二入口: 对这'+_kjRows.length+'只逐个跑完整交易系统判定 */
        kh += '<div class="bdRow" style="padding:6px 4px">'
           + '<button type="button" class="swBtn2" data-kdjudge="1" style="padding:4px 12px;font-size:13px">'
           + (window.__KDJ_JD_RUN ? '判定中...' : '跑交易系统判定') + '</button>'
           + '<span style="margin-left:8px;opacity:.65;font-size:12px">'
           + esc(window.qyKDJudgeStat ? window.qyKDJudgeStat() : '')
           + (window.__KDJ_JD_RUN ? '' : ' · 约'+Math.max(1,Math.round(_kjRows.length*1.2))+'秒')
           + '</span></div>';
        for(var _kn=0;_kn<_kjRows.length;_kn++){
          var _k1 = _kjRows[_kn]||{};
          var _kk = Number(_k1.kJ), _kd2 = Number(_k1.dJ);
          var _kRowCls = "bdRow" + (_kn<5 ? " bdTop" : "");
          kh += '<div class="' + _kRowCls + '">';
          kh += '<span class="bdTag">'+esc(String(_k1.c||'--'))+'</span>';
          kh += '<span class="bdName">'+esc(_k1.n||'--')+'</span>';
          kh += '<span class="bdPct"><i>K</i><b class="up">'+(isFinite(_kk)?f2(_kk,1):'--')+'</b></span>';
          kh += '<span class="bdPct"><i>D</i><b>'+(isFinite(_kd2)?f2(_kd2,1):'--')+'</b></span>';
          kh += (_k1.isLive ? '<span class="bdPct" style="opacity:.5"><i>●</i></span>' : '');
          /* [KDJ-JUDGE-UI] 阶段二结论标签: 可做 / 观察 / 不可做 / 无触发价 / 判定中 */
          kh += window.qyKDJudgeTag(_k1);
          kh += '</div>';
        }
        kh += '</div>';
      }
    }
    h += kh;
  }
  if(window.__CNT_OPEN===true){ h += '</div>'; }
   /* [KDJ-ONLY] 候选全池表与门槛说明已移除(2026-12-07), 界面只保留 KDJ 金叉列表 */
  box.innerHTML = h;
  /* 点行切股: 同样用事件委托, 避开内联 onclick(iOS WebView 可能被拦) */
  if(!box.__scanReady){
    box.__scanReady = true;
    var sfire = false;
    /* [FIX-BIND-9] 只绑 click。原代码同时绑 touchend, 移动端一次轻点会 click+touchend 各触发一次,
       两个分支先后翻转同一个状态位 -> 展开后立刻收起, 表现为「点了完全没反应」。
       且 __scanReady 是一次性锁, 若首绑发生在异常路径上就永不重绑; 改为幂等校验。 */
    if(!box.__scBound){
      box.__scBound = true;
      box.addEventListener('click', sdispatch, false);
    }
  }
}
/* 顶栏「扫描」: 弹层展示全部候选(卡片只展前几条时用全量), 点一行直接切股 */
function openScan(){
  var sc = null;
  try{ sc = (window.__LASTD && window.__LASTD.scan) ? window.__LASTD.scan : (window.__HSCFG ? window.__HSCFG.scan : null); }catch(_e0){ sc = null; }
  /* [FIX-SCAN-6] 原来这里把 <div id="scanBox"> 整个 removeChild 掉, 然后建 scanBox2 弹层。
     问题: renderScan() 第一行就是 var box=$('scanBox'); if(!box) return;
     所以只要用户点过一次顶栏「扫描」, 卡片容器就永久消失, 之后任何刷新/换股都会
     静默 return, 卡片永远停在「尚未扫描」。改为只隐藏原容器, 关闭弹层时恢复。 */
  var old = $('scanBox');
  if(old){ old.style.display = 'none'; }
  var box = document.createElement('div');
  box.id = 'scanBox2';
  var rows = (sc && sc.rows) ? sc.rows : [];
  var h = '<div class="swMask"></div><div class="swPanel">'
    + '<div class="swTitle">选股扫描</div>';
  if(!rows.length){
    h += '<div class="swTip">本机还没有扫描结果。需先跑一次扫描脚本, 生成 qiyun_scan.json 后重开页面。</div>';
  } else {
    h += '<div class="swTip">'+esc(sc.node||'--')+' · '+esc(String(sc.time||'').replace('T',' ').slice(0,16))+' · '+rows.length+' 只</div>';
    /* [KDJ-ONLY] 扫描弹层内板块聚合列表已移除(2026-12-07), 只保留 KDJ 金叉 */
    h += '<div style="max-height:52vh;overflow:auto;margin-top:8px">';
    h += '<table class="tb"><tr><th>股票</th><th>现价</th><th>今日</th><th>20日</th></tr>';
    var _CAP2 = 300;
    var _dr2 = (rows.length > _CAP2) ? rows.slice(0,_CAP2) : rows;
    if(rows.length > _CAP2){
      h += '<div class="kv" style="margin:4px 0"><span>仅显示前 '+_CAP2+' 只</span><span>共 '+rows.length+' 只</span></div>';
    }
    for(var i=0;i<_dr2.length;i++){
      var r = _dr2[i]||{};
      var c6 = scanCode6(r.code);
      h += '<tr'+(c6?(' data-code="'+c6+'" style="cursor:pointer"'):'')+'>'
         + '<td>'+esc(String(r.code||'').replace(/^(sh|sz)/i,''))+' '+esc(r.name||'')+'</td>'
         + '<td>'+f2(r.price,2)+'</td>'
         + '<td class="'+((Number(r.chg)>=0)?'up':'dn')+'">'+sgn(r.chg,2)+'%</td>'
         + '<td>'+sgn(r.p20,2)+'%</td></tr>';
    }
    h += '</table></div>';
  }
  h += '<div class="swRow"><button class="swBtn2" data-act="cancel" type="button">关闭</button></div></div>';
  box.innerHTML = h;
  document.body.appendChild(box);
  var sfired = false;
  function sdis(e){
    var t = e.target || e.srcElement;
    while(t && t !== box){
      if(t.getAttribute){
        var act = t.getAttribute('data-act');
        var cd  = t.getAttribute('data-code');
        if(act || cd){
          if(sfired) return;
          sfired = true;
          setTimeout(function(){ sfired = false; }, 400);
          if(e.preventDefault) e.preventDefault();
          if(act === 'cancel'){
            if(box.parentNode) box.parentNode.removeChild(box);
            var _sb = $('scanBox'); if(_sb) _sb.style.display = '';
            return;
          }
          if(cd){
            if(box.parentNode) box.parentNode.removeChild(box);
            var _sb2 = $('scanBox'); if(_sb2) _sb2.style.display = '';
            try{ if(typeof window.hsSwitch === 'function') window.hsSwitch(cd); }catch(_e){}
            return;
          }
        }
      }
      t = t.parentNode;
    }
  }
  box.addEventListener('click', sdis, false);
  box.addEventListener('touchend', sdis, false);
}

/* ================= 卖点状态 ================= */
function renderSells(d){
  var rows = d.sells||[];
  if(!rows.length){ $('sells').innerHTML='<div class="empty">当前没有需要警惕的卖点</div>'; return; }
  var h='';
  rows.forEach(function(r){
    var cls = r.state==='已到'?'bad':(r.state==='近'?'near':'mute');
    /* 方向优先用后端算好的 dir/up, 没有再按 kind 推 */
    var upwise;
    if(typeof r.up === 'boolean') upwise = r.up;
    else upwise = /盈|上沿|减仓/.test((r.kind||'')+'');
    var txt;
    /* 后端 dir 是 '已到'/'未到', 前端翻成人话 */
    var reached = (r.dir === '已到') || (r.dir === '已涨到') || (r.dir === '已跌破');
    if(r.state==='远'){ txt = upwise ? '还没到' : '还没破'; }
    else if(reached){ txt = upwise ? '已涨到' : '已跌破'; }
    else if(r.state==='近'){ txt = upwise ? '接近' : '逼近'; }
    else { txt = upwise ? '还没到' : '还没破'; }
    h += '<div class="sellrow">'
       + '<span class="nm '+cls+'">'+esc(r.name)+'</span>'
       + '<span class="pv '+cls+'">'+f2(r.trig,2)+'</span>'
       + '<span class="dg '+cls+'">'+txt+'</span></div>';
  });
  if(d.pos && d.pos.hold){
    h += '<div class="kv" style="margin-top:6px;border-top:1px solid #232a35;padding-top:7px">'
       + '<span>我的止损</span><span class="bad">'+f2(d.pos.stop,3)+' ('+esc(d.pos.stopWhy||'')+')</span></div>';
  }
  $('sells').innerHTML=h;
}

/* ================= 持仓 ================= */
function renderPos(d){
  var p = d.pos||{};
  if(!p.hold){
    var _e0 = '<div class="empty">当前空仓 · 可用现金 '+f2(d.cash,0)+' 元</div>';
    _e0 += '<div class="kvcap"><span class="k">决策动作</span><span class="v">'+esc(d.capTxt||'--')+'</span></div>';
    $('pos').innerHTML = _e0;
    return;
  }
  var cls = p.pnl>=0?'bad':'ok'; /* A股红涨绿跌 */
  var h='';
  h += '<div class="kv"><span>成本 / 股数</span><span>'+f2(p.cost,3)+' × '+p.shares+'</span></div>';
  var _pct = (typeof p.pct === "number" && isFinite(p.pct)) ? p.pct : p.pnlPct;
  h += '<div class="kv"><span>浮动盈亏</span><span class="'+cls+'">'+sgn(p.pnl,2)+' 元 ('+((typeof _pct==="number"&&isFinite(_pct))?sgn(_pct,2):"--")+'%)</span></div>';
  h += '<div class="kv"><span>止损位</span><span class="bad">'+f2(p.stop,3)+' <span class="mute" style="font-weight:400">('+esc(p.stopWhy||(p.stop>0?'结构位':'未定'))+')</span></span></div>';
  var _px = (typeof p.price === "number" && isFinite(p.price)) ? p.price : ((typeof d.price === "number") ? d.price : null);
  h += '<div class="kv"><span>距止损</span><span>'+((_px!==null && p.stop>0)?(f2(_px-p.stop,3)+" 元 ("+f2((_px-p.stop)/_px*100,2)+"%)"):"--")+'</span></div>';
  h += '<div class="kv"><span>保本位</span><span>'+f2(p.bePrice,3)+'</span></div>';
  /* [TIER-STOP] 主止损走档位止损时, 结构止损以"最后防线"单列, 同价不重复 */
  var _hlw0 = d.holdLine || {};
  var _stSw = (typeof _hlw0.stopStruct === "number") ? _hlw0.stopStruct : 0;
  if (_stSw > 0 && p.stop > 0 && Math.abs(_stSw - p.stop) > 1e-6) {
    var _sfTxt = f2(_stSw,3);
    if (_px > 0) _sfTxt += " · 距现价 " + f2((_px - _stSw) / _px * 100,2) + "%";
    h += '<div class="kv"><span>最后防线</span><span class="mute">'+_sfTxt+' (结构止损, 破了才认错)</span></div>';
  }
   /* [TIER-STOP-LINE] 档位止损单独成行: 与主止损、结构止损都不同才单列 */
   var _tsW = (typeof _hlw0.stopTier === "number") ? _hlw0.stopTier : 0;
   if (_tsW > 0 && Math.abs(_tsW - p.stop) > 1e-6 && Math.abs(_tsW - _stSw) > 1e-6) {
     var _tsTxt = f2(_tsW,3);
     if (_px > 0) _tsTxt += " · 距现价 " + f2((_px - _tsW) / _px * 100,2) + "%";
     h += '<div class="kv"><span>止损档位</span><span class="mute">'+_tsTxt+' ('+esc(_hlw0.stopTierName ? String(_hlw0.stopTierName) : "档位")+' 档位止损)</span></div>';
   }
  /* [FIX-TP1] 止盈首档: 双基准(距现价/距成本) + [COST-TP] 成本止盈独立成行 */
  var _hlw = d.holdLine || {};
  var _tpv = (typeof _hlw.tp === "number") ? _hlw.tp : 0;
  var _px2 = (typeof p.price === "number" && isFinite(p.price)) ? p.price : ((typeof d.price === "number") ? d.price : 0);
  var _beW = (typeof p.bePrice === "number" && isFinite(p.bePrice) && p.bePrice > 0) ? p.bePrice : 0;
  if (_tpv > 0) {
    var _tpTxt = f2(_tpv,3);
    if (_px2 > 0) _tpTxt += ' · 距现价 '+f2((_tpv-_px2)/_px2*100,2)+'%';
    if (_beW > 0) _tpTxt += ' · 距成本 '+f2((_tpv-_beW)/_beW*100,2)+'%';
    if (_hlw.tpKind) _tpTxt += ' ['+esc(_hlw.tpKind)+']';
    h += '<div class="kv"><span>止盈首档</span><span class="ok">'+_tpTxt+'</span></div>';
  } else {
    h += '<div class="kv"><span>止盈首档</span><span class="mute">未定 (无高于保本位的目标位)</span></div>';
  }
  /* [COST-TP] 成本止盈: 成本+手续费为基准, 与压力止盈并存, 谁先到算谁 */
  var _tcw = (typeof _hlw.tpCost === "number") ? _hlw.tpCost : 0;
  if (_tcw > 0) {
    var _tcTxt = f2(_tcw,3);
    if (_px2 > 0) _tcTxt += ' · 距现价 '+f2((_tcw-_px2)/_px2*100,2)+'%';
    if (_beW > 0) _tcTxt += ' · 距成本 '+f2((_tcw-_beW)/_beW*100,2)+'%';
    if (_hlw.tpCostBase) _tcTxt += ' ('+esc(_hlw.tpCostBase)+')';
    h += '<div class="kv"><span>成本止盈</span><span class="ok">'+_tcTxt+'</span></div>';
  } else {
    h += '<div class="kv"><span>成本止盈</span><span class="mute">-- (成本或股数缺失)</span></div>';
  }
  /* [FIX-TPPLAN] 分批止盈三档 + 移动止盈线 (WebView 卡片), 与原生表同源 */
  var _t2w = (typeof _hlw.tp2 === "number") ? _hlw.tp2 : 0;
  var _t3w = (typeof _hlw.tp3 === "number") ? _hlw.tp3 : 0;
  var _trw = (typeof _hlw.trail === "number") ? _hlw.trail : 0;
  if (_t2w > 0 || _t3w > 0) {
    var _plTxt = "";
    if (_t2w > 0) _plTxt += "二档 " + f2(_t2w,3);
    if (_t3w > 0) _plTxt += (_plTxt ? "  ·  " : "") + "三档 " + f2(_t3w,3) + " (清仓)";
    if (_px2 > 0) _plTxt += " · 距现价 " + f2((_t2w - _px2) / _px2 * 100,2) + "% / " + f2((_t3w - _px2) / _px2 * 100,2) + "%";
    h += '<div class="kv"><span>分批止盈</span><span class="near">'+_plTxt+'</span></div>';
  }
  if (_trw > 0) {
    var _trTxt = f2(_trw,3);
    if (_px2 > 0) _trTxt += " · 距现价 " + f2((_trw - _px2) / _px2 * 100,2) + "%";
    if (typeof _hlw.trailPct === "number") _trTxt += " · 较成本 " + (_hlw.trailPct >= 0 ? "+" : "") + f2(_hlw.trailPct,2) + "%";
    h += '<div class="kv"><span>移动止盈</span><span class="ok">'+_trTxt+'</span></div>';
  }
  if (typeof _hlw.tpStage === "string" && _hlw.tpStage) {
    var _stTxt = esc(_hlw.tpStage) + ((typeof _hlw.tpTip === "string" && _hlw.tpTip) ? (" · " + esc(_hlw.tpTip)) : "");
    h += '<div class="kv"><span>止盈进度</span><span class="mute">'+_stTxt+'</span></div>';
  }
  h += '<div class="kv"><span>T+1</span><span class="'+(p.t1?'near':'ok')+'">'+(p.t1?'今日锁定 · 明日可卖':'已解锁 · 今日可卖')+'</span></div>';
  $('pos').innerHTML=h;
}

/* [C方案] 中枢展示文本: 已失效的中枢不再冒充“当前区间” */
function _zsTxt(z){
  if(!z || !(z.zg>0) || !(z.zd>0)) return "无";
  var range = f2(z.zd,2)+" ~ "+f2(z.zg,2);
  if(z.zsState==="up"){
    var pct = Math.round((z.distPct||0)*100);
    return "<span style='color:#FF9F43'>"+range+" (已上破 "+pct+"%, 失效)</span>";
  }
  if(z.zsState==="down"){
    var pct2 = Math.round((z.distPct||0)*100);
    return "<span style='color:#FF9F43'>"+range+" (已下破 "+pct2+"%, 失效)</span>";
  }
  return range;
}
/* ================= 结构 ================= */
function renderStruct(d){
  var s = d.st||{};
  var h='';
  h += '<div class="kv"><span>状态 / 笔方向</span><span>'+_qyTag3Html(s)+' · '+(s.up?'向上':'向下')+'</span></div>';
  h += '<div class="kv"><span>MA5 / MA10 / MA20</span><span>'+f2(s.ma5,2)+' / '+f2(s.ma10,2)+' / '+f2(s.ma20,2)+'</span></div>';
  h += '<div class="kv"><span>中枢区间</span><span class="pk">'+_zsTxt(d.zs)+'</span></div>';
  h += '<div class="kv"><span>道氏</span><span>'+(d.pb?'次级折返(减弱)':'非折返')+'</span></div>';
  h += '<div class="kv"><span>量能 / 20日均量</span><span>'+(d.volTxt||'--')+'</span></div>';
  $('struct').innerHTML=h;
}

/* ================= 形态判据层 (38子类) ================= */
/* [FIX-TYPES] 判据层已在 api.types 里但从未被调用, 本函数把结果显示出来 */
function renderTypes(d){
  var box=$("types"); if(!box) return;
  var ts=d ? d.types : null;
  if(!ts || !ts.length){ box.innerHTML='<div class="empty">判据层无数据 · K线不足60根或未接入</div>'; return; }
  var hits=[],miss=[];
  for(var i=0;i<ts.length;i++){ var t=ts[i]; if(!t) continue; (t.hit?hits:miss).push(t); }
  var h='';
  h += '<div class="kv"><span>命中 / 全量</span><span>'+hits.length+' / '+ts.length+'</span></div>';
  for(var i=0;i<hits.length;i++){
    var t=hits[i];
    h += '<div class="kv"><span>'+t.code+' '+esc(t.name)+'</span><span>'+esc(t.why||'-')+'</span></div>';
  }
  if(miss.length){
    var mn=[];
    for(var j=0;j<miss.length;j++){ mn.push(miss[j].code); }
    h += '<div class="kv"><span>未命中</span><span>'+mn.join(' ')+'</span></div>';
  }
  box.innerHTML=h;
}

/* ================= 声音 ================= */
var _ac=null;
function beep(freq,dur,type){
  try{
    if(!_ac){ var AC=window.AudioContext||window.webkitAudioContext; if(!AC)return; _ac=new AC(); }
    if(_ac.state==='suspended'){ _ac.resume(); }
    var o=_ac.createOscillator(), g=_ac.createGain();
    o.type=type||'sine'; o.frequency.value=freq||880;
    g.gain.value=0.14;
    o.connect(g); g.connect(_ac.destination);
    var t0=_ac.currentTime;
    g.gain.setValueAtTime(0.14,t0);
    g.gain.exponentialRampToValueAtTime(0.001,t0+(dur||0.18));
    o.start(t0); o.stop(t0+(dur||0.18));
  }catch(e){}
}
function beepBuy(){ beep(960,0.12); setTimeout(function(){beep(1280,0.16);},130); }
function beepSell(){ beep(420,0.16,'square'); setTimeout(function(){beep(320,0.22,'square');},150); }

/* ================= 提醒去重 ================= */
/* 指纹 = 动作类型 + 触发到的关键位 + 买点号; 同一条 10 分钟内不重复喊 */
function makeKey(a){
  if(!a) return '';
  return (a.tone||'')+'|'+(a.no||'')+'|'+(a.hit||'');
}
function maybeAlert(d){
  var a = d.act;
  if(!a || !a.alert) { ST.lastKey=''; return; }
  var key = makeKey(a);
  if(key===ST.lastKey) return;
  var now = Date.now();
  if(ST.alertAt && now-ST.alertAt < 10*60*1000 && key===ST.lastKey2) return;
  ST.lastKey = key; ST.lastKey2 = key; ST.alertAt = now;
  /* 界面闪光 */
  var el = $('act'); if(el){ el.classList.remove('flash'); void el.offsetWidth; el.classList.add('flash'); }
  var tp = $('topPrice'); if(tp){ tp.classList.remove('flash'); void tp.offsetWidth; tp.classList.add('flash'); }
  /* 声音 */
  if(a.tone==='buy') beepBuy(); else if(a.tone==='sell'||a.tone==='warn') beepSell(); else beep(760,0.14);
  /* 交给 Scriptable 发系统通知 */
  try{
    var _t = (ST.code || '') + ' ' + (ST.name || '') + ' ' + (a.alertTitle || '提醒');
    var _b = (a.text || '') + ' 现价 ' + f2(ST.price);
    window.__pending = window.__pending || [];
    window.__pending.push({ title: _t, body: _b });
    if(window.__notify) window.__notify(_t, _b);
  }catch(e){}
}

/* ================= 总入口 ================= */
function applyData(d){
  if(!d) return;
  /* [SWIPE] 记住最近一次数据: 旋转屏幕后需要重绘走势图 */
  window.__LASTD = d;
  try{ if(typeof initSwipe==='function') initSwipe(); }catch(_eSW){}
  try{
    ST.code = d.code||ST.code; ST.name = d.name||ST.name;
    if(d.price){ ST.prev = ST.price||d.price; ST.price = d.price; }
    /* 顶栏 */
    if($('topCode')) $('topCode').textContent = (d.code||'')+' '+((d.name||'').slice(0,6));
    if($('topPrice')) $('topPrice').textContent = f2(d.price,2);
    if($('topChg')){
      var chg = (d.chgPct!=null?d.chgPct:null);
      $('topChg').textContent = (chg==null?'--':sgn(chg,2)+'%');
      $('topChg').className = (chg==null)?'':(chg>=0?'up':'dn');
    }
    if($('upTime')) $('upTime').textContent = d.upTime||'';
    ST.lastDataAt = Date.now();
    /* 换股成功: 撤掉浮层, 清掉超时定时器 */
    if(document.getElementById('swBox')){
      if(window.__swTmo){ clearTimeout(window.__swTmo); window.__swTmo = null; }
      try{ swCancel(); }catch(e){}
    }
    if($('stBadge')) $('stBadge').textContent = (d.st ? (d.st.stateTxt || d.st.state || '') : '');
    /* 六块渲染: 每块独立 try, 单块抛错不影响其余 */

var _blocks=[renderAct,renderHold,renderMap,renderScan,renderFlowL3,renderBuys,renderSells,renderPos,renderStruct,renderTypes,renderTrend];
    var _bad=[];
    for(var _i=0;_i<_blocks.length;_i++){
      try{ _blocks[_i](d); }catch(_e){ _bad.push(_e.message); }
    }
    if(_bad.length && $("foot")) $("foot").textContent="部分渲染异常: "+_bad.join(" | ");
    /* 在线灯 */
    var ld=$('liveDot'), lt=$('liveTxt');
    if(ld) ld.className='live ok';
    if(lt) lt.textContent = '实时';
    maybeAlert(d);
  }catch(e){
    if($('foot')) $('foot').textContent = '渲染异常: '+e.message;
  }
}

    /* ===== [SWIPE] 横向连续拖动: 价格地图与走势折线同画布叠加 =====
   走势折线已画进 renderMap 的坐标系统(共用 Y 轴), 本层只负责让 200% 宽画布
   能被手指横向连续拖动(无翻页/无吸附)。仅在横向意图确立后才 preventDefault,
   纵向手势交还页面滚动。纯展示层, 不参与任何计算。 */
function initSwipe(){
  var box = document.getElementById("swbox");
  var cv  = document.getElementById("swcanvas");
  if(!box || !cv || box.__swReady) return;
  var off = 0, minOff = 0, cw = 0, vw = 0, cwReady = false;
  /* [FIX4-C] 画布宽 = 可视宽 x SW_WIDE, 与 CSS --sw-wide 必须一致; 改这一处即可同时改样式与坐标推导 */
  var SW_WIDE = 2.0;
  /* [MAP-ZOOM] 缩放倍率作用于整个画布内容层(HTML 绝对定位 div 与多个独立 SVG 一起缩),
     绝不改 viewBox —— 改 viewBox 只缩 SVG, 会和绝对定位的价位标签错位。
     transform-origin 固定左上角, translateX(off) 与 scale(kz) 互不干扰;
     缩放后内容总宽 = cw*kz, 所以 minOff 必须按 kz 重算。 */
  var kz = 1, KZ_MIN = 0.7, KZ_MAX = 3.0;
  function measure(){
    vw = box.clientWidth || 1;
    cw = cv.offsetWidth || 0;
    /* [FIX4-B] 空画布保护: applyData 里 initSwipe() 在 renderMap 之前调用,
       此时 swcanvas 内还是空的, offsetWidth 可能为 0 -> cw 退成 vw 会让 minOff 恒为 0, 横向拖动直接失效,
       而且 initSwipe 只跑一次(__swReady 上锁), 之后再也没机会纠正。
       这里不再用 vw 兜底, 改为按声明倍率估算, 并把「宽度是否已可用」暴露出去。 */
    cwReady = cw > 0;
    if(!cwReady) cw = Math.round(vw * SW_WIDE);
    minOff = Math.min(0, vw - cw * kz) /* [ZOOM-ORIG] 保留 kz: 缩放后需能拖到最右 */;   /* [MAP-ZOOM] 缩放后可视宽按 kz 折算 */
    if(off > 0) off = 0;
    if(off < minOff) off = minOff;
  }
  function paint(anim){
    cv.style.transition = anim ? "transform .32s cubic-bezier(.22,.61,.36,1)" : "none";
    cv.style.transform = "translateX(" + off.toFixed(1) + "px) scale(" + kz.toFixed(3) + ")";
    pinRight(anim);
  }
  /* 右对齐价签钉在可视区右端: 画布平移 off 后, 反向补偿 -off */
  function pinRight(anim){
    /* [VP-7-PIN] 同时接管两类: data-pin=r 价签(基础变换 translateX(-100%))
       与 data-pin=v VP条容器(基础变换为空, 靠 left:0;right:0 定位, 只需反向补偿 → 钉在可视区) */
    var list = cv.querySelectorAll ? cv.querySelectorAll("[data-pin=r],[data-pin=v]") : [];
    /* [MAP-ZOOM] 父级已 scale(kz), 这里的补偿量会被同样放大, 所以先除回 kz,
       否则缩放后右端价签与 VP 条会横向跑偏。 */
    var fix = " translateX(" + (-off / (kz || 1)).toFixed(1) + "px)";
    for(var q=0;q<list.length;q++){
      var el = list[q];
      el.style.transition = anim ? "transform .32s cubic-bezier(.22,.61,.36,1)" : "none";
      var isV = (el.getAttribute && el.getAttribute("data-pin") === "v");
      var base = el.__pinBase;
      if(isV){
        base = "";
      } else if(base === undefined){
        base = (el.className && el.className.indexOf("nowtag")>=0)
          ? "translateX(-100%) translateY(-50%)"
          : "translateX(-100%)";
        el.__pinBase = base;
      }
      el.style.transform = base + fix;
    }
  }
  function clamp(v){
    if(v > 0) return v * 0.35;
    if(v < minOff) return minOff + (v - minOff) * 0.35;
    return v;
  }
  var sx = 0, sy = 0, lock = 0, lastX = 0, lastT = 0, vel = 0, base = 0;
  function onStart(e){
    var t = e.touches ? e.touches[0] : e;
    measure();
    sx = t.clientX; sy = t.clientY;
    lastX = sx; lastT = Date.now(); vel = 0; base = off;
    lock = 0;
    if(cv.__raf){ try{ cancelAnimationFrame(cv.__raf); }catch(_){} cv.__raf = 0; }
    cv.style.transition = "none";
  }
  function onMove(e){
    var t = e.touches ? e.touches[0] : e;
    var dx = t.clientX - sx, dy = t.clientY - sy;
    if(!lock){
      if(Math.abs(dx) < 6 && Math.abs(dy) < 6) return;
      if(Math.abs(dx) > Math.abs(dy) * 1.2) lock = 1;
      else { lock = 2; return; }
    }
    if(lock !== 1) return;
    if(e.cancelable) e.preventDefault();
    var now = Date.now();
    var dt = now - lastT;
    if(dt > 0){ vel = (t.clientX - lastX) / dt; lastT = now; lastX = t.clientX; }
    off = clamp(base + dx);
    cv.style.transform = "translateX(" + off.toFixed(1) + "px) scale(" + kz.toFixed(3) + ")";
    pinRight(false);   /* [VP-7-PIN] 拖动每一帧都补偿, 否则条会跟着画布滑走, 松手才跳回 */
  }
  function onEnd(e){
    if(lock !== 1){ lock = 0; return; }
    lock = 0;
    var glide = vel * 160;
    var target = off + glide;
    if(target > 0) target = 0;
    if(target < minOff) target = minOff;
    off = target;
    paint(true);
    vel = 0;
  }
  box.addEventListener("touchstart", onStart, {passive:true});
  box.addEventListener("touchmove", onMove, {passive:false});
  box.addEventListener("touchend", onEnd, {passive:true});
  box.addEventListener("touchcancel", onEnd, {passive:true});
  window.addEventListener("resize", function(){ measure(); paint(false); });
  window.__swReset = function(v){ measure(); off = (typeof v === "number") ? v : 0; if(off > 0) off = 0; if(off < minOff) off = minOff; paint(false); };
  window.__swOffset = function(){ return off; };
  window.__swRepin = function(a){ pinRight(!!a); };
  /* [FIX4-D] 渲染完成后强制重算: renderMap 逐完内容再调一次, 把 initSwipe 早跑造成的空画布误差补正。
     只在「之前宽度未就绪」时改动 off, 避免用户正在拖动时被跳位置。 */
  window.__swRemeasure = function(){
    var was = cwReady;
    measure();
    if(!was && cwReady){ off = 0; if(off < minOff) off = minOff; }
    paint(false);
    return { vw: vw, cw: cw, minOff: minOff, ready: cwReady };
  };
  measure(); paint(false);
  /* ===== [MAP-ZOOM] 双指捏合缩放 + 双击复位 =====
     只改 kz 与 minOff, 不改任何数据与坐标逻辑。
     捏合时以“两指中点相对于画布的位置”为锚点, 让手指下的那根线不动, 手感才对。
     单指拖动仍归 onStart/onMove/onEnd 管, 这里只接管 touches.length>=2 的情形。 */
  var zD0 = 0, zK0 = 1, zOff0 = 0, zCx = 0, zCy = 0, zOn = 0, zDX0 = 0, zDY0 = 0, zMode = 0;
  function zDist(t1,t2){
    var dx = t1.clientX - t2.clientX, dy = t1.clientY - t2.clientY;
    return Math.sqrt(dx*dx + dy*dy) || 1;
  }
  function zApply(){
    measure();   /* 按新 kz 重算 minOff 并夹住 off */
    if(off > 0) off = 0;
    if(off < minOff) off = minOff;
    cv.style.transition = "none";
    cv.style.transform = "translateX(" + off.toFixed(1) + "px) scale(" + kz.toFixed(3) + ")";
    pinRight(false);
  }
  function onZStart(e){
    if(!e.touches || e.touches.length < 2) return;
    zOn = 1;
    measure();
    if(cv.__raf){ try{ cancelAnimationFrame(cv.__raf); }catch(_){} cv.__raf = 0; }
    zD0 = zDist(e.touches[0], e.touches[1]);
    /* [VZOOM-GEST-DIR] 记住起始的横/纵分量, 用来判断这次捏合是想缩时间轴还是想缩价格轴 */
    zDX0 = Math.abs(e.touches[0].clientX - e.touches[1].clientX);
    zDY0 = Math.abs(e.touches[0].clientY - e.touches[1].clientY);
    zMode = 0;
    zK0 = kz;
    zOff0 = off;
    var r = box.getBoundingClientRect();
    zCx = ((e.touches[0].clientX + e.touches[1].clientX) / 2) - r.left;
    zCy = ((e.touches[0].clientY + e.touches[1].clientY) / 2) - r.top;
  }
  function onZMove(e){
    if(!zOn || !e.touches || e.touches.length < 2) return;
    if(e.cancelable) e.preventDefault();
    var d = zDist(e.touches[0], e.touches[1]);
    /* [VZOOM-GEST-DIR] 首次移动判定意图: 纵向分量 > 横向 1.2 倍 -> 判为缩价格轴, 横向不动;
       反过来判为缩时间轴, 价格轴不动。判定一次后锁定, 中途不再改口, 手感才稳。 */
    if(!zMode){
      var dxn = Math.abs(e.touches[0].clientX - e.touches[1].clientX);
      var dyn = Math.abs(e.touches[0].clientY - e.touches[1].clientY);
      if(Math.abs(dxn - zDX0) < 3 && Math.abs(dyn - zDY0) < 3) return;  /* 还没明显动 */
      zMode = (dyn > dxn * 1.2) ? 2 : 1;
    }
    if(zMode === 2){ if(e.cancelable) e.preventDefault(); return; }
    var k = zK0 * (d / zD0);
    if(k < KZ_MIN) k = KZ_MIN;
    if(k > KZ_MAX) k = KZ_MAX;
    kz = k;
    /* 锚点保持: 手指中点对应的内容坐标 = (zCx - zOff0)/zK0, 缩放后让它仍落在 zCx */
    off = zCx - ((zCx - zOff0) / zK0) * kz;
    zApply();
  }
  function onZEnd(e){
    if(!zOn) return;
    if(e.touches && e.touches.length >= 2) return;
    zOn = 0;
    zApply();
  }
  box.addEventListener("touchstart", onZStart, {passive:true});
  box.addEventListener("touchmove", onZMove, {passive:false});
  box.addEventListener("touchend", onZEnd, {passive:true});
  box.addEventListener("touchcancel", onZEnd, {passive:true});
  /* 双击复位: 手机上最容易操作的“缩回去”方式 */
  var dbT = 0;
  box.addEventListener("dblclick", function(){
    kz = 1; zApply(); paint(true);
  });
  /* 双指轻点(双击的触屏等价物): 300ms 内两次双指落下即复位 */
  box.addEventListener("touchstart", function(e){
    if(!e.touches || e.touches.length !== 2) return;
    var now = Date.now();
    if(now - dbT < 320){
      /* 与 dblclick 同语义: 在自动 / 聚焦K线 之间切换 */
      kz = 1; zApply(); dbT = 0;
      try{
        if(window.__vFocusOn){ window.__vFocusOn = 0; vReset(true); }
        else if(window.__mapVfocus && window.__mapVfocus()){ window.__vFocusOn = 1; }
        vRedraw();
      }catch(_eT){}
      return;
    }
    dbT = now;
  }, {passive:true});
  window.__mapZoom = function(v){
    if(typeof v === "number" && v > 0){ kz = Math.max(KZ_MIN, Math.min(KZ_MAX, v)); }
    zApply(); paint(false);
    return kz;
  };
  window.__mapScale = function(){ return kz; };

  /* ===== [VZOOM-GEST] 价格轴(纵向)缩放与平移 =====
     与上面的 [MAP-ZOOM] 各管一条轴, 互不干扰:
       [MAP-ZOOM] / kz  -> 横向时间轴缩放(translateX + scale(kz))
       [VZOOM-GEST]     -> 纵向价格轴视窗, 只改 window.__VW.c / .h 后重绘
     重绘走 renderMap(window.__LASTD), 因为 y() 的 hi/lo 就来自 __VW,
     重画一次, 网格/中枢带/FVG/蜡烛/VP/POC/VWAP/折线/价签全部自己跟上。
     性能: 重绘走 requestAnimationFrame 合帧, 一帧最多画一次。 */
  function vwGet(){
    var v = window.__VW;
    if(!v || !(v.h > 0) || !(v.c > 0)) return null;
    return v;
  }
  /* 视窗合法性: 半幅夹在 [autoH*0.25, autoH*4], 且上沿不得高于最高离群值过多 */
  function vwClamp(c, h){
    var v = vwGet();
    if(!v) return null;
    var aH = v.autoH > 0 ? v.autoH : (v.h > 0 ? v.h : 1);
    /* [VZOOM-MINFLOOR] 下限原为 aH*0.25: 对 601212 这类「K线在下方、价位在上方」的票,
       aH 被上方 FVG/POC 撑到 1.46, 下限 0.36 -> 最小窗口跨度 0.72, 而 K 线幅度只有 0.24,
       于是捏到最底 K 线也最多占 33%, 用户永远看不到「舒服的 K 线」。
       改为 0.06aH 且不超过现价 3% 的两倍, 保证单根 K 线能铺满画布。 */
    var _pc0 = v.mid > 0 ? v.mid : c;
    /* [FIX-ZOOMFLOOR] 旧下限 0.06aH 对 601212 约 0.088, 而单根日K振幅只 0.03 左右,
       于是能捏到画布上只剩一根蜡烛(用户截图二: 整屏一根 K + 一个日期)。
       改为按「最少保留 12 根 K 线的价格跨度」定下限:
       floor = max(近12根高低跨度, 现价*2%) * 0.6。
       拿不到 K 线时才退回旧的 0.06aH, 保证不会卡死缩放。 */
    var _fFloor = 0;
    try{
      var _d0 = window.__LASTD || null;
      var _kl0 = _d0 && _d0.kline ? _d0.kline : null;
      if(_kl0 && _kl0.length){
        var _st = Math.max(0, _kl0.length - 12);
        var _l12 = 0, _h12 = 0;
        for(var _k0 = _st; _k0 < _kl0.length; _k0++){
          var _b0 = _kl0[_k0]; if(!_b0) continue;
          var _hh = Number(_b0.h), _ll = Number(_b0.l), _cc0 = Number(_b0.c);
          if(!(_hh > 0)) _hh = _cc0;
          if(!(_ll > 0)) _ll = _cc0;
          if(!(_hh > 0)) continue;
          if(_h12 === 0 || _hh > _h12) _h12 = _hh;
          if(_l12 === 0 || _ll < _l12) _l12 = _ll;
        }
        if(_h12 > 0 && _l12 > 0 && _h12 > _l12){
          /* [FIX-ZOOMFLOOR2] 系数 0.3 是错的: 乘 0.3 反而把窗口压得比旧下限更窄,
             等于没修。口径改为「窗口至少要装得下近12根的完整高低跨度」,
             即系数 >= 1.0, 再留 25% 呼吸。这样捏到最底也是 12 根铺满而不是 1 根。 */
          _fFloor = (_h12 - _l12) * 1.25;
        }
      }
    }catch(_eZF){}
    if(!(_fFloor > 0)) _fFloor = Math.min(aH * 0.06, _pc0 * 0.06);
    if(!(_fFloor > 0)) _fFloor = aH * 0.01;
    var lo = _fFloor, hi = aH * 4.0;
    if(h < lo) h = lo;
    if(h > hi) h = hi;
    /* 顶部上限: 允许拉到离群值(如 14.93)之上, 但再多给 2% 余量就够, 防止拖到虚空 */
    var top = v.mid > 0 ? v.mid : c;
    for(var oi=0; oi < (v.out||[]).length; oi++){ if(v.out[oi] > top) top = v.out[oi]; }
    var topCap = top * 1.02;
    if(c + h > topCap) c = topCap - h;
    /* 底部下限: 不低于现价腰折, 免得拖到 0 附近全是空白 */
    var botCap = (v.mid > 0 ? v.mid : c) * 0.55;
    if(c - h < botCap) c = botCap + h;
    if(!(c > 0)) c = v.c;
    return { c:c, h:h };
  }
  var vrPending = 0;
  function vRedraw(){
    if(vrPending) return;
    vrPending = 1;
    var run = function(){
      vrPending = 0;
      var d = window.__LASTD;
      if(!d || typeof renderMap !== "function") return;
      try{ renderMap(d); }catch(_eVR){}
    };
    if(window.requestAnimationFrame) requestAnimationFrame(run);
    else setTimeout(run, 16);
  }
  function vSet(c, h){
    var v = vwGet();
    if(!v) return false;
    var r = vwClamp(c, h);
    if(!r) return false;
    v.c = r.c; v.h = r.h; v.manual = 1;
    vRedraw();
    return true;
  }
  /* 复位回「自动适配有效区」: 清 manual, 由 renderMap 重新走自动定标 */
  function vReset(anim){
    var v = window.__VW;
    if(v) v.manual = 0;
    vRedraw();
  }

  var vOn = 0, vD0 = 0, vH0 = 0, vC0 = 0, vMidY = 0, vAxis = 0;
  function vDistY(t1,t2){ return Math.abs(t1.clientY - t2.clientY) || 1; }
  function vOnStart(e){
    if(!e.touches || e.touches.length < 2) return;
    var v = vwGet();
    if(!v) return;
    vOn = 1;
    vD0 = vDistY(e.touches[0], e.touches[1]);
    vH0 = v.h; vC0 = v.c;
    var r = box.getBoundingClientRect();
    vMidY = ((e.touches[0].clientY + e.touches[1].clientY)/2) - r.top;
    /* 手上那一点对应的价格, 缩放时让它尽量不动 */
    vAxis = v.c + v.h * (1 - 2 * (vMidY / (v.H || 330)));
  }
  function vOnMove(e){
    if(!vOn || !e.touches || e.touches.length < 2) return;
    /* [VZOOM-GEST-DIR] 横向占优就让给 [MAP-ZOOM], 这里不动价格轴 */
    var dxn2 = Math.abs(e.touches[0].clientX - e.touches[1].clientX);
    var dyn2 = Math.abs(e.touches[0].clientY - e.touches[1].clientY);
    if(dxn2 > dyn2 * 1.2) return;
    if(typeof zMode !== 'undefined' && zMode === 1) return;   /* 已判为横向, 纵向让路 */
    var d = vDistY(e.touches[0], e.touches[1]);
    if(d < 2) return;
    if(window.__VW && window.__VW.manual && vH0 && Math.abs(d - vD0) < 3) return;
    if(e.cancelable) e.preventDefault();
    var nh = vH0 * (vD0 / d);   /* 两指纵向拉开 -> 看得更细 -> 半幅变小 */
    var v = vwGet();
    if(!v) return;
    var aH = v.autoH > 0 ? v.autoH : vH0;
    var lo = aH*0.25, hi = aH*4.0;
    if(nh < lo) nh = lo; if(nh > hi) nh = hi;
    /* 锚点: 保持手指中点那一档价格不动 */
    var frac = 1 - 2 * (vMidY / (v.H || 330));
    var nc = vAxis - nh * frac;
    vSet(nc, nh);
  }
  function vOnEnd(e){
    if(!vOn) return;
    if(e.touches && e.touches.length >= 2) return;
    vOn = 0;
  }
  box.addEventListener("touchstart", vOnStart, {passive:true});
  box.addEventListener("touchmove", vOnMove, {passive:false});
  box.addEventListener("touchend", vOnEnd, {passive:true});
  box.addEventListener("touchcancel", vOnEnd, {passive:true});

  /* 纵向拖动平移价格轴: 单指是横向拖动(onMove 已接管), 这里用右键/双子指都别扭,
     改为「双指同向上下移」太挑手感, 因此改用一条更稳的入口:
     单指在纵向轴带(右侧 46px 价签条)上拖动 = 平移价格轴。 */
  var vpOn = 0, vpY0 = 0, vpC0 = 0, vpT0 = 0;
  function onPanStart(e){
    if(!e.touches || e.touches.length !== 1) return;
    var t = e.touches[0];
    var r = box.getBoundingClientRect();
    if(t.clientX - r.left < r.width - 52) return;   /* 只在最右侧竖条区生效 */
    var v = vwGet(); if(!v) return;
    vpOn = 1; vpY0 = t.clientY; vpC0 = v.c; vpT0 = Date.now();
  }
  function onPanMove(e){
    if(!vpOn || !e.touches || e.touches.length !== 1) return;
    var t = e.touches[0];
    if(e.cancelable) e.preventDefault();
    var v = vwGet(); if(!v) return;
    var H = v.H || 330;
    var dyPx = t.clientY - vpY0;
    /* 手指下移 -> 想看更低的价格 -> 中心价下移 */
    var dc = -(dyPx / H) * (v.h * 2);
    vSet(vpC0 + dc, v.h);
  }
  function onPanEnd(e){
    if(!vpOn) return;
    vpOn = 0;
  }
  box.addEventListener("touchstart", onPanStart, {passive:true});
  box.addEventListener("touchmove", onPanMove, {passive:false});
  box.addEventListener("touchend", onPanEnd, {passive:true});
  box.addEventListener("touchcancel", onPanEnd, {passive:true});

  /* 双击 / 双指轻点: 价格轴与时间轴一起复位 */
  /* [VZOOM-DBL] 双击语义升级: 自动视窗 <-> 聚焦K线 双向切换。
     理由: 自动定标会把上方 FVG/POC 压力区一起收进窗口(601212 因此 K 线只占 8%),
     用户抱怨「太小看着别扭」正是这个场景。双击一次直接按最近60根高低定窗, K 线铺满; 再双击回自动。 */
  /* 聚焦态标志进全局, 让 dblclick 与双指轻点共用同一个开关 */
  window.__vFocusOn = window.__vFocusOn || 0;
  box.addEventListener("dblclick", function(){
    try{ kz = 1; zApply(); vRedraw(); }catch(_e){}
    try{
      if(window.__vFocusOn){ window.__vFocusOn = 0; vReset(true); }
      else { if(window.__mapVfocus && window.__mapVfocus()){ window.__vFocusOn = 1; } }
    }catch(_eF){}
  });
  function vDbTap(e){
    if(!e.touches || e.touches.length !== 2) return;
    var now = Date.now();
    if(now - (window.__vDbT||0) < 320){ window.__vDbT = 0; try{ kz=1; zApply(); }catch(_e){} vReset(true); return; }
    window.__vDbT = now;
  }
  box.addEventListener("touchstart", vDbTap, {passive:true});

  window.__mapVZoom = function(v){
    var st = vwGet(); if(!st) return 0;
    if(typeof v === "number" && v > 0){ vSet(st.c, st.autoH / v); }
    return (st.autoH > 0) ? (st.autoH / st.h) : 1;
  };
  /* 一键聚焦 K 线: 只按最近 N 根收盘价定窗, 忽略上方压力区 */
  window.__mapVfocus = function(){
    var d = window.__LASTD;
    if(!d) return null;
    var v = vwGet(); if(!v) return null;
    var arr = [];
    /* 字段名以 renderMap 为准: d.kline, 每根 {o,c,h,l}; 老数据无 candles */
    var kk = (d.kline && d.kline.length) ? d.kline : ((d.candles && d.candles.length) ? d.candles : null);
    if(kk){
      var n0 = Math.max(0, kk.length - 60);
      for(var i2 = n0; i2 < kk.length; i2++){
        var cc = kk[i2];
        if(!cc) continue;
        var h2 = Number(cc.h), l2 = Number(cc.l), c2 = Number(cc.c);
        if(h2 > 0){ arr.push(h2); } else if(c2 > 0){ arr.push(c2); }
        if(l2 > 0){ arr.push(l2); } else if(c2 > 0){ arr.push(c2); }
      }
    }
    if(d.price > 0) arr.push(d.price);
    if(!arr.length) return null;
    var mn = arr[0], mx = arr[0];
    for(var j2 = 1; j2 < arr.length; j2++){ if(arr[j2] < mn) mn = arr[j2]; if(arr[j2] > mx) mx = arr[j2]; }
    var rg = mx - mn;
    if(!(rg > 0)) rg = (v.mid > 0 ? v.mid : mx) * 0.02;
    var pd = rg * 0.10;
    vSet((mn + mx) / 2, (rg / 2) + pd);
    return { lo: mn - pd, hi: mx + pd };
  };
  window.__mapVview = function(){
    var st = window.__VW || null;
    if(!st) return null;
    return { c:+st.c.toFixed(3), h:+st.h.toFixed(3), lo:+(st.c-st.h).toFixed(3), hi:+(st.c+st.h).toFixed(3),
             manual:!!st.manual, autoLo:+st.autoLo.toFixed(3), autoHi:+st.autoHi.toFixed(3),
             out:(st.out||[]).map(function(x){return +Number(x).toFixed(3);}) };
  };
  window.__mapVreset = function(){ vReset(false); return window.__mapVview(); };

  box.__swReady = 1;   /* 初始化全部完成才上锁: 半途失败不污染后续重试 */
}

/* Scriptable 通过 evaluateJavaScript 调这个 */
window.update = function(d){ applyData(d); };
/* 首屏兜底需要直接调: 必须挂到 window */
window.applyData = applyData;
/* [FIX-HBR-MOUNT] hsBootRender 原先只在块内可见, 从未挂到 window, 导致第二个脚本块
   (BOOT-FIX) 的 typeof window.hsBootRender === "function" 恒为 false, 首屏渲染被静默跳过。
   函数声明是提升的, 这里在块尾统一挂载, 保证 block2 能取到。 */
window.hsBootRender = hsBootRender;
/* 断线提示 */
/* 改C5: 常驻红条. lvl=1 时亮出重试按钮 */
window.__alertLvl = 0;
window.alertBar = function(txt, lvl){
  var bar = document.getElementById('alertBar');
  if(!bar) return;
  var t = document.getElementById('alertTxt');
  if(t) t.textContent = String(txt || '');
  window.__alertLvl = (lvl === 1) ? 1 : 0;
  var rb = bar.querySelector('.abb');
  if(rb) rb.style.display = window.__alertLvl ? 'block' : 'none';
  bar.style.display = 'block';
};
window.alertHide = function(){
  var bar = document.getElementById('alertBar');
  if(bar) bar.style.display = 'none';
};
/* 改C6: 立即重试 -> 置标记(前端自治后由页面内启动器处理) */
window.alertRetry = function(){
  window.__retry = 1;
  try{ localStorage.setItem('__retry','1'); }catch(e){}
  try{ window.parent.__retry = 1; }catch(e){}
  var t = document.getElementById('alertTxt');
  if(t) t.textContent = '已请求重试, 正在重新取数…';
  var bar = document.getElementById('alertBar');
  if(bar) bar.style.display = 'block';
};
window.offline = function(msg, streak){
  var ld=$('liveDot'), lt=$('liveTxt');
  if(ld) ld.className='live warn';
  if(lt) lt.textContent = '重试中';
  var n = (typeof streak==='number' && streak>0) ? (' x'+streak) : '';
  if($('foot')) $('foot').textContent = '取数失败'+n+': '+(msg||'')+' · 最后更新 '+(ST.lastOk||'--');
  // 改C6: 同步写常驻红条, 免滚动可见, 给「立即重试」
  var _at = '取数失败'+n+': '+(msg||'无原因')+' · 最后更新 '+(ST.lastOk||'--');
  if(window.alertBar) window.alertBar(_at, 1);
  /* [FIX-ACTFAIL] 首屏从未成功过时, 「加载中…」会永远不动, 用户看不出到底在等什么。
     这里把失败原因直接写到 actTxt, 让真机截图自带错误文本, 不用再靠猜。
     一旦有过成功渲染(ST.lastOk 非空), 就不要覆盖动作横幅。 */
  try{
    if(!ST.lastOk){
      var _tx = document.getElementById('actTxt');
      if(_tx) _tx.textContent = '取数失败: ' + String(msg||'无原因');
      var _ax = document.getElementById('act');
      if(_ax) _ax.className = 'hold alert';
    }
  }catch(_eAF){}
};
window.lastOk = function(){
  ST.lastOk = $('upTime')?$('upTime').textContent:'';
  // 改C6: 取数成功, 收红条
  if(window.alertHide) window.alertHide();
};
/* 前端独立走秒: 后端轮询卡住时也能看出数据新旧, 不靠 d.upTime */
setInterval(function(){
  var now = new Date();
  var hh = now.getHours(), mm = now.getMinutes(), ss = now.getSeconds();
  var pad = function(n){ return (n<10?'0':'')+n; };
  if($('upTime')) $('upTime').textContent = pad(hh)+':'+pad(mm)+':'+pad(ss);
  var lt = $('liveTxt'), ld = $('liveDot');
  var gap = ST.lastDataAt ? Math.floor((Date.now()-ST.lastDataAt)/1000) : -1;
  if(gap < 0){
    if(lt){ lt.textContent = '连接中'; }
    if(ld){ ld.className = 'live'; }
  } else if(gap <= 40){
    if(lt){ lt.textContent = '实时'; }
    if(ld){ ld.className = 'live ok'; }
  } else {
    if(lt){ lt.textContent = '数据未更新 '+gap+'s'; }
    if(ld){ ld.className = 'live bad'; }
  }
}, 1000);

/* [FIX-SCAN-BOOT] 首屏渲染入口: 必须先补扫描, 否则卡片永远停在「尚未扫描」
   原因: 宿主 buildHTML 注入的 __INIT__.scan 恒为 null (注入时 hsLoadScan 还没跑过),
   而首屏走的是 applyData(__INIT__) 这条旁路, 不经过 hsBoot, 因此从未触发 hsLoadScan。
   文字版走 hsBoot -> _applyA -> hsLoadScan, 所以那边正常, 网页版不行。 */
function hsBootRender(_d){
  var d = _d || window.__INIT__;
  if(!d) return;
  var hasScan = !!(d.scan && d.scan.rows && d.scan.rows.length);
  if(hasScan){ try{ applyData(d); }catch(e){} return; }
  /* 先画一次骨架, 保证价格/持仓/买卖点立即可见, 不等扫描 */
  try{ applyData(d); }catch(e){}
  /* 再异步补扫描; 成功则重画, 失败保持「尚未扫描」并留痕 */
  var sp = (typeof window.hsLoadScan === 'function') ? window.hsLoadScan() : null;
  if(sp && typeof sp.then === 'function'){
    sp.then(function(_sc){
      if(_sc && _sc.rows && _sc.rows.length){
        try{ d.scan = _sc; }catch(e){}
        try{ if(window.__INIT__) window.__INIT__.scan = _sc; }catch(e){}
        try{ if(window.__HSCFG) window.__HSCFG.scan = _sc; }catch(e){}
        try{ applyData(d); }catch(e){}
      }
    }, function(){});
  }
}

/* 页面就绪后如已有初始数据则渲染一次 */
document.addEventListener('DOMContentLoaded',function(){
  if(window.__INIT__){ hsBootRender(window.__INIT__); }
});
/* 若本脚本在 DOMContentLoaded 之后才执行(WebView 注入常见), 上一行永不触发 */
/* 这里立即补一次, 保证首屏有数据 */
(function(){
  try{ if(window.__INIT__ && document.readyState!=='loading'){ hsBootRender(window.__INIT__); } }catch(e){}
  /* [FIX-SCAN-9] 关键时序: hsLoadScan 定义在下一个 script 块(约 59191 处), 本块执行时它还不存在,
     所以上面 hsBootRender 里的 typeof window.hsLoadScan==='function' 恒为 false, 补扫描永远被跳过。
     这里改为轮询等待 hsLoadScan 就绪(最多约 6 秒)后再取扫描快照并重绘, 只补 scan, 不动其他块。 */
  try{
    var _t9 = 0;
    var _tick9 = function(){
      try{
        if(typeof window.hsLoadScan === 'function'){
          var _p9 = window.hsLoadScan();
          if(_p9 && typeof _p9.then === 'function'){
            _p9.then(function(_sc9){
              if(!_sc9 || !_sc9.rows || !_sc9.rows.length) return;
              try{ if(window.__INIT__) window.__INIT__.scan = _sc9; }catch(_e){}
              try{ if(window.__HSCFG) window.__HSCFG.scan = _sc9; }catch(_e){}
              try{ if(typeof window.hsBootRender === 'function'){ window.hsBootRender(window.__INIT__); } else if(typeof window.applyData === 'function'){ window.applyData(window.__INIT__); } }catch(_e){}
            }, function(){});
          }
          return;
        }
      }catch(_e9){}
      _t9 += 200;
      if(_t9 < 6000){ setTimeout(_tick9, 200); }
    };
    _tick9();
  }catch(_e9b){}
})();
</script>
<script>
/* ==== 计算层源码: 运行时由 buildHTML() 用 buildCalcSource() 结果替换 ==== */
/*__HSCALC_SRC__*/
/* ===== 9. 前端自治启动器(版A): fetch + 计算 + 渲染, 全程不依赖宿主注入 ===== */
/* 计算层与启动器同处一个 script 块: ES 函数声明只在本块内提升, 跨块不共享, 合并才能真正解析 */
window.__UA = 'Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15';
/* [PROBE] block2 活体检测: 不依赖任何函数, 直接改可见状态 */
try{
  window.__B2_ALIVE__ = 'YES';
  document.documentElement.setAttribute('data-b2', 'alive');
  var _pb = document.getElementById('actTxt');
  window.__B2_ACTTXT__ = _pb ? 'found' : 'null';
  if(_pb){ _pb.textContent = 'B2已执行'; }
}catch(_pE){ window.__B2_ERR__ = String(_pE && _pE.message || _pE); }
/* 宿主在 buildHTML 里先注入 window.__HSCFG_INIT(代码/资金/持仓快照), 这里接住。
   若宿主没注入(纯浏览器打开调试), 退回默认值。 */
window.__HSCFG = (function(){
  var d = window.__HSCFG_INIT || null;
  return {
    code:  (d && d.code)  || '',
    cash:  (d && typeof d.cash  === 'number' && d.cash >= 0) ? d.cash  : 0,   /* [FIX-P0-7] 去 30000 写死兜底 */
    total: (d && typeof d.total === 'number' && d.total > 0) ? d.total : 0,   /* [FIX-P0-7] 去 30000 写死兜底 */
    pos:   (d && d.pos && d.pos.shares > 0) ? d.pos : null,   /* [FIX-pos] 空壳(cost/shares为0)不算持仓, 否则会顶掉 cfg.pos */
    ledger: (d && d.ledger) || null,  /* 账本只读快照: {v,total,positions[]}, 由宿主导入 */
    posByCode: (d && d.posByCode) || {},   /* 全部持仓按代码分账快照: 换股时按目标码取持仓 */
    risk:  (d && typeof d.risk  === 'number' && d.risk > 0) ? d.risk : 0,   /* [FIX-P0-7] 去 500 写死兜底, 取不到就 0 */
    scan:  (d && d.scan) || null,   /* [SCAN] 选股扫描结果快照: {node,time,rows[]}, 由宿主注入; 取不到为 null */
    flow:  (d && d.flow) || null,   /* [PLAN-C] 宿主已 await 过的 L3 逐笔结果快照 {lvl,tag,detail,stats}; 仅匹配首屏新股, 换股走 hsFlowFor 补拉 */
  };
})();
/* [FIX-SCAN-8] 时序补丁: 上面第 2912/2917 行的 applyData(__INIT__) 在本行之前执行,
   那时 window.__HSCFG 尚未创建 -> renderScan 取不到 scan, 卡片停在「尚未扫描」。
   而 __HSCFG 建好后除 hsBoot 不会再有 applyData(__INIT__) 之外的补刷,
   且 hsBoot 的 payload 不含 scan, 会把卡片刷回空态。
   所以这里在 __HSCFG 就绪后立刻补一次扫描卡渲染, 只碰 scanBox, 不动其他块。 */
(function(){
  try{
    var _sc8 = window.__HSCFG && window.__HSCFG.scan;
    if(!_sc8 || !_sc8.rows || !_sc8.rows.length){
      var _i8 = window.__INIT__;
      if(_i8 && _i8.scan && _i8.scan.rows && _i8.scan.rows.length) _sc8 = _i8.scan;
    }
    if(!_sc8 || !_sc8.rows || !_sc8.rows.length) return;
    var _bx8 = document.getElementById("scanBox");
    if(!_bx8) return;
    /* 优先复用 renderScan 本体; 若它此刻还没定义(计算层在后面替换), 就等 DOM 就绪再补 */
    var _draw = function(){
      try{
        if(typeof renderScan === "function"){ renderScan({ scan: _sc8 }); }
      }catch(_e8a){
        try{ window.__DIAG && window.__DIAG.push && 0; }catch(_e8b){}
      }
    };
    if(typeof renderScan === "function"){ _draw(); }
    else if(document.readyState === "loading"){ document.addEventListener("DOMContentLoaded", _draw); }
    else { setTimeout(_draw, 0); }
  }catch(_e8){ }
})();
window.__DIAG = window.__DIAG || [];
function hsDiag(msg){ try{ window.__DIAG = window.__DIAG || []; window.__DIAG.push(String(msg)); if(window.__DIAG.length > 60) window.__DIAG.shift(); }catch(e){} }

function hsFetchJSON(url, ms){
  var limit = ms || 9000;
  /* [FIX-RETRY] 单次 fetch + 超时中止。失败返回 null 不抛，供上层重试。 */
  function _once(){
    var ctl = (typeof AbortController === 'function') ? new AbortController() : null;
    var tid = null, tmo = Promise.resolve(null);
    if(ctl){ tmo = new Promise(function(res){ tid = setTimeout(function(){ try{ ctl.abort(); }catch(e){} res(null); }, limit); }); }
    var p = fetch(url, ctl ? { signal: ctl.signal, cache:'no-store' } : { cache:'no-store' })
      .then(function(r){ if(!r.ok) throw new Error('HTTP '+r.status); return r.text(); })
      .then(function(t){ return JSON.parse(t); })
      .catch(function(e){ return null; });
    var out = ctl ? Promise.race([p, tmo]) : p;
    return out.then(function(v){ if(tid) clearTimeout(tid); return v; });
  }
  /* [FIX-RETRY] 一次退避重试(400ms)。腾讯在凌晨/整点常瞬时 5xx 或空体，
     原来一次失败即放弃，导致 KDJ 列表整片「判失败」。重试只多 1 次请求，不放大压力。 */
  return _once().then(function(v){
    if(v) return v;
    return new Promise(function(res){ setTimeout(res, 400); }).then(function(){ return _once(); });
  });
}
/* [SINA-FULL] hsFetchText: 取纯文本(新浪逐笔返回 GBK 页面片段, 不是 JSON)
   与 hsFetchJSON 同一套超时/中止机制, 只是不做 JSON.parse。
   注意: 新浪逐笔里只有数字与 UP/DOWN/EQUAL, 不含中文, 直接按 UTF-8 解也不乱码。 */
function hsFetchText(url, ms){
  var limit = ms || 8000;
  var ctl = (typeof AbortController === 'function') ? new AbortController() : null;
  var tid = null, tmo = Promise.resolve(null);
  if(ctl){ tmo = new Promise(function(res){ tid = setTimeout(function(){ try{ ctl.abort(); }catch(e){} res(null); }, limit); }); }
  var p = fetch(url, ctl ? { signal: ctl.signal, cache:'no-store' } : { cache:'no-store' })
    .then(function(r){ if(!r.ok) throw new Error('HTTP '+r.status); return r.text(); })
    .catch(function(e){ return null; });
  var out = ctl ? Promise.race([p, tmo]) : p;
  return out.then(function(v){ if(tid) clearTimeout(tid); return v; });
}
/* [FIX-SCAN-B1] 扫描快照页面自取。
   背景: 宿主侧 _scanOnce 的三级降级(ctx.scan / jloadScan / loadScan)在本机全灭——
   ctx.scan 从未被赋值, jloadScan 需要 java.io, loadScan 需要 FileManager, 而 WebView 宿主里两者都不存在。
   扫描数据实际由 qy_run_scan.js 以 Node 原生 fs 写出, 与宿主不在同一运行时, 宿主永远读不到。
   本函数让页面自己 fetch 这份 JSON(页面 fetch 通道已由 hsLoadDay 拉腾讯K线实证可用)。
   取数地址按候选顺序尝试, 第一个成功的记住, 后续不再试错; 成功结果缓存在内存, 避免每轮刷新重复拉取。
   归一化: qiyun_scan.json 的 boards 是对象(键 0..4), 而 renderScan 第 2516 行按数组用 sc.boards.length,
   故此处统一转成数组(按 p20 降序), 否则 5 个板块永远不显示。 */
var _HS_SCAN_CACHE = null;      /* 成功后的内存缓存 */
var _HS_SCAN_URLBEST = null;    /* 已验证可用的地址 */
var _HS_SCAN_URLS = [
  'http://127.0.0.1:18080/qiyun_scan.json',
  'http://localhost:18080/qiyun_scan.json',
  'https://raw.githubusercontent.com/qiyun-scan/data/main/qiyun_scan.json'
];
function hsNormScan(raw){
  if(!raw || !raw.rows || !raw.rows.length) return null;
  /* [FIX-TRADEDATE] 原对象未带 tradeDate, 致使状态条只能靠 time 前10位兑底。
     扫描器已写出 tradeDate, 这里透传, 缺失时由 updated 兑底。 */
  var o = { node: raw.node || '', time: raw.time || '',
            tradeDate: raw.tradeDate || String(raw.updated || '').slice(0,10) || '',
            rows: raw.rows, boards: [] };
  var bd = raw.boards;
  if(bd){
    if(Object.prototype.toString.call(bd) === '[object Array]'){
      o.boards = bd;
    } else {
      /* 对象 -> 数组 */
      for(var k in bd){ if(Object.prototype.hasOwnProperty.call(bd,k)) o.boards.push(bd[k]); }
    }
  }
  /* 按 20 日涨幅降序, 与扫描时的排序口径一致 */
  try{ o.boards.sort(function(a,b){ return (Number(b&&b.p20)||0) - (Number(a&&a.p20)||0); }); }catch(_e){ }
  /* [SCAN-FIELDMAP] 扫描器(qiyun_scan.js)用缩写字段 c/s/n/p/p1/amt/mc/hs/klLast/b,
     而 renderScan 用的是 code/name/price/chg/amount/bars 等长名。两套契约必须在这里对齐,
     否则卡片会显示一排 undefined。只补缺: 长名已存在(旧格式/兜底 URL)时不覆盖。 */
  function _fill(dst, k, v){ if(dst[k] === undefined || dst[k] === null || dst[k] === '') dst[k] = v; }
  try{
    for(var _ri = 0; _ri < o.rows.length; _ri++){
      var _r = o.rows[_ri];
      if(!_r) continue;
      _fill(_r, 'code',   _r.c);
      _fill(_r, 'name',   _r.n);
      _fill(_r, 'price',  _r.p);
      _fill(_r, 'chg',    _r.p1);
      _fill(_r, 'amount', _r.amt);
      _fill(_r, 'mcap',   _r.mc);
      _fill(_r, 'turn',   _r.hs);
      _fill(_r, 'bars',   _r.klLast);
      _fill(_r, 'board',  _r.b);
    }
  }catch(_eRm){ }
  try{
    for(var _bi = 0; _bi < o.boards.length; _bi++){
      var _b = o.boards[_bi];
      if(!_b) continue;
      _fill(_b, 'name',  _b.n);
      _fill(_b, 'count', _b.cnt);
    }
  }catch(_eBm){ }
  return o;
}

/* ===== [AUTO-SCAN] 页面自扫描: iPhone 端自己取数, 不依赖任何外部设备 =====
   背景: 过去快照靠安卓侧 qy_run_scan.js 生成, iPhone 只能被动读, 永远不会自刷新。
   本模块让 WebView 用自己的 fetch 通道(已验证可拉腾讯K线)完成全流程:
     1) 新浪行情表拉全市场名单+现价/涨跌/成交额/市值/换手 (GBK)
     2) 腾讯 K 线批量补 p5/p20/lo20/hi60 (并发 8, 带超时)
     3) 按 st 字段聚合板块, 输出与 qiyun_scan.json 同构的快照
   触发策略: 打开即判鲜, 不新鲜就自动扫; 也支持手动强制刷新。
   降级: 任何一步失败都退回内联快照, 绝不让页面白屏。 */
window.__SCAN_AUTO = window.__SCAN_AUTO || { done:false, busy:false, err:'', ts:0 };

/*  freshness: 快照是否够新(当天 + 30 分钟内) */
window.hsScanFresh = function(sc){
  try{
    if(!sc || !sc.rows || !sc.rows.length) return false;
    var n = new Date();
    var p2 = function(x){ return (x<10?'0':'')+x; };
    var today = n.getFullYear()+'-'+p2(n.getMonth()+1)+'-'+p2(n.getDate());
    var td = String(sc.tradeDate||'').slice(0,10) || String(sc.time||'').replace('T',' ').slice(0,10);
    if(td !== today) return false;
    var t = Date.parse(String(sc.time||'').replace('T',' ').replace(/-/g,'/'));
    if(!isFinite(t)) return true;            /* 无时间戳: 当天就算新 */
    return (Date.now() - t) < 30*60*1000;    /* 30 分钟内 */
  }catch(e){ return false; }
};

/* GBK 解码: 新浪行情表是 GBK, fetch 默认按 UTF-8 解会乱码 */
function hsFetchGBK(url, ms){
  return fetch(url, { cache:'no-store' }).then(function(r){
    if(!r.ok) throw new Error('HTTP '+r.status);
    return r.arrayBuffer();
  }).then(function(buf){
    try{ return new TextDecoder('gbk').decode(buf); }
    catch(e){ try{ return new TextDecoder('gb18030').decode(buf); }catch(e2){ return new TextDecoder('utf-8').decode(buf); } }
  });
}

/* 简易并发池 */
function hsPool(items, limit, fn){
  return new Promise(function(resolve){
    var i = 0, out = new Array(items.length), done = 0, n = items.length;
    if(!n) return resolve(out);
    var launch = function(){
      if(i >= n) return;
      var k = i++;
      Promise.resolve(fn(items[k], k)).then(function(v){ out[k]=v; }, function(){ out[k]=null; })
        .then(function(){ done++; if(done>=n) resolve(out); else launch(); });
    };
    for(var j=0;j<Math.min(limit,n);j++) launch();
  });
}

/* [BOARD-EM] 东财板块行情: 一次性拉全 496 个板块, 返回与 boards 同构的数组。
   字段含义已用板块日K反向验证: f3=当日涨幅 f109=5日涨幅 f110=20日涨幅 f104/f105=涨跌家数。
   截断到前 40 个(按当日涨幅降序), 供「热门板块」展示; 失败返回空数组, 绝不抛错影响扫描主流程。 */
function hsFetchBoardsEM(){
  var URL = "http://push2.eastmoney.com/api/qt/clist/get?pn=1&pz=100&po=1&np=1&fltt=2&invt=2"
          + "&fid=f3&fs=m:90+t:2"
          + "&fields=f2,f3,f12,f14,f104,f105,f109,f110,f128,f140";
  return new Promise(function(resolve){
    var done = false;
    var fin = function(v){ if(done) return; done = true; resolve(v || []); };
    var tm = setTimeout(function(){ fin([]); }, 9000);
    try{
      fetch(URL, { headers: { "Referer": "http://quote.eastmoney.com/" } })
        .then(function(r){ return r.text(); })
        .then(function(t){
          clearTimeout(tm);
          var j = null;
          try{ j = JSON.parse(t); }catch(_e1){ fin([]); return; }
          var arr = (j && j.data && j.data.diff) || [];
          if(!arr.length){ fin([]); return; }
          var out = [];
          for(var i=0;i<arr.length && out.length<40;i++){
            var a = arr[i] || {};
            var nm = String(a.f14 || "");
            if(!nm) continue;
            var up = Number(a.f104) || 0, dn = Number(a.f105) || 0;
            out.push({
              n: nm, name: nm,
              cnt: up + dn,
              p5:  (a.f109===undefined||a.f109===null||a.f109==="-") ? null : Number(a.f109),
              p20: (a.f110===undefined||a.f110===null||a.f110==="-") ? null : Number(a.f110),
              chg: (a.f3===undefined||a.f3===null||a.f3==="-") ? null : Number(a.f3),
              up: up, dn: dn,
              lead: String(a.f128 || ""), leadc: String(a.f140 || ""),
              code: String(a.f12 || ""),
              src: "em"
            });
          }
          fin(out);
        })
        .catch(function(){ clearTimeout(tm); fin([]); });
    }catch(_e2){ clearTimeout(tm); fin([]); }
  });
}
/* [KDJ-SEL] KDJ 计算与金叉筛选。
   参数与交易软件一致: N=9, M1=3, M2=3, K/D 初值 50。
   算法(与通达信/东财一致):
     RSV = (C - LLV(L,9)) / (HHV(H,9) - LLV(L,9)) * 100
     K   = (2/3) * K_prev + (1/3) * RSV
     D   = (2/3) * D_prev + (1/3) * K
     J   = 3K - 2D
   金叉判定: K_prev <= D_prev && K > D 且 K >= 20。
   bars: [{o,h,l,c,...}] 为前复权日K, 按时间升序。 */
function qyKDJ(bars, n, m1, m2){
  n  = n  || 9;
  m1 = m1 || 3;
  m2 = m2 || 3;
  if(!bars || bars.length < n) return null;
  var K = 50, D = 50;
  var Kp = null, Dp = null, K0 = null, D0 = null, J = null, rsv = null;
  for(var i=0;i<bars.length;i++){
    var lo = 1e18, hi = -1e18;
    var st = i - n + 1; if(st < 0) st = 0;
    for(var j=st;j<=i;j++){
      var l = Number(bars[j].l), h = Number(bars[j].h);
      if(isFinite(l) && l < lo) lo = l;
      if(isFinite(h) && h > hi) hi = h;
    }
    var c = Number(bars[i].c);
    rsv = (hi > lo) ? ((c - lo) / (hi - lo) * 100) : 50;
    Kp = K; Dp = D;
    K = (m1 - 1) / m1 * K + 1 / m1 * rsv;
    D = (m2 - 1) / m2 * D + 1 / m2 * K;
    K0 = K; D0 = D; J = 3 * K - 2 * D;
  }
  return { k:K0, d:D0, j:J, kp:Kp, dp:Dp, rsv:rsv };
}
/* 金叉且 K>=20 */
function qyKDJCross(bars){
  var r = qyKDJ(bars, 9, 3, 3);
  if(!r) return null;
  var cross = (r.kp !== null && r.dp !== null && r.kp <= r.dp && r.k > r.d && r.k >= 20);
  /* [KDJ-VOL] 成交量大于昨天(放量), 平量与缩量都不算 */
  var volOk = false, vr = 0;
  try{
    var _bn = bars.length;
    if(_bn >= 2){
      var _v1 = Number(bars[_bn-1].v), _v0 = Number(bars[_bn-2].v);
      if(isFinite(_v1) && isFinite(_v0) && _v0 > 0){
        volOk = (_v1 > _v0);
        vr = Math.round(_v1 / _v0 * 100) / 100;
      }
    }
  }catch(_eV){ volOk = false; }
  return { k:r.k, d:r.d, cross:cross, volOk:volOk, vr:vr };
}
/* [KDJ-JUDGE] 阶段二: 对金叉列表逐只跑完整交易系统判定, 回填 rank 结论。
   背景: 用户拍板两阶段 —— 阶段一只扫全池挑出 KDJ 金叉(约30只);
        阶段二对这几十只逐个跑 hsCompute(完整判定: zs/L1/L2/L3/scan_buys/账户闸门)。
   不判断全池 1100 只。
   判定口径与用户点开某只股票看到的完全一致, 因为直接复用 hsCompute, 不重写任何规则。
   输出回填到 rows[i].jd: { state:'可做'|'观察区'|'不可做'|'无触发价', shares, trig, stop,
                          dist, rr, name, txt }  dist 为止损距离百分比。
   用法: qyKDJudgeAll(rows, {limit:40, onOne:fn}).then(...)
   并发 2, 每只内部 hsLoadDay(320)+L3; 单只失败不阻断, 标 jd.err。 */
window.qyKDJudgeOne = function(row, cash, total, posRaw){
  var code = String(row && row.c ? row.c : (row && row.code) || '').replace(/^(sh|sz)/i,'');
  if(!code) return Promise.resolve(null);
  if(typeof window.hsCompute !== 'function') return Promise.resolve(null);
  return Promise.resolve().then(function(){
    return window.hsCompute(code, cash, total, posRaw);
  }).then(function(payload){
     /* [KDJ-L2-SAME@7099] 股票级 L2 判据: 与换股页 packWeb 同源(payload.L2.grade)。 */
     var _L2G = (payload && payload.L2 && payload.L2.grade) ? String(payload.L2.grade) : "";
     var _L2NO = (_L2G === "回避" || _L2G === "不做");
    var rank = (payload && payload.rank) ? payload.rank : [];
    var best = null;
    var _l2BlockedAny = false;
    for(var i=0;i<rank.length;i++){
      var b = rank[i];
      if(!b) continue;
      /* [KDJ-L2-FIX] L2 判回避/不做 的档不得进「可做」, 与 qyDecide 门层否决同口径 */
      if(b.l2Blocked){ _l2BlockedAny = true; continue; }
      if(!best) { best = b; continue; }
      var bOk = (b.shares > 0 && b.enabled !== false && b.trig > 0);
      var aOk = (best.shares > 0 && best.enabled !== false && best.trig > 0);
      if(bOk && !aOk) { best = b; continue; }
      if(bOk === aOk) { if((Number(b.rr)||0) > (Number(best.rr)||0)) best = b; }
    }
    var price = (payload && payload.info && payload.info.price) ? payload.info.price : (row.p || 0);
    var out = { state:'无触发价', shares:0, trig:0, stop:0, dist:null, rr:0, name:'', txt:'', err:'' };
    if(!rank.length){ out.state='不可做'; out.txt='无买点'; return out; }
     /* [KDJ-L2-SAME@7106] 股票级否决前置: 换股页显示「回避/不做」时, 列表必须同判, 不得因有 best 而显示可做。 */
     if(_L2NO){ out.state='不可做'; out.shares=0; out.txt=('L2'+_L2G); return out; }
     if(!best){ out.state='不可做'; out.txt=(_l2BlockedAny?'L2回避':'无买点'); return out; }
    out.trig  = Number(best.trig) || 0;
    out.stop  = Number(best.stop) || 0;
    out.shares= Number(best.shares) || 0;
    out.rr    = Number(best.rr) || 0;
    out.name  = String(best.name || '');
    out.state = String(best.state || '观察区');
    if(price > 0 && out.trig > 0) out.dist = Math.round((price - out.trig) / price * 10000) / 100;
    /* 汇总一句人话 */
    if(out.state === '可做' && out.shares > 0){
      out.txt = '可做 ' + out.shares + '股';
    } else if(out.state === '观察区'){
      out.txt = '观察' + (out.dist !== null ? '(' + (out.dist >= 0 ? '+' : '') + out.dist + '%)' : '');
    } else if(out.state === '不可做'){
      out.txt = '不可做' + (best.acct_reason ? ':' + String(best.acct_reason).slice(0,10) : '');
    } else {
      out.txt = '无触发价';
    }
    return out;
  }).catch(function(e){
    return { state:'不可做', shares:0, trig:0, stop:0, dist:null, rr:0, name:'', txt:'', err:String((e && e.message) || e).slice(0,60) };
  });
};

/* 批量判定: 并发 2, 逐只回填 row.jd, 每完成一只回调 onOne(idx,row,done,total) */
window.qyKDJudgeAll = function(rows, opt){
  opt = opt || {};
  var limit = (opt.limit != null) ? opt.limit : 40;
  var conc  = opt.conc || 2;
  var onOne = opt.onOne || null;
  var cash = 0, total = 0;
  try { cash = (window.__HSCFG && typeof window.__HSCFG.cash === 'number') ? window.__HSCFG.cash : 0; } catch(_e1){ cash = 0; }
  try { total = (window.__HSCFG && typeof window.__HSCFG.total === 'number') ? window.__HSCFG.total : 0; } catch(_e2){ total = 0; }
  if(!(total > 0) && typeof _TOTAL === 'number') total = _TOTAL;
  if(!(cash > 0) && typeof _CASH === 'number') cash = _CASH;
  var list = [];
  for(var i=0;i<rows.length && list.length<limit;i++){ if(rows[i]) list.push(i); }
  var pos = 0, done = 0;
  function next(){
    if(pos >= list.length) return Promise.resolve(done);
    var idx = list[pos++];
    var row = rows[idx];
    return window.qyKDJudgeOne(row, cash, total, null).then(function(jd){
      try { row.jd = jd; } catch(_e3){}
       try { var _jdc = String((row && (row.code||row.c))||''); if(_jdc){ window.__KDJ_JD_MAP = window.__KDJ_JD_MAP || {}; window.__KDJ_JD_MAP[_jdc] = jd; } } catch(_e5){}
      done++;
      if(onOne){ try { onOne(idx, row, done, list.length); } catch(_e4){} }
      return next();
    });
  }
  var jobs = [];
  for(var c=0;c<conc;c++) jobs.push(next());
  return Promise.all(jobs).then(function(){ return done; });
};

/* [KDJ-JUDGE-UI] 阶段二结论标签渲染。row.jd 由 qyKDJudgeOne 回填。
   颜色口径: 可做=绿(唯一真的能下手) / 观察=橙(到位但不够, 有距离) / 不可做=灰红(结构或账户否决) / 无触发价=灰。 */
window.qyKDJudgeTag = function(row){
  var jd = row && row.jd;
  if(!jd){
    return '<span class="kdTag kdWait">待判</span>';
  }
  if(jd.err){
    return '<span class="kdTag kdNo" title="'+esc(jd.err)+'">判失败</span>';
  }
  var st = String(jd.state||'');
  var cls = 'kdNo', txt = jd.txt || st;
  if(st === '可做'){ cls = 'kdYes'; txt = '可做 '+jd.shares+'股'; }
  else if(st === '观察区'){ cls = 'kdWait2'; txt = jd.txt || '观察'; }
  else if(st === '无触发价'){ cls = 'kdNone'; txt = '无触发价'; }
else if(jd.txt === 'L2回避'){ cls = 'kdL2'; txt = 'L2回避'; }
  else { cls = 'kdNo'; txt = jd.txt || '不可做'; }
  var tip = '';
  if(jd.trig > 0) tip += '买点' + jd.trig + ' ';
  if(jd.stop > 0) tip += '止损' + jd.stop + ' ';
  if(jd.rr)       tip += '盈亏比' + jd.rr + ' ';
  if(jd.name)     tip += jd.name;
  return '<span class="kdTag '+cls+'" title="'+esc(tip)+'">'+esc(txt)+'</span>';
};

/* [KDJ-JUDGE-START] 启动阶段二: 对当前金叉列表逐只判。
   幂等: 正在跑时再点不会重入; 判完自动重渲染列表。
   进度写在 window.__KDJ_JD 里, 供表头显示「判定 12/30」。 */
window.qyKDJudgeStart = function(){
  if(window.__KDJ_JD_RUN) return false;
  var sc = null;
  try{ sc = window.__SCAN_LAST || (window.__HSCFG && window.__HSCFG.scan) || null; }catch(_e){ sc = null; }
  var rows = (sc && sc.rows) ? sc.rows : [];
  var list = [];
  for(var i=0;i<rows.length;i++){
    var r = rows[i];
    if(!r) continue;
    if(r.xg !== 1) continue;
    var kv = Number(r.kJ);
    if(!isFinite(kv) || kv < 20) continue;
    list.push(r);
  }
  if(!list.length) return false;
  window.__KDJ_JD_RUN = true;
  window.__KDJ_JD = { done:0, total:list.length };
  var rerender = function(){
    try{
      var keep = (window.__SCAN_LAST || ((window.__HSCFG && window.__HSCFG.scan) ? window.__HSCFG.scan : null))
        ? { scan:(window.__SCAN_LAST || window.__HSCFG.scan) } : null;
      renderScan(keep);
    }catch(_er){}
  };
  var _tick = 0;
  window.qyKDJudgeAll(list, {
    limit: 60,
    conc: 2,
    onOne: function(idx, row, done, total){
      window.__KDJ_JD.done = done;
      /* 每 3 只刷一次界面, 避免重绘打满 */
      _tick++;
      if(_tick % 3 === 0 || done === total) rerender();
    }
  }).then(function(done){
    window.__KDJ_JD_RUN = false;
    window.__KDJ_JD.done = done;
    rerender();
  }).catch(function(e){
    window.__KDJ_JD_RUN = false;
    window.__KDJ_JD.err = String((e && e.message) || e).slice(0,60);
    rerender();
  });
  return true;
};

/* 把 __KDJ_JD 状态拼成一小段文字, 供表头显示 */
window.qyKDJudgeStat = function(){
  var j = window.__KDJ_JD;
  if(!j) return '';
  if(window.__KDJ_JD_RUN) return '判定 ' + (j.done||0) + '/' + (j.total||0);
  if(j.err) return '判定失败';
  if(j.total) return '已判 ' + j.done + ' 只';
  return '';
};

/* 核心: 扫一次全市场, 返回与 qiyun_scan.json 同构对象 */
window.hsScanOnline = function(opt){
  opt = opt || {};
  var pages = opt.pages || 60;          /* 60 页 x 100 = 6000 条, 覆盖全 A */
  var klineLimit = (opt.klineLimit!=null) ? opt.klineLimit : 1100;   /* [QY-KLIM] 补 K 线上限提到 1600: 600 只能覆盖成交额前 600, 剩下的全落『待核』。1600 只 + conc8 实测 ~60s, 换来首屏及翻页都有可判定的结论。传 0 可关掉补 K 线快速取行情。 */
  var conc = opt.conc || 8;
  var t0 = Date.now();
  var SINA = 'https://vip.stock.finance.sina.com.cn/quotes_service/api/json_v2.php/Market_Center.getHQNodeData';

  /* ---- 1) 拉全市场行情表 ---- */
  var urls = [];
  for(var pg=1; pg<=pages; pg++){
    urls.push(SINA + '?page='+pg+'&num=100&sort=symbol&asc=1&node=hs_a&_s_r_a=page');
  }
  return hsPool(urls, 4, function(u){
    return hsFetchGBK(u, 12000).then(function(txt){
      if(!txt || txt.charAt(0) === '<') return null;
      try{ return JSON.parse(txt); }catch(e){ return null; }
    });
  }).then(function(parts){
    var list = [];
    for(var i=0;i<parts.length;i++){
      var arr = parts[i];
      if(!arr || !arr.length) continue;
      for(var j=0;j<arr.length;j++) list.push(arr[j]);
    }
    if(!list.length) throw new Error('行情表全部为空');

    /* ---- 2) 过滤: ST/退市/北交所/8-4-9 开头/无价 ---- */
    var kept = [];
    for(var k=0;k<list.length;k++){
      var q = list[k];
      if(!q || !q.symbol || !q.code) continue;
      var nm = String(q.name||'');
      if(/ST|退/.test(nm)) continue;
      if(/^bj/i.test(q.symbol)) continue;
      if(/^(8|4|9)/.test(String(q.code))) continue;
      var px = parseFloat(q.trade);
      if(!(px > 0)) continue;
      kept.push(q);
    }

    /* ---- 3) 组装基础行 ---- */
    var rows = [], needK = [];
    for(var m=0;m<kept.length;m++){
      var q2 = kept[m];
      var amtWan = (parseFloat(q2.amount)||0) / 10000;      /* 元 -> 万元 */
      rows.push({
        c: String(q2.code), s: String(q2.symbol), n: String(q2.name),
        p: parseFloat(q2.trade)||0, p1: parseFloat(q2.changepercent)||0,
        amt: Math.round(amtWan), mc: Math.round((parseFloat(q2.mktcap)||0)/10000*100)/100,
        hs: parseFloat(q2.turnoverratio)||0,
        p5: 0, p20: 0, klLast: '', b: String(q2.industry||q2.board||''),
        lo20: 0, hi60: 0
      });
      if(amtWan >= 5000) needK.push(rows.length-1);         /* [QY-AMT] 成交额门槛 5000 万元 — 用户拍板口径, 不得擅自调整 */
    }

    /* ---- 4) 按成交额降序, 有上限地补 K 线 ---- */
    needK.sort(function(a,b){ return rows[b].amt - rows[a].amt; });
    var pick = needK.slice(0, klineLimit);
    var TX = 'https://proxy.finance.qq.com/ifzqgtimg/appstock/app/newfqkline/get?param=';
    return hsPool(pick, conc, function(idx){
      var sym = rows[idx].s;
      return fetch(TX + sym + ',day,,,60,qfq', { cache:'no-store' })
        .then(function(r){ return r.ok ? r.text() : null; })
        .then(function(txt){
          if(!txt || txt.charAt(0) === '<') return null;
          var j = JSON.parse(txt);
          var d = j.data && j.data[sym];
          var bars = d && (d.qfqday || d.day);
          if(!bars || bars.length < 6) return null;
          var n2 = bars.length, cur = parseFloat(bars[n2-1][2]);
          var p5  = n2-6>=0  ? (cur-parseFloat(bars[n2-6][2]))/parseFloat(bars[n2-6][2])*100 : 0;
          var p20 = n2-21>=0 ? (cur-parseFloat(bars[n2-21][2]))/parseFloat(bars[n2-21][2])*100 : 0;
          var lo = 1e9, hi = -1e9;
          /* [FIX-W60] 原先 t 从 0 遍历全部 bars 求极值, 请求 25 根时 hi60 实为 hi25。
             现在请求 60 根, 且显式只扫最后 60 根, 使 lo20/hi60 名实相符。 */
          var _t0 = (n2 > 60) ? (n2 - 60) : 0;
          for(var t=_t0;t<n2;t++){
            var l1 = parseFloat(bars[t][4]), h1 = parseFloat(bars[t][3]);
            if(l1 < lo) lo = l1;
            if(h1 > hi) hi = h1;
          }
          rows[idx].p5 = Math.round(p5*100)/100;
          rows[idx].p20 = Math.round(p20*100)/100;
          rows[idx].klLast = bars[n2-1][0];
          rows[idx].lo20 = Math.round(lo*1000)/1000;
          rows[idx].hi60 = Math.round(hi*1000)/1000;
          /* [KDJ-SEL] 顺手算 KDJ: K线数据本就在手上, 零额外请求。
             只存 K/D/金叉标记三个数, 不保留整条 bars。
             [KDJ-LIVE] 腾讯日K 盘中会自带一根未收盘的当日K(含真 O/H/L/C),
             所以盘中跑本来就是含今日临时K的口径, 不用额外拼。
             这里只做一件事: 比对末根K日期是不是今天, 写 isLive 标记:
               isLive=1 -> 含未收盘今日K, 数值随价格跳动, 仅供参考
               isLive=0 -> 末根是昨日收盘, 数值静止但滞后一天。 */
          try{
            var _bs = [];
            for(var _bi=0;_bi<n2;_bi++){
              var _br = bars[_bi];
              _bs.push({ o:parseFloat(_br[1]), c:parseFloat(_br[2]), h:parseFloat(_br[3]), l:parseFloat(_br[4]), v:parseFloat(_br[5]) }); /* [KDJ-VOL] 第6列=成交量 */
            }
            var _kd = qyKDJCross(_bs);
            if(_kd){
              rows[idx].kJ = Math.round(_kd.k*10)/10;
              rows[idx].dJ = Math.round(_kd.d*10)/10;
              rows[idx].xg = (_kd.cross && _kd.volOk) ? 1 : 0;   /* [KDJ-VOL] 金叉且放量才入选 */
              rows[idx].vr = _kd.vr;
              /* 末根K日期是否为今天(本地日期, 与接口同用 YYYY-MM-DD) */
              var _dLast = String(bars[n2-1][0]||'');
              var _dt = new Date();
              var _today = _dt.getFullYear()+'-'
                + ((_dt.getMonth()+1)<10?'0':'')+(_dt.getMonth()+1)+'-'
                + (_dt.getDate()<10?'0':'')+_dt.getDate();
              rows[idx].isLive = (_dLast === _today) ? 1 : 0;
            }
          }catch(_eK){}
          return 1;
        });
    }).then(function(){
      /* ---- 5) 板块聚合(按 b 字段) ---- */
      var agg = {};
      for(var i2=0;i2<rows.length;i2++){
        var bb = rows[i2].b; if(!bb) continue;
        if(!agg[bb]) agg[bb] = { n:bb, cnt:0, s5:0, s20:0, has:0 };
        agg[bb].cnt++;
        if(rows[i2].klLast){ agg[bb].s5 += rows[i2].p5; agg[bb].s20 += rows[i2].p20; agg[bb].has++; }
      }
      var boards = [];
      for(var bk in agg){
        var a = agg[bk];
        if(a.cnt < 5 || !a.has) continue;
        boards.push({ n:a.n, cnt:a.cnt,
          p5: Math.round(a.s5/a.has*100)/100,
          p20: Math.round(a.s20/a.has*100)/100 });
      }
      boards.sort(function(x,y){ return y.p20 - x.p20; });
      /* [BOARD-SRC] 板块数据来源 (2026-11-02 实测确认, 字段含义已用板块日K反向验证):
         新浪 Market_Center.getHQNodeData 返回体不含 industry/board, 按 b 聚合恒为空 -> 板块行消失。
         改为直接拉东财板块行情 push2.eastmoney.com/api/qt/clist/get?fs=m:90+t:2
         字段: f14=板块名 f3=当日涨幅% f109=5日涨幅% f110=20日涨幅% f104=涨家数 f105=跌家数 f128=领涨股 f140=领涨股代码
         验证: 视频媒体 f109=10.76 / f110=42.64, 与该板块日K实算完全一致。
         输出结构与既有 boards 一致 {n,cnt,p5,p20}, 另加 chg/up/dn/lead/leadc 供热门板块展示。
         失败不影响主流程: 拿不到就保持空数组, UI 仍走「板块暂无」分支。 */
      var _bdPromise = Promise.resolve(boards);
      if(!boards.length){
        _bdPromise = hsFetchBoardsEM().then(function(list){ return (list&&list.length)?list:boards; },
                                                    function(){ return boards; });
      }

      /* ---- 5.5) [FUNDFLOW] 主力净流入二次确认 (只对已金叉+放量的候选行) ---- */
      /* KDJ 金叉与放量判定仍在 7378 行原样不变; 此处仅做一次复核:
         数据源(双源): ①主 = 东财批量 push2 ulist.np 的 f62(主力净额, 一次请求取全部)
                       ②备 = 新浪 MoneyFlow.ssi_ssfx_flzjtj 的 netamount(逐只)
         [FIX-NET] 旧版把新浪 r0+r1 当净额是错的: r0/r1 是超大单/大单的【成交额】,
                   恒为大正数, 判定形同虚设。新浪真正的净额字段是 netamount。
         拿不到数据的股票 fundOk 记为 -1 但保留原金叉(不误杀),
         便于区分「确实没钱」与「没拿到数据」。严格 >0 才算净流入。 */
      var _ffPromise = (function(){
        var _cand = [];
        for(var _fi=0;_fi<rows.length;_fi++){ if(rows[_fi] && rows[_fi].xg===1) _cand.push(_fi); }
        if(!_cand.length) return Promise.resolve();
        var _preOf = function(code){
          var c = String(code||'');
          if(c.length!==6) return null;
          var h = c.charAt(0);
          if(h==='6' || h==='9') return 'sh'+c;
          if(h==='0' || h==='2' || h==='3') return 'sz'+c;
          return null;
        };
        /* 东财 secid: 1=沪市, 0=深市。京市(4/8 开头)东财不支持, 交给新浪备源。 */
        var _secOf = function(code){
          var c = String(code||'');
          if(c.length!==6) return null;
          var h = c.charAt(0);
          if(h==='6' || h==='9') return '1.'+c;
          if(h==='0' || h==='2' || h==='3') return '0.'+c;
          return null;
        };
        var _hit = function(ix, v, src){
          var rw = rows[ix]; if(!rw) return;
          rw.fNet = v; rw.fundOk = 1; rw.fSrc = src;
        };
        var _miss = function(ix){
          var rw = rows[ix]; if(!rw) return;
          rw.fNet = null; rw.fundOk = -1;
        };
        /* ---- 主源: 东财批量(一次请求, 分片 5 只/次, 片间 1200ms 防风控) ---- */
        var _emBatch = function(){
          var secs = [], map = {};
          for(var i=0;i<_cand.length;i++){
            var ix = _cand[i], sd = _secOf(rows[ix] && rows[ix].code);
            if(sd){ secs.push(sd); map[sd] = { ix:ix, code:String(rows[ix].code) }; }
          }
          if(!secs.length) return Promise.resolve(0);
          var got = 0;
          var runChunk = function(k){
            if(k >= secs.length) return Promise.resolve();
            var part = secs.slice(k, k+5);
            var url = 'https://push2.eastmoney.com/api/qt/ulist.np/get?fltt=2&fields=f12,f14,f62&secids=' + part.join(',');
            return hsFetchJSON(url, 8000).then(function(j){
              var arr = (j && j.data && j.data.diff) || [];
              for(var a=0;a<arr.length;a++){
                var o = arr[a] || {};
                var c6 = String(o.f12 || '');
                if(!c6) continue;
                var key = null;
                for(var z=0;z<part.length;z++){ if(part[z].slice(2) === c6){ key = part[z]; break; } }
                if(!key || !map[key]) continue;
                var v = parseFloat(o.f62);
                if(isFinite(v)){ _hit(map[key].ix, v, 'EM'); got++; }
              }
              if(k+5 < secs.length) return new Promise(function(ff){ setTimeout(ff, 1200); }).then(function(){ return runChunk(k+5); });
            }, function(){ /* 本片失败不重试, 留给备源 */ });
          };
          return runChunk(0).then(function(){ return got; });
        };
        /* ---- 备源: 新浪逐只(只补主源没取到的) ---- */
        var _sinaFill = function(){
          var todo = [];
          for(var i=0;i<_cand.length;i++){ var rw=rows[_cand[i]]; if(rw && rw.fundOk !== 1) todo.push(_cand[i]); }
          if(!todo.length) return Promise.resolve(0);
          var _base = 'https://vip.stock.finance.sina.com.cn/quotes_service/api/json_v2.php/MoneyFlow.ssi_ssfx_flzjtj?daima=';
          var _seq = function(tasks){
            var _p = Promise.resolve();
            for(var _s=0;_s<tasks.length;_s++){
              (function(_t){
                _p = _p.then(function(){ return _t(); }).then(function(){
                  return new Promise(function(ff){ setTimeout(ff, 350); });
                });
              })(tasks[_s]);
            }
            return _p;
          };
          var _tasks = todo.map(function(_ix){
            return function(){
              var sym = _preOf(rows[_ix] && rows[_ix].code);
              if(!sym) return Promise.resolve();
              return hsFetchJSON(_base + sym, 8000).then(function(j){
                var num = NaN;
                if(j && typeof j==='object'){ num = parseFloat(j.netamount); }
                if(isFinite(num)) _hit(_ix, num, 'SINA');
              }, function(){});
            };
          });
          return _seq(_tasks).then(function(){ return todo.length; });
        };
        /* ---- 收尾: 仍为 -1 的标记为取不到, 但保留原金叉 ---- */
        var _finalize = function(){
          for(var i=0;i<_cand.length;i++){
            var rw = rows[_cand[i]]; if(!rw) continue;
            if(rw.fundOk === 1){
              rw.fundOk = (rw.fNet > 0) ? 1 : 0;
              /* 只有明确拿到数据且非净流入才淘汰; 取不到(-1)保留原金叉, 不误杀 */
              if(rw.fundOk === 0) rw.xg = 0;
            } else {
              rw.fundOk = -1; rw.fNet = null; /* xg 保持不动 */
            }
          }
        };
        return _emBatch().then(function(){ return _sinaFill(); }).then(function(){ _finalize(); });
      })();

      /* ---- 6) 输出快照 ---- */
      var nd = new Date();
      var pp = function(x){ return (x<10?'0':'')+x; };
      var stamp = nd.getFullYear()+'-'+pp(nd.getMonth()+1)+'-'+pp(nd.getDate())+' '
                + pp(nd.getHours())+':'+pp(nd.getMinutes())+':'+pp(nd.getSeconds());
      var kOk = 0;
      for(var i3=0;i3<rows.length;i3++){ if(rows[i3].klLast) kOk++; }
      return Promise.all([_bdPromise, _ffPromise]).then(function(_all){
      var _bd = _all[0];
      return {
        node:'all', time:stamp, tradeDate:stamp.slice(0,10),
        total:rows.length, klineOk:kOk, boards:_bd, rows:rows,
        src:'auto', costMs:(Date.now()-t0)
      };
      });
    });
  });
};

window.hsLoadScan = function(force){
  if(_HS_SCAN_CACHE && !force) return Promise.resolve(_HS_SCAN_CACHE);
  /* [FIX-SCAN-INLINE] 第一优先: 宿主 buildHTML 内联注入的扫描快照。
     理由: 页面由宿主 wv.loadHTML() 以内联方式加载, 没有同源目录, fetch 相对路径必然失败;
     三个旧地址(127.0.0.1/localhost/raw.githubusercontent)在本机全不通。
     内联一份 scan_data.json 后, 打开即得, 零网络请求、零延时。 */
  try{
    var _inline = window.__SCAN_INIT__;
    if(_inline){
      var _oi = hsNormScan(_inline);
      if(_oi && _oi.rows && _oi.rows.length){
        _oi.inline = true;
        _HS_SCAN_CACHE = _oi;
        return Promise.resolve(_oi);
      }
    }
  }catch(_eIn){}
  /* [AUTO-2] 内联快照不够新时, 页面自己在线扫一次(真机自动刷新链路)。
     干路: 无论成功失败都不会阻塞首屏 —— 先把手上这份返回让页面先画, 后台扫完再重绘。
     _HS_SCAN_AUTO_ONLY 由手动刷新按钮置 true, 表示必须用新扫的结果。 */
  var _autoP = null;
  try{
    var _cur = _HS_SCAN_CACHE;
    var _need = force || !window.hsScanFresh(_cur || window.__SCAN_INIT__);
    var _enabled = (typeof window.hsScanOnline === 'function') && !window.__SCAN_AUTO_OFF;
    if(_need && _enabled && !window.__SCAN_AUTO.busy){
      window.__SCAN_AUTO.busy = true;
      _autoP = window.hsScanOnline({}).then(function(_o){
        var _n = hsNormScan(_o);
        if(_n && _n.rows && _n.rows.length){
          _n.auto = true;
          _HS_SCAN_CACHE = _n;
          window.__SCAN_AUTO = { done:true, busy:false, err:'', ts:Date.now() };
          window.__SCAN_LAST = _n;
          try{ if(window.__HSCFG) window.__HSCFG.scan = _n; }catch(_eA1){}
          try{ if(window.__INIT__) window.__INIT__.scan = _n; }catch(_eA2){}
          /* 扫完直接重绘扫描卡片 */
          try{ if(typeof renderScan === 'function') renderScan({ scan:_n }); }catch(_eA3){}
          return _n;
        }
        throw new Error('空结果');
      }).catch(function(_ee){
        window.__SCAN_AUTO = { done:true, busy:false, err:String((_ee&&_ee.message)||_ee||'失败'), ts:Date.now() };
        return null;
      });
    }
  }catch(_eAuto){}
  /* 已有一份可用快照: 立即返回它, 后台扫完再刷新(不卡首屏) */
  if(_HS_SCAN_CACHE && _HS_SCAN_CACHE.rows && _HS_SCAN_CACHE.rows.length && !force){
    return Promise.resolve(_HS_SCAN_CACHE);
  }
  var list = _HS_SCAN_URLBEST ? [_HS_SCAN_URLBEST].concat(_HS_SCAN_URLS) : _HS_SCAN_URLS.slice();
  var i = 0;
  function tryNext(){
    if(i >= list.length) return Promise.resolve(null);
    var u = list[i++];
    return hsFetchJSON(u, 6000).then(function(j){
      var o = hsNormScan(j);
      if(o){ _HS_SCAN_CACHE = o; _HS_SCAN_URLBEST = u; return o; }
      return tryNext();
    }).catch(function(){ return tryNext(); });
  }
  return tryNext();
};
window.hsLoadDay = function(code, n){
  n = n || 120;
  var s = hsSecid(code);
  /* [FIX-WAF] ifzq.gtimg.cn 的 fqkline/get 已被 WAF 封禁(501), 原单通道必然失败。
     改为按序多通道: 主用 proxy.finance.qq.com/ifzqgtimg 同构路径(参数一致, 返回体相同),
     旧 ifzq 保留为兑底, 两者都失败才报错。取数逻辑(字段下标/qt 处理/复权断点判断)完全不动。 */
  var _dayUrls = [
    'https://proxy.finance.qq.com/ifzqgtimg/appstock/app/newfqkline/get?param=' + s + ',day,,,' + n + ',qfq',
    'https://proxy.finance.qq.com/ifzqgtimg/appstock/app/fqkline/get?param=' + s + ',day,,,' + n + ',qfq',
    'https://ifzq.gtimg.cn/appstock/app/fqkline/get?param=' + s + ',day,,,' + n + ',qfq'
  ];
  function _tryDay(_i){
    if(_i >= _dayUrls.length) return Promise.reject(new Error('日K取数失败: 全部通道已试尽'));
    return hsFetchJSON(_dayUrls[_i], 9000).catch(function(){ return null; }).then(function(j){
      if(!j || j.code !== 0 || !j.data || !j.data[s]){
        if(_i + 1 < _dayUrls.length) return _tryDay(_i + 1);
        throw new Error('日K取数失败 code=' + ((j&&j.code!==undefined)?j.code:'?'));
      }
      return j;
    });
  }
  return _tryDay(0).then(function(j){
    if(!j) throw new Error('取数超时或网络失败');
    if(j.code !== 0 || !j.data || !j.data[s]) throw new Error('日K取数失败 code=' + (j.code===undefined?'?':j.code));
    var k = j.data[s];
    var rows = k.qfqday || k.day;
    if(!rows || !rows.length) throw new Error('日K无数据');
    var qt = (k.qt && k.qt[s]) ? k.qt[s] : null;
    var todayAmtWan = qt ? parseFloat(qt[37]) : 0;
    var bars = [], lastIdx = rows.length - 1;
    for(var i=0;i<rows.length;i++){
      var r = rows[i];
      var o=parseFloat(r[1]), c=parseFloat(r[2]), h=parseFloat(r[3]), l=parseFloat(r[4]), v=parseFloat(r[5]);
      var amt = (i===lastIdx && todayAmtWan>0) ? todayAmtWan*10000 : c*v*100;
      bars.push({d:r[0], o:o, h:h, l:l, c:c, v:v, amt:amt});
    }
    /* [FIX-P0-5] 复权口径同宿主 loadDay: 实时价与前复权末日差 >8% 视为复权断点, 不混用。 */
    var _hsC = bars[lastIdx].c;
    var _hsQ = qt ? parseFloat(qt[3]) : 0;
    var _hsP = _hsC;
    if (_hsQ > 0 && _hsC > 0) { _hsP = (Math.abs(_hsQ - _hsC) / _hsC <= 0.08) ? _hsQ : _hsC; }
    else if (_hsQ > 0) { _hsP = _hsQ; }
    var info = { name: qt?qt[1]:code, price: _hsP, priceSrc: (_hsP === _hsQ ? "实时" : "前复权末日"), todayAmt: todayAmtWan*10000 };
    return { bars:bars, info:info };
  });
};
/* [L3-EM-PAGE] 页面侧东财逐笔补拉。
   背景: 换股走 window.hsSwitch -> hsCompute, 完全不经过宿主 runOnce,
   而 __HSCFG.flow 只在首屏注入那一刻定死(那只票的值)。原实现直接采用它,
   于是换股后 L3 要么仍是旧票结论, 要么永远是「宿主未下发逐笔数据」。
   内部 WebView 没有 Scriptable 的 Request/loadString, 但页面 fetch 通道可用
   (hsLoadDay 拉腾讯K线、hsScanOnline 拉新浪行情已实证), 东财 details 接口
   带 Access-Control-Allow-Origin: *, 故页面可直连。
   返回 Promise, 永不 reject(失败一律 resolve 成 null), 不阻塞计算主链。 */
var _HS_FLOW_CACHE = {};   /* code -> {ts, v} */
var _HS_FLOW_TTL = 60000;  /* 与宿主侧一致: 60 秒内同票不重复拉 */
function hsFlowSecidEM(code){
  var c = String(code || '');
  if (!/^[0-9]{6}$/.test(c)) return null;
  if (c.charAt(0) === '6' || c.charAt(0) === '9') return '1.' + c;
  if (c.charAt(0) === '0' || c.charAt(0) === '2' || c.charAt(0) === '3') return '0.' + c;
  return null;   /* 北交所暂不支持 */
}
/* [SINA-FULL] 新浪逐笔回退: CN_TransListV2 返回 GBK 文本, 非 JSON, 需单独拉取 */
function hsFlowFetchSina(code){
  var c = String(code || '');
  if (!/^[0-9]{6}$/.test(c)) return Promise.resolve(null);
  var pre = '';
  if (c.charAt(0) === '6' || c.charAt(0) === '9') pre = 'sh';
  else if (c.charAt(0) === '0' || c.charAt(0) === '2' || c.charAt(0) === '3') pre = 'sz';
  else return Promise.resolve(null);
  var num = (typeof QY_FLOW_NUM !== 'undefined' ? QY_FLOW_NUM : 6000);
  var url = 'https://vip.stock.finance.sina.com.cn/quotes_service/view/CN_TransListV2.php?num=' + num + '&symbol=' + pre + c;
  return hsFetchText(url, 8000).then(function(txt){
    if (!txt || txt.indexOf('new Array(') < 0) return null;
    var tk = qyFlowParseSina(txt);
    if (!tk || !tk.length) return null;
    var st = flowStats3(tk);
    var lv = qyFlowL3x('buy', st);
    lv.src = 'SINA/' + tk.length + '笔';
    lv.code = c;
    return lv;
  }).catch(function(){ return null; });
}
function hsFlowFetchEM(code){
  var pEM = Promise.resolve(null);
  if (typeof QY_FLOW_EM_ON === 'undefined' || QY_FLOW_EM_ON) {
    var secid = hsFlowSecidEM(code);
    if (secid) {
      var g = (typeof QY_FLOW_EM_POS !== 'undefined' ? QY_FLOW_EM_POS : 5000);
      var url = 'https://push2.eastmoney.com/api/qt/stock/details/get'
              + '?secid=' + secid
              + '&fields1=f1,f2,f3,f4'
              + '&fields2=f51,f52,f53,f54,f55'
              + '&pos=-' + g
              + '&ut=fa5fd1943c7b386f172d6893dbfba10b';
      pEM = hsFetchJSON(url, 8000).then(function(o){
        if (!o || !o.data || !o.data.details || !o.data.details.length) return null;
        var tk = qyFlowParseEM(JSON.stringify(o));
        if (!tk || !tk.length) return null;
        var st = flowStats3(tk);
        var lv = qyFlowL3x('buy', st);   /* 与宿主 2412/2436 行同口径 */
        lv.src = 'EM/' + tk.length + '笔';
        lv.code = String(code);
        return lv;
      }).catch(function(){ return null; });
    }
  }
  /* [SINA-FULL] 东财拿不到就落新浪, 不再直接返回 null */
  return pEM.then(function(v){
    if (v) return v;
    return hsFlowFetchSina(code);
  });
}
function hsFlowFor(code){
  var c = String(code || '');
  if (!(typeof QY_FLOW_EM_ON !== 'undefined' ? QY_FLOW_EM_ON : true)) return Promise.resolve(null);
  var hit = _HS_FLOW_CACHE[c];
  if (hit && (Date.now() - hit.ts) < (hit.v ? _HS_FLOW_TTL : 15000)) return Promise.resolve(hit.v);
  return hsFlowFetchEM(c).then(function(v){
    /* 成功缓存 60 秒; 失败只存 15 秒(东财限流是临时的, 长时间缓存失败会让页面看起来像坏了) */
    _HS_FLOW_CACHE[c] = { ts: Date.now(), v: v };
    return v;
  });
}

/* 一次完整计算: 与宿主 runOnce 完全同一套算法 */
window.hsCompute = function(code, cash, total, posRaw){
  /* [PLAN-C] 本函数不再直接跑 qyFlowAsync: 内部 WebView 没有 Scriptable 的 Request,
     调用 qyFlowAsync 会报「r.loadString is not a function」。L3 结果优先用宿主下发的 __HSCFG.flow(需 code 匹配), 否则由 hsFlowFor 页面内直拉东财补算。 */
  return window.hsLoadDay(code, 320).then(async function(d){
    var bars = d.bars, info = d.info, price = info.price;
    var bi = find_bi(bars);
    var zs = find_zhongshu(bi, bars.length, price);
    /* [A2] 启运 L1/L2 两层管道取代原 state_L1 / posCalc / qyRankV6 三处旧规则逻辑 */
    var L1 = null, L2 = null;
    try { L1 = QY_L1.compute(bars, {}); } catch (_eL1) { L1 = null; }
    if (L1 && L1.ok) { try { L2 = QY_L2.run(L1); } catch (_eL2) { L2 = null; } }
    /* st 仅下游 packWeb 取 ma5/ma10/ma20 与状态字段, 直接由 L1 派生 */
    var st = { ma5: (L1 && L1.ma) ? L1.ma.ma5 : null, ma10: (L1 && L1.ma) ? L1.ma.ma10 : null, ma20: (L1 && L1.ma) ? L1.ma.ma20 : null, state: (L2 && L2.cls) ? L2.cls.key : null, stateTxt: (L2 && L2.cls) ? (L2.cls.tag || L2.cls.key) : null, up: null, upHigh: null, upLow: null, lastType: (L2 && L2.cls) ? L2.cls.form : null, nowVal: price, prevVal: null };
    var v20 = avg(bars.slice(-20).map(function(b){ return b.v; }), 20) || 1.0;
    var pb = secondary_pullback(bars, bi, v20);
    /* [FIX-P0-2] 原只传 9 参、缺 riskAmt，WebView 侧走 total x 0.5% 兜底，与宿主 qyRiskAmt 口径分叉。
       _riskH 必须先求值再传入：它原本定义在本函数后部，晚于此处调用。 */
    /* [FIX-P0-7] 无风险额就传 0(由 qy_size 守卫返回 0 股), 不再凭空给 500 */
    var _riskH = 0;
    try { _riskH = (window.__HSCFG && typeof window.__HSCFG.risk === "number" && window.__HSCFG.risk > 0) ? window.__HSCFG.risk : 0; } catch (_eRH) { _riskH = 0; }
    if (!(_riskH > 0)) { try { _riskH = (total > 0) ? total * QY_RISK_PCT : 0; } catch(_eRH2){ _riskH = 0; } }
    /* [V05-REPLACE] 传 holdShares: v05 的 total = cash + holdShares*price */
    var _holdH = 0;
    try { if (posRaw && typeof posRaw === 'object' && String(posRaw.code) === String(code) && typeof posRaw.shares === 'number') _holdH = posRaw.shares; } catch (_eHP) { _holdH = 0; }
    /* [FIX-HSPOSOF] window.hsPosOf 全文件从未定义(只见调用), 原兜底恒被守卫短路。
       改为按字符串键从 __HSCFG.posByCode 直取, 与 hsSwitch/宿主同源。 */
    try { if (!(_holdH > 0)) { var _pbcH = (window.__HSCFG && window.__HSCFG.posByCode) ? window.__HSCFG.posByCode[String(code)] : null; if (_pbcH && typeof _pbcH.shares === 'number' && _pbcH.shares > 0) _holdH = _pbcH.shares; } } catch (_eHP2) { }
    /* [A2] scan_buys 的 bi/zs/gap/st/pb/total/riskAmt 七参在函数体内零使用(已静态验证), 传 null/0 保持签名兼容 */
    /* [L3-EM-PAGE] 页面侧换股补拉: __HSCFG.flow 只在首屏注入时定死为一只票,
       hsSwitch 换股后不会重下发。故按 code 匹配: 对得上直接用(首屏零延时),
       对不上则页面内直拉东财 details 现算 L3, 并回写 __HSCFG.flow。
       拉不到降级为「未判」, 不抛错、不影响股数与 enabled。 */
    var _flowL3c = null;
    try {
      var _flH = (window.__HSCFG && window.__HSCFG.flow) ? window.__HSCFG.flow : null;
      var _flCode = (_flH && typeof _flH === 'object' && _flH.code != null) ? String(_flH.code) : '';
      /* [L3-EM-PAGE2] 只认 code 不够: 首屏那只票若宿主侧就拉失败了, code 恰好对得上,
         旧逻辑会直接采用这个失败结果并反复展示。改为还要看它是不是真拿到了数据:
         stats 存在 且 detail 里不含「拉取失败/未取到/未下发」才算可用。 */
      var _flDead = false;
      if (_flH && typeof _flH === 'object') {
        var _flD = String(_flH.detail || '');
        if (!_flH.stats || _flD.indexOf('拉取失败') >= 0 || _flD.indexOf('未取到') >= 0 || _flD.indexOf('未下发') >= 0 || _flD.indexOf('开关关闭') >= 0) _flDead = true;
      } else { _flDead = true; }
      /* [FIX-A] 原为 (_flCode === '' || _flCode === String(code))。
         宿主 qyFlowAsync 返回对象从不写 code, _flCode 恒为 '', 导致换任何票都直接
         沿用首屏那只票的 flow(茅台显示白银有色的整行)。改为严格相等: 无 code 一律不认。 */
      if (!_flDead && _flCode !== '' && _flCode === String(code)) {
        _flowL3c = _flH;
      } else {
        var _flG = null;
        try { _flG = await hsFlowFor(String(code)); } catch (_eF) { _flG = null; }
        if (_flG && typeof _flG === 'object') {
          _flowL3c = _flG;
          try { window.__HSCFG.flow = _flG; } catch (_eW) {}
        } else {
          _flowL3c = { lvl: null, tag: 'L3 未判', detail: '逐笔未取到·不影响买卖点', stats: null };
        }
      }
    } catch (_eL3c) {
      var _l3emC = ''; try { _l3emC = String((_eL3c && _eL3c.message) || _eL3c || '').slice(0, 120); } catch (_eEM) { _l3emC = ''; }
      _flowL3c = { lvl: null, tag: 'L3 未判', detail: '异常: ' + (_l3emC || '无message'), stats: null };
    }
    var A = scan_buys(bars, bi, zs, null, null, null, price, cash, total, _riskH, _holdH, { totalAsset: total, flow: _flowL3c, lockedStop: (function(){ try { return (posRaw && String(posRaw.code) === String(code) && posRaw.stop > 0) ? posRaw.stop : null; } catch(_eLS1){ return null; } })(), l2Grade: (L2 && L2.grade) ? L2.grade : "" });   /* [P14c] 注入 planSpec: 总资产口径统一为账户总资产, 止损锁定读持仓已存 stop */
    // ---- 账户层闸门: R1单股唯一/R2单股25%/R3总敞口50%/R4扣现金/R5破位不加仓 ----
    try {
      /* [FIX-2316] 原代码把对象当第二形参传给 applyToBuys,
         而签名是 applyToBuys(blist, positions, total, cash, code, price),
         导致 total/cash/code 全 undefined -> by_cash=NaN -> room/use=NaN -> R1~R5 全部失效,
         且 b.shares 被回填成 NaN。此处按签名依次传参。 */
      /* [FIX-POSA-ARR] applyToBuys 第二形参 positions 必须是数组(函数内用 .filter).
         原来传的是单个对象 posRaw, .filter 抛 TypeError, 被外圈 catch 静默吞掉,
         结果是 R1~R5 全套闸门在网页路径完全失效 —— 已持仓且浮亏的票仍给出买入股数。
         现改为数组包装, 与宿主路径 5147 行的 _posA0=[] 口径一致。 */
      var _posA1 = (posRaw && posRaw.shares > 0) ? posRaw : ((window.__HSCFG && window.__HSCFG.pos && window.__HSCFG.pos.shares > 0) ? window.__HSCFG.pos : null);
      var _posA = (_posA1 && _posA1.shares > 0) ? [_posA1] : [];
      /* [FIX-2316b] applyToBuys 的返回值是精简 rows(只含 no/name/shares/blocked/reason/rr),
         不含 enabled/trig/entry/stop/dir 等字段, 原来直接赋回 A 会让 qyRankV6 第一关
         if(!b.enabled) 恒真 -> 全部买点被判"禁用" -> qualified 恒空 -> decision 恒 null
         -> 上屏永远"今天没有可做的买点"。
         修法: 闸门结果只用于回填, 不覆盖 A 的元素结构。 */
      var _gatesA = ACCT.applyToBuys(A, _posA, total, cash, code, price);
      if (_gatesA && _gatesA.length) {
        var _gMap = {};
        for (var _gi = 0; _gi < _gatesA.length; _gi++) { var _gg = _gatesA[_gi]; if (_gg) _gMap[String(_gg.no)] = _gg; }
        for (var _ai = 0; _ai < A.length; _ai++) {
          var _ag = _gMap[String(A[_ai].no)];
          if (!_ag) continue;
          A[_ai].shares = _ag.shares;
          A[_ai].acct_blocked = !!_ag.blocked;
          A[_ai].acct_reason = _ag.reason || '';
          /* 账户层块住(如 R1 该股已持仓不加仓) -> 该买点不可做, 但仍保留在列表里可见 */
          if (_ag.blocked || !(_ag.shares > 0)) { A[_ai].enabled = false; A[_ai].enabledByAcct = true; }   /* [TIER-VIS] enabled=false 仅表示不可下单; enabledByAcct 标记是账户层挡的, 档位本身的 stop/结构位仍要可见 */
        }
      }
    } catch (e) { /* 账户层异常绝不阻断看盘 */ }
    /* ===== [A2] 持仓计算: 取代原 posCalc(posRaw, price, bars, zs) ===== */
    /* packWeb 仅消费 pos.hold / pos.stop / pos.shares 三项, 其余字段由 L1/L2 补齐 */
    var pc = { hold: false, shares: 0, cost: 0, stop: 0, pnl: 0, pnlPct: 0 };
    try {
      var _sh = (_holdH > 0) ? _holdH : 0;
      var _ct = (posRaw && typeof posRaw === "object" && String(posRaw.code) === String(code) && typeof posRaw.cost === "number") ? posRaw.cost : 0;
      if (!(_ct > 0)) { try { var _pbcC = (window.__HSCFG && window.__HSCFG.posByCode) ? window.__HSCFG.posByCode[String(code)] : null; if (_pbcC && typeof _pbcC.cost === 'number' && _pbcC.cost > 0) _ct = _pbcC.cost; } catch(_eCP2){} }   /* [FIX-HSPOSOF] 同上 */
      if (!(_ct > 0) && posRaw && typeof posRaw === "object" && typeof posRaw.entry === "number") _ct = posRaw.entry;
      if (_sh > 0) {
        pc.hold = true; pc.shares = _sh; pc.cost = _ct;
        pc.pnl = (_ct > 0) ? (_sh * (price - _ct)) : 0;
        pc.pnlPct = (_ct > 0) ? ((price - _ct) / _ct * 100) : 0;
        /* 止损取结构位: 20日最低与 (60日高 -2.5%) 中更低者, 与启运止损口径一致 */
        var _lo20 = (L1 && L1.range && L1.range.d20 && L1.range.d20.low > 0) ? L1.range.d20.low : 0;
        var _hi60 = (L1 && L1.range && L1.range.d60 && L1.range.d60.high > 0) ? L1.range.d60.high : 0;
        var _s1 = (_lo20 > 0) ? _lo20 : 0;
        var _s2 = (_hi60 > 0) ? _hi60 * 0.975 : 0;
        /* [STOPWHY] 记录止损到底取自哪里, 供表格与卡片显示真实依据 */
        var _stopSrc = "未定";
        if (_s1 > 0 && _s2 > 0) { pc.stop = Math.min(_s1, _s2); _stopSrc = (_s1 <= _s2) ? "20日最低" : "60日高-2.5%"; }
        else if (_s1 > 0) { pc.stop = _s1; _stopSrc = "20日最低"; }
        else if (_s2 > 0) { pc.stop = _s2; _stopSrc = "60日高-2.5%"; }
        else { pc.stop = 0; _stopSrc = "未定"; }
        /* [FIX-SW-STOP-2] 原只从 posRaw 取 stop 且严格 ===; 页面自治刷新(4306)传入的 posByCode 对象
           若无 stop 或 code 类型不符, pc.stop 恒 0 -> 5424 _structStop=0 -> 5440 挡掉全部档位止损。
           改为同源取法: posRaw 优先, 其次 __HSCFG.posByCode[String(code)], 再其次 __HSCFG.pos。 */
        (function(){
          var _st = 0;
          try{ if (posRaw && typeof posRaw === "object" && String(posRaw.code) === String(code) && typeof posRaw.stop === "number" && posRaw.stop > 0) _st = posRaw.stop; }catch(_eS1){}
          if (!(_st > 0)) { try{ var _pbS = (window.__HSCFG && window.__HSCFG.posByCode) ? window.__HSCFG.posByCode[String(code)] : null; if (_pbS && typeof _pbS.stop === "number" && _pbS.stop > 0) _st = _pbS.stop; }catch(_eS2){} }
          if (!(_st > 0)) { try{ var _gpS = window.__HSCFG && window.__HSCFG.pos; if (_gpS && String(_gpS.code||"") === String(code) && typeof _gpS.stop === "number" && _gpS.stop > 0) _st = _gpS.stop; }catch(_eS3){} }
          if (_st > 0) { pc.stop = _st; _stopSrc = "手动设定"; }
        })();
        /* [FIX-POSFIELDS] renderPos 读的是 pct/bePrice/stopWhy/price/t1, 这里一次补齐 */
        pc.price = price;
        pc.pct = (_ct > 0) ? ((price - _ct) / _ct * 100) : 0;
        /* [FIX-BEFEE] 保本位含费: 买入佣万2.5(min5) + 卖出佣万2.5(min5) + 印花税千1
           总成本 ≈ 成本×1.0012 + 10/股数, 这里按整笔反推每股保本价 */
        if (_ct > 0 && _sh > 0) {
          var _buyFee = Math.max(_ct * _sh * 0.00025, 5);
          var _sellFee = Math.max(_ct * _sh * 0.00025, 5) + _ct * _sh * 0.001;
          pc.bePrice = (_ct * _sh + _buyFee + _sellFee) / _sh;
        } else pc.bePrice = 0;
        /* [TIER-STOP] 档位止损优先: 买点表同源档位的 stop 只要比结构位更近且未破, 就升为主止损,
         结构位降为最后防线。取法与宿主机图逻辑完全一致(取最高的有效档位 stop)。 */
        pc.stopWhy = _stopSrc;
        try {
          var _structH = (pc.stop > 0) ? pc.stop : 0;
          var _tierH = 0; var _tierNameH = "";
          for (var _tH = 0; _tH < A.length; _tH++) {
            var _rH = A[_tH];
            if (!_rH) continue;
            if (_rH.enabled === false) continue;
            if (!(_rH.shares > 0)) continue;
            if (!(_rH.stop > 0) || !(_rH.stop < price)) continue;
            if (_rH.stop > _tierH) { _tierH = _rH.stop; _tierNameH = _rH.name || ("#" + _rH.no); }
          }
          if (_tierH > 0 && (!(_structH > 0) || _tierH > _structH + 1e-6)) {
            pc.stop = _tierH;
            pc.stopWhy = _tierNameH ? ("档位止损(" + _tierNameH + ")") : "档位止损";
          }
        } catch (_eTH) { }
        pc.t1 = false;
      }
    } catch (_ePC) { }
    var prevC = bars.length>1 ? bars[bars.length-2].c : price;
    var chgPct = prevC>0 ? (price-prevC)/prevC*100 : 0;
    var todayV = bars[bars.length-1].v;
    var vr = (v20>0) ? todayV/v20 : 0;
    var volTxt = todayV.toFixed(0)+"手 / 20日均 "+v20.toFixed(0)+"手 ("+vr.toFixed(2)+"倍)";
    /* ===== [A2] 仓位文案: 由 L2 结论 + scan_buys 首档可做买点拼出 ===== */
    var capTxt = "";
    try {
      var _firstOK = null;
      for (var _bi2 = 0; _bi2 < A.length; _bi2++) {
        var _r2 = A[_bi2];
        if (_r2 && _r2.enabled !== false && _r2.trig > 0 && _r2.shares > 0 && _r2.affordable !== false) { _firstOK = _r2; break; }
      }
      if (_firstOK) {
        capTxt = "买入(" + (_firstOK.name || "买点") + ") " + _firstOK.shares + "股 · 止损 " +
                 (Math.round(_firstOK.stop * 100) / 100) + " · 风险" + Math.round(_riskH) + "元";
        if (_firstOK.stop > 0 && price > _firstOK.stop) {
          capTxt += " (距 " + ((price - _firstOK.stop) / price * 100).toFixed(2) + "%)";
        }
        capTxt += " · 人工确认后手动下单";
        var _otherOK = 0;
        for (var _bi3 = 0; _bi3 < A.length; _bi3++) { if (A[_bi3] && A[_bi3] !== _firstOK && A[_bi3].enabled !== false && A[_bi3].trig > 0 && A[_bi3].shares > 0 && A[_bi3].affordable !== false) _otherOK++; }
        if (_otherOK > 0) capTxt += " · 另有" + _otherOK + "档可做";
        /* [FIX-ENREASON] 被风控拦下的档不是静默消失, 顶上要告知有几档被拦 */
        var _blkN1 = 0;
        for (var _bi5 = 0; _bi5 < A.length; _bi5++) { if (A[_bi5] && A[_bi5].enabled === false && A[_bi5].trig > 0 && (A[_bi5].enReason || A[_bi5].acct_reason)) _blkN1++; }
        if (_blkN1 > 0) capTxt += " · 另有" + _blkN1 + "档被规则拦截(见下方观察区)";
      } else {
        var _watchN = 0;
        for (var _bi4 = 0; _bi4 < A.length; _bi4++) { if (A[_bi4] && A[_bi4].enabled !== false && A[_bi4].trig > 0) _watchN++; }
        capTxt = "今天没有可做的买点" + (_watchN > 0 ? (" · 到位区" + _watchN + "档待人工确认") : "");
        var _blkN2 = 0;
        for (var _bi6 = 0; _bi6 < A.length; _bi6++) { if (A[_bi6] && A[_bi6].enabled === false && A[_bi6].trig > 0 && (A[_bi6].enReason || A[_bi6].acct_reason)) _blkN2++; }
        if (_blkN2 > 0) capTxt += " · 另有" + _blkN2 + "档被规则拦截(见下方观察区)";
        /* [FIX-CAPHINT] 已持仓时补一句真正原因, 避免用户只看到“没有可做的买点”而以为系统漏判。原因取账户层回填的 acct_reason, 不硬编码推测。 */
        if (pc && pc.hold && pc.shares > 0) {
          var _hintR = "";
          for (var _hi2 = 0; _hi2 < A.length; _hi2++) { if (A[_hi2] && A[_hi2].acct_reason) { _hintR = String(A[_hi2].acct_reason); break; } }
          capTxt += " (已持仓 " + pc.shares + " 股" + (_hintR ? (", " + _hintR) : ", 同股不加仓") + ")";
        }
      }
      if (L2 && L2.grade) capTxt = "[" + L2.grade + "] " + capTxt;
      /* [FIX-CAPTXT] L2 判回避/不做时, 仓位文案不得再给出具体买入股数, 否则与顶部横幅同屏自相矛盾 */
      if (L2 && (L2.grade === "回避" || L2.grade === "不做")) {
        capTxt = "[" + L2.grade + "] 本轮不做 · 不建仓, 不占位";
      }
      /* [QY-DECIDE] 决策层接线(WebView 侧): 唯一动作覆盖上面所有分档文案。
         风险额用 _riskH —— 已于本函数前部求值, 此处可直接用。
         非「买」时 size/stop 恒 0, 文案不再出现股数。 */
      try {
        var _dec = qyDecide({ price: price, A: A, pc: pc, L2: L2, riskAmount: _riskH });
        if (_dec.act === "卖") {
          capTxt = "卖出 · " + _dec.why;
        } else if (_dec.act === "不买") {
          capTxt = "不买 · " + _dec.why;
        } else if (_dec.act === "买") {
          capTxt = "买入 " + _dec.size + "股 · 止损 " + _dec.stop + " · " + _dec.why;
        } else {
          capTxt = "等 · " + _dec.why;
        }
      } catch (_eDEC) { }
    } catch (_eCT) { capTxt = "今天没有可做的买点"; }
    /* ===== [A2] 页面 rank 行: 由 scan_buys 三档直接映射 (取代原 qualified/watch 两分) ===== */
    var _rankRowsH = [];
    try {
      for (var _ri2 = 0; _ri2 < A.length; _ri2++) {
        var _rr2 = A[_ri2];
        if (!_rr2) continue;
        var _rstate;
        if (_rr2.enabled === false) _rstate = "不可做";
        else if (!(_rr2.trig > 0)) _rstate = "无触发价";
        else if (_rr2.shares > 0) _rstate = "可做";
        else _rstate = "观察区";
        _rankRowsH.push({ no: _rr2.no, name: _rr2.name, trig: _rr2.trig, entry: _rr2.entry, stop: _rr2.stop,
                          rr: _rr2.rr || 0, shares: _rr2.shares || 0, enabled: (_rr2.enabled !== false), enabledByAcct: !!_rr2.enabledByAcct,   /* [TIER-VIS] 必须透传账户层标记, 否则 packWeb 无法区分"不能下单"与"档位失效" */
                          state: _rstate, tag: "启运 L1/L2",
                          gapPct: (_rr2.trig > 0 && price > 0) ? ((price - _rr2.trig) / price) : 0,
                          dir: _rr2.dir || 0, sizeNote: _rr2.sizeNote || "", acct_reason: _rr2.acct_reason || "", enReason: _rr2.enReason || "",
                          l2Grade: _rr2.l2Grade || "", l2Hint: _rr2.l2Hint || "", l2Blocked: !!_rr2.l2Blocked,
                          /* [L3-BIND] 订单流 L3 只透传, 不参与 enabled 判定; 判真假的权限只在 qyFlowL3 一处 */
                          l3Tag: _rr2.l3Tag || "L3 未判", l3Text: _rr2.l3Text || "", l3Detail: _rr2.l3Detail || "", l3Lvl: (_rr2.l3Lvl === undefined ? null : _rr2.l3Lvl) });
      }
    } catch (_eRRH) { _rankRowsH = []; }
    /* [WEB-KEYLV] 页面侧关键价位现场生成(买/卖两侧)。
       位置: hsCompute 体内, 不在 packWeb 体内, 因此可安全调用已注入的
       qyKeyLevel / qyConfirmBuy / qyKeyLevelSell / qyConfirmSell
       (见 buildCalcSource refs 表 5749-5752, 三处口径与宿主侧同构镜像)。
       数据源: bars/zs/price 均取自 hsLoadDay 与 find_zhongshu, 与宿主一致。 */
    var sells = [];
    try {
      var _tiersWs = [];
      try {
        for (var _tWs = 0; _tWs < (_rankRowsH || []).length; _tWs++) {
          var _rWs = _rankRowsH[_tWs];
          if (!_rWs || !(_rWs.trig > 0) || !(_rWs.stop > 0)) continue;
          _tiersWs.push({ name: String(_rWs.name || ""), trig: _rWs.trig, stop: _rWs.stop });
        }
      } catch (_eTWs) { _tiersWs = []; }
      var _slKeyW = (typeof qyKeyLevelSell === "function") ? qyKeyLevelSell(bars, zs, price, false, _tiersWs) : null;
      if (_slKeyW && _slKeyW.key > 0) {
        var _slCfW = (typeof qyConfirmSell === "function") ? qyConfirmSell(bars, _slKeyW.key) : { ok:false, note:"验真函数缺失" };
        sells.push({ name: "卖" + _slKeyW.src, trig: Math.round(_slKeyW.key * 100) / 100, kind: "target",
                     dir: (_slCfW && _slCfW.ok) ? "已到" : "未到", up: true,
                     state: (_slCfW && _slCfW.ok) ? "可减仓" : "待验真",
                     why: ((_slKeyW.why || "") + " | " + ((_slCfW && _slCfW.note) || "")),
                     score: _slKeyW.score || 0, gapPct: _slKeyW.gapPct || 0, confirmed: !!(_slCfW && _slCfW.ok) });
        var _slCandW = _slKeyW.cands || [];
        for (var _sqW = 0; _sqW < _slCandW.length; _sqW++) {
          var _c2W = _slCandW[_sqW];
          if (!_c2W || !(_c2W.key > 0)) continue;
          if (Math.abs(_c2W.key - _slKeyW.key) < 1e-9) continue;
          sells.push({ name: "压力" + _c2W.src, trig: Math.round(_c2W.key * 100) / 100, kind: "target",
                       dir: "未到", up: true, state: "参考",
                       why: ((_c2W.why || "") + " (候选, 非最优)"),
                       score: _c2W.score || 0, gapPct: _c2W.gapPct || 0, confirmed: false });
        }
      }
    } catch (_eSLW) { sells = []; }

    var buysLv = [];
    try {
      /* [TIER-ABCD] 档位买点作为 T 类候选进入同一套打分: 取 rank 中 stop 有效的档, trig 作候选价 */
      var _tiersW = [];
      try {
        for (var _tW = 0; _tW < (_rankRowsH || []).length; _tW++) {
          var _rW = _rankRowsH[_tW];
          if (!_rW || !(_rW.trig > 0)) continue;
          if (!(_rW.stop > 0)) continue;
          _tiersW.push({ name: String(_rW.name || ""), trig: _rW.trig, stop: _rW.stop });
        }
      } catch (_eTW) { _tiersW = []; }
      var _blKeyW = (typeof qyKeyLevel === "function") ? qyKeyLevel(bars, zs, price, _tiersW) : null;
      if (_blKeyW && _blKeyW.key > 0) {
        var _blCfW = (typeof qyConfirmBuy === "function") ? qyConfirmBuy(bars, _blKeyW.key) : { ok:false, note:"验真函数缺失" };
        /* [POS-6] 位置效应: 独立于裸K验真的一维, 只调整 score, 不改 ok 判定 */
        var _posW = (typeof qyPosGrade === "function") ? qyPosGrade(bars) : { grade:"NA", mult:1, note:"位置函数缺失" };
        buysLv.push({ name: "支撑" + _blKeyW.src, trig: Math.round(_blKeyW.key * 100) / 100, kind: "support",
                      dir: (_blCfW && _blCfW.ok) ? "已到" : "未到", up: false,
                      state: (_blCfW && _blCfW.ok) ? "可买" : "待验真",
                      why: ((_blKeyW.why || "") + " | " + ((_blCfW && _blCfW.note) || "") + " | " + _posW.note),
                      score: Math.round((_blKeyW.score || 0) * (_posW.mult || 1) * 10) / 10,
                      posGrade: _posW.grade, posMult: _posW.mult, scoreRaw: _blKeyW.score || 0,
                      gapPct: _blKeyW.gapPct || 0, confirmed: !!(_blCfW && _blCfW.ok) });
        var _blCandW = _blKeyW.cands || [];
        for (var _bqW = 0; _bqW < _blCandW.length; _bqW++) {
          var _b2W = _blCandW[_bqW];
          if (!_b2W || !(_b2W.key > 0)) continue;
          if (Math.abs(_b2W.key - _blKeyW.key) < 1e-9) continue;
          buysLv.push({ name: "支撑" + _b2W.src, trig: Math.round(_b2W.key * 100) / 100, kind: "support",
                        dir: "未到", up: false, state: "参考",
                        why: ((_b2W.why || "") + " (候选, 非最优)"),
                        score: _b2W.score || 0, gapPct: _b2W.gapPct || 0, confirmed: false });
        }
      }
    } catch (_eBLW) { buysLv = []; }
    return packWeb({ code:code, name:info.name, price:price, chgPct:chgPct, flow:_flowL3c,  /* [L3-FIX] L3 与有没有买点无关, 直接把算好的 flow 下发, 不再从 rank 里捞 */
      types: (function(){ try { return (typeof api !== "undefined" && api && typeof api.types === "function" && bars) ? api.types(bars) : null; } catch(_eTY){ return null; } })(),   /* [FIX-TYPES] 页面侧自己算判据层 */
      st:st, zs:zs, pb:pb, rank:_rankRowsH, rankV6:null, pos:pc, sells:sells, alerts:[], top1:null,
      blist:A, all:A, volTxt:volTxt, cash:cash, total:total, capTxt:capTxt, bars:bars, L2:L2, buysLv:buysLv,
      /* [FIX-SCOPE] 页面侧自己算 tag3: 页面里已有注入的 _qyTag3/_stcPos/_stcVol/_stcForm */
      tag3: (function(){ try { return (L2 && L2.cls && typeof _qyTag3 === 'function') ? _qyTag3(L2.cls) : null; } catch(_e){ return null; } })() });
  });
};
/* 主循环: 取数成功 -> 渲染 + 亮绿灯; 失败 -> 红条, 页面保持不动 */
window.hsBusy = false;
window.hsFailStreak = 0;
window.hsTimer = null;
window.hsBaseMs = 12000;
window.hsCurMs = 12000;
window.hsLastOkAt = 0;
window.hsBoot = function(opts){
  opts = opts || {};
  var cfg = window.__HSCFG;
  if(opts.code) cfg.code = String(opts.code);
  if(typeof opts.cash === 'number') cfg.cash = opts.cash;
  if(typeof opts.total === 'number') cfg.total = opts.total;
  if(opts.pos !== undefined) cfg.pos = opts.pos;
  cfg.pos = cfg.pos || { cost:null, shares:0, buyDate:null, code:cfg.code };
  /* [FIX] 不能无条件用 cfg.code 改写 cfg.pos.code:
     一旦 cfg.code 是脏值(如换股输入举例被当成真代码), 真实持仓就会被改名成空壳,
     表现为 cfgpos=sh0/c0/xxxxxx 且 pbcKeys=[]。只在原本没有 code 时补。 */
  if(!cfg.pos.code) cfg.pos.code = cfg.code;
  if(window.hsTimer){ clearTimeout(window.hsTimer); window.hsTimer = null; }
  var run = function(){
    /* [FIX-BUSY] hsBusy 必须有超时兜底: 原先只有 promise 的 then/catch 会复位,
       一旦 hsCompute 同步抛错或 promise 永不 settle, hsBusy 永久 true,
       此后每轮 run() 都在第一行 return, 表现为「进入页面后一直不更新, 换股后才恢复」。 */
    if(window.hsBusy){
      var _idle = Date.now() - (window.hsBusyAt || 0);
      if(_idle < 45000){ return; }
      /* 卡死超时: 强制解锁, 继续本轮 */
      window.hsBusy = false;
    }
    window.hsBusy = true;
    window.hsBusyAt = Date.now();
    /* [FIX-pos] 持仓必须按 cfg.code 从 posByCode 取, 不能直接用 cfg.pos:
       cfg.pos 会在换到无持仓的票时被空壳占据, 导致切回原股票时原持仓不显示。 */
    var _posNow = null;
    try{
      var _pbcN = (cfg && cfg.posByCode) ? cfg.posByCode[String(cfg.code)] : null;
      if(_pbcN && _pbcN.shares > 0) _posNow = _pbcN;
      else if(cfg && cfg.pos && String(cfg.pos.code||"") === String(cfg.code) && cfg.pos.shares > 0) _posNow = cfg.pos;
    }catch(_ePN){ _posNow = null; }
    /* [FIX-SYNC] 用 Promise.resolve().then 包一层, 使 hsCompute 的同步抛错也走 .catch,
       否则 hsBusy 永不复位。 */
    Promise.resolve().then(function(){
      return window.hsCompute(cfg.code, cfg.cash, cfg.total, _posNow);
    }).then(function(payload){
      window.hsBusy = false;
      window.hsFailStreak = 0;
      window.hsCurMs = window.hsBaseMs;
      window.hsLastOkAt = Date.now();
      /* [FIX-SCAN-B1] 页面侧无 Java/FileManager, 宿主注入的 scan 恒 null, 扫描卡片必然空态。
         改为页面自己取扫描快照(hsLoadScan), 取到再画; 取不到照常画, 不阻塞主流程。 */
      var _applyA = function(_sc){
        if(_sc){ try{ payload.scan = _sc; }catch(_e1){} try{ if(window.__INIT__) window.__INIT__.scan = _sc; }catch(_e2){} }
        try{ if(window.applyData) window.applyData(payload); }catch(e){}
        try{ window.lastOk(); }catch(e){}
        try{ if(window.swDone) window.swDone(); }catch(e){}
        window.hsTimer = setTimeout(run, window.hsCurMs);
      };
      var _spA = (typeof window.hsLoadScan === 'function') ? window.hsLoadScan() : null;
      if(_spA && typeof _spA.then === 'function'){
        _spA.then(function(_sc){ _applyA(_sc); }, function(){ _applyA(null); });
      } else { _applyA(null); }
    }).catch(function(e){
      window.hsBusy = false;
      window.hsFailStreak++;
      /* [FIX-BACKOFF] 上限由 48000 压缩到 20000: 48s 已明显超过用户可感知的"不更新"阈值 */
      if(window.hsCurMs < 20000) window.hsCurMs = window.hsCurMs*2;
      if(window.hsCurMs > 20000) window.hsCurMs = 20000;
      var msg = String((e&&e.message)||e||'取数失败');
      try{ if(window.offline) window.offline(msg, window.hsFailStreak); }catch(_){}
      try{ if(window.swFail && document.getElementById('swBox')) window.swFail(msg); }catch(_){}
      window.hsTimer = setTimeout(run, window.hsCurMs);
    });
  };
  window.hsRunOnce = run;
  if(opts.immediate !== false){ run(); } else { window.hsTimer = setTimeout(run, 300); }
};
/* [FIX-VIS] 回前台补偿刷新:
   全文件原先没有任何 visibilitychange 监听, 页面切到后台再回来时
   setTimeout 被挂起或延迟, gap 变大但没人立即补一次, 表现为"回来还是旧数据"。
   回前台若距上次成功超过 15s 或存在失败退避, 直接重启主循环。 */
document.addEventListener("visibilitychange", function(){
  try{
    if(document.visibilityState !== "visible") return;
    var _gap = window.hsLastOkAt ? (Date.now() - window.hsLastOkAt) : 999999;
    if(_gap < 15000 && !(window.hsFailStreak > 0)) return;
    window.hsBusy = false;
    window.hsBusyAt = 0;
    window.hsFailStreak = 0;
    window.hsCurMs = window.hsBaseMs;
    if(window.hsTimer){ clearTimeout(window.hsTimer); window.hsTimer = null; }
    if(window.hsBoot) window.hsBoot({ immediate: true });
  }catch(_eVIS){}
});
/* 前端换股: 自己取数自己重画, 不写任何 __switch 通道 */
function hsShowDiag(){
  /* 【临时排查版】把最近 6 条 __DIAG 画到底部, 查完把 DBG 改回 false 即关闭 */
  var DBG = false;
  if(!DBG) return;
  try{
    var arr = (window.__DIAG||[]).slice(-6);
    if(!arr.length) return;
    var el = document.getElementById("__diagbox");
    if(!el){
      el = document.createElement("div");
      el.id = "__diagbox";
      el.style.cssText = "position:fixed;left:0;right:0;bottom:0;z-index:99999;background:#101418;color:#7fe0a0;font:10px/1.35 monospace;padding:6px 8px;border-top:1px solid #2c3a30;white-space:pre-wrap;word-break:break-all;max-height:38%;overflow:auto;";
      el.addEventListener("click", function(){ el.parentNode && el.parentNode.removeChild(el); });
      document.body.appendChild(el);
    }
    el.textContent = arr.join(String.fromCharCode(10));
  }catch(e){}
}

function _POSDUMP(o){ try{ return 'sh'+(o.shares||0)+'/c'+(o.cost||0)+'/'+(o.code||''); }catch(e){ return 'ERR'; } }
window.hsSwitch = function(code){
  var cfg = window.__HSCFG;
  window.hsSwitchTo = String(code);
  if(window.swBusy) window.swBusy(true);
  /* 换股必须带上目标股自己的持仓, 不能写死空仓:
     原来这里硬传 {cost:null,shares:0}, 于是切回已持仓的股票会被画成空仓。
     优先用宿主注入的分账快照 cfg.posByCode[code], 其次退回 cfg.pos(同码才用), 最后才空仓。 */
  var _tgtCode = String(code);
  /* [FIX-A] 换股先作废旧票的 L3 快照: 即使 code 匹配已收紧, 也不该让上一只票的对象在新票计算期间存活。
     清空后 hsCompute 的 _flCode==='' 会让它走 hsFlowFor 现场补拉, 拿到新票自己的数。 */
  try{ window.__HSCFG.flow = null; }catch(_eFA0){}
  /* [FIX] 只接受 6 位数字代码; 脏值直接中止, 不改动 cfg 任何字段 */
  if(!/^[0-9]{6}$/.test(_tgtCode)){ try{ if(window.swFail) window.swFail("代码不合法: " + _tgtCode); }catch(_e9){} return; }
  var _posForTgt = null;
  try{
    var _pbc = cfg && cfg.posByCode ? cfg.posByCode[_tgtCode] : null;
    if(_pbc && _pbc.shares > 0) _posForTgt = _pbc;
    else if(cfg && cfg.pos && String(cfg.pos.code||'') === _tgtCode && cfg.pos.shares > 0) _posForTgt = cfg.pos;
  }catch(_e){}
  try{ window.__DIAG = window.__DIAG || []; window.__DIAG.push('SW tgt=' + _tgtCode + ' pbcKeys=' + JSON.stringify(Object.keys(cfg&&cfg.posByCode||{})) + ' pbcHit=' + (cfg&&cfg.posByCode&&cfg.posByCode[_tgtCode]?_POSDUMP(cfg.posByCode[_tgtCode]):'none') + ' cfgpos=' + (cfg&&cfg.pos?_POSDUMP(cfg.pos):'null') + ' -> chosen=' + (_posForTgt?_POSDUMP(_posForTgt):'EMPTY')); }catch(_){}
  var _posResolved = !!_posForTgt;   /* 是否真的拿到了持仓 */
  if(!_posForTgt){
    /* 查不到就当作"无持仓记录"传给计算, 但绝不回写 cfg.pos(见下方守卫) */
    _posForTgt = { cost:null, shares:0, buyDate:null, code:_tgtCode };
    try{ window.__DIAG.push('SW_MISS tgt=' + _tgtCode + ' snapshotKeys=' + JSON.stringify(Object.keys((cfg&&cfg.posByCode)||{}))); }catch(_){}
  }
  window.hsCompute(code, cfg.cash, cfg.total, _posForTgt)
    .then(function(payload){
      cfg.code = _tgtCode;
      /* 守卫: 只有真的解析到持仓才回写。查不到时保持原 cfg.pos 不动, 防止换股把真实持仓覆盖成空仓 */
      if(_posResolved){ cfg.pos = _posForTgt; }
      else { try{ window.__DIAG.push('SW_KEEP old pos=' + (cfg&&cfg.pos?_POSDUMP(cfg.pos):'null')); }catch(_){} }
      /* [FIX-SCAN-B1] 换股同理: 换股走独立 hsCompute 链, 不补 scan 会导致换股后卡片再次空态 */
      var _applyB = function(_sc){
        if(_sc){ try{ payload.scan = _sc; }catch(_e1){} try{ if(window.__INIT__) window.__INIT__.scan = _sc; }catch(_e2){} }
        try{ if(window.applyData) window.applyData(payload); }catch(e){}
        try{ window.lastOk(); }catch(e){}
        try{ if(window.swDone) window.swDone(); }catch(e){}
        try{ hsShowDiag(); }catch(_){ }
        if(window.hsTimer){ clearTimeout(window.hsTimer); window.hsTimer = null; }
        window.hsFailStreak = 0; window.hsCurMs = window.hsBaseMs;
        window.hsBoot({ immediate:false });
      };
      var _spB = (typeof window.hsLoadScan === 'function') ? window.hsLoadScan() : null;
      if(_spB && typeof _spB.then === 'function'){
        _spB.then(function(_sc){ _applyB(_sc); }, function(){ _applyB(null); });
      } else { _applyB(null); }
    })
    .catch(function(e){
      var msg = String((e&&e.message)||e||'取数失败');
      try{ if(window.swFail) window.swFail(msg); }catch(_){}
    });
};

/* [BOOT-FIX] 真机首屏兜底: 全文件原先只有 DOMContentLoaded 与我即时就绪两个入口,
   而 Scriptable WebView 用 loadHTML 加载时, 第一个 script 块执行于 readyState=loading,
   立即调用被跳过; DOMContentLoaded 在部分 iOS 版本下也不保证触发,
   结果 applyData 从未执行 -> 页面永远停在「加载中…」, 所有卡片空白。
   本块(第二个 script, 计算层与启动器已在同一块内)执行时所有函数均已就绪,
   这里以 50ms 轮询等待 DOM 可用后强制启动一次, 最多 8 秒, 幂等。*/
(function(){
  if(window.__BOOT_FIX_DONE__) return;
  var tried = 0;
  window.__DIAG = window.__DIAG || {};
  var diag = window.__DIAG;
  diag.trace = [];
  var log = function(k, v){ try{ diag.trace.push(k + '=' + v); }catch(_){} };
  var kick = function(){
    try{
      /* [FIX-RS] 不再硬等 readyState: iOS loadHTML 下 readyState 可能长期停在 loading,
         曾经的判定会把启动器拖到 8s 上限后静默放弃。DOM 里能取到 actTxt 就说明已可用。 */
      if(!document.body) { log('body','null'); return false; }
      var root = document.getElementById("actTxt");
      if(!root) { log('actTxt','null'); return false; }
      window.__BOOT_FIX_DONE__ = 1;
      log('INIT', !!window.__INIT__);
      log('HSCFG', !!window.__HSCFG_INIT);
      log('hsBoot', typeof window.hsBoot);
      log('hsBootRender', typeof window.hsBootRender);
      log('applyData', typeof window.applyData);
      log('SCANINIT', !!window.__SCAN_INIT__);
      /* 一、有宿主注入快照 -> 直接画首屏(含扫描) */
      var init = window.__INIT__;
      if(init && typeof window.hsBootRender === "function"){
        try{ window.hsBootRender(init); log('render','ok'); }
        catch(e1){ log('e1', String(e1 && e1.message || e1));
          try{ window.applyData(init); log('apply','ok'); }
          catch(e2){ log('e2', String(e2 && e2.message || e2)); } }
      } else if(init && typeof window.applyData === "function"){
        try{ window.applyData(init); log('apply','ok'); }
        catch(e3){ log('e3', String(e3 && e3.message || e3)); }
      } else {
        log('render','skipped init=' + (!!init));
      }
      /* 二、无论上面是否画过, 启动自治主循环(自己 fetch 刷新) */
      if(typeof window.hsBoot === "function"){
        try{ window.hsBoot({ immediate:true }); log('boot','called'); }
        catch(e4){ log('e4', String(e4 && e4.message || e4)); }
      } else {
        log('boot','missing');
      }
      /* [FIX-VIS-DIAG] 把诊断结论写到可见位置: actTxt 显示一句摘要,
         并在 liveTxt 放完整 trace, 真机截图即可看到到底哪一步为空。 */
      try{
        var _vb = document.getElementById('actTxt');
        if(_vb){
          var _miss = [];
          if(typeof window.hsBootRender !== 'function') _miss.push('hsBootRender');
          if(typeof window.applyData !== 'function') _miss.push('applyData');
          if(typeof window.hsBoot !== 'function') _miss.push('hsBoot');
          if(!window.__INIT__) _miss.push('__INIT__');
          _vb.textContent = _miss.length ? ('缺: ' + _miss.join(',')) : ('DIAG_OK ' + diag.trace.join(' '));
        }
        var _vl = document.getElementById('liveTxt');
        if(_vl) _vl.textContent = diag.trace.join(' ');
      }catch(_vd){}
      return true;
    }catch(eK){ log('eK', String(eK && eK.message || eK)); return false; }
  };
  var tick = function(){
    tried += 50;
    var ok = false;
    try{ ok = kick(); }catch(eT){ log('eT', String(eT && eT.message || eT)); }
    if(!ok && tried < 30000){ setTimeout(tick, 50); return; }
    if(!ok){
      diag.giveUp = tried;
      try{
        var r = document.getElementById("actTxt");
        if(r) r.textContent = '启动失败@' + tried + 'ms | ' + diag.trace.join(' ');
        var lp = document.getElementById("liveTxt");
        if(lp) lp.textContent = 'DIAG';
      }catch(_){}
    }
  };
  tick();
})();
</script>
</body>
</html>
`;

// 把 ctx 转成前端要的结构。所有阈值都来自计算, 不写死任何价位

/* secid 换算: 宿主与页面共用(页面侧还有一份同名副本在 _WEB_BODY 里), 放在这里是为了 buildCalcSource 能把它 toString 给页面 */
function hsSecid(code){ /* 注意: 这段在 hsCompute 里被调用, 必须靠函数声明提升, 不能写成 var hsSecid = function ... */
  var c = String(code||'').trim();
  if(/^6|^9/.test(c)) return 'sh'+c;
  if(/^0|^2|^3/.test(c)) return 'sz'+c;
  if(/^4|^8/.test(c)) return 'bj'+c;
  return 'sh'+c;
}

// ===== 账户层 + 账本层 (前端/宿主共用同一份源码) =====
// ===== 账户层 (资金分散管理) v1 =====
// 职责: 全局约束。单笔仓位由 pos_size 算, 本层只管"还能不能用"。
// 规则(已与用户确认):
//   R1 同一股票同时只允许持有一个买点的仓位 -> 已持仓则该股不再给新买点股数
//   R2 单股总仓位上限 25% (取买点3 最严一档)
//   R3 总敞口上限 50% (两三只股票共存时的资金池)
//   R4 现金必须扣减, 不是每次拿全款算
//   R5 破位途中绝不加仓 -> 已持仓股票一律不叠加
var ACCT = (function () {

  var MAX_PER_STOCK = 0.25;   // 单股上限
  var MAX_TOTAL_EXPO = 0.50;  // 总敞口上限

  function round2(x) { return Math.round(x * 100) / 100; }

  // positions: [{code, entry, shares, stop, ts}]
  // 返回 {total_mv, cash_used, expo_pct, count}
  function summarize(positions, total) {
    /* [FIX-P0-7] 去 30000 写死: 总资产未知时 t=0, 下方 expo_pct 按 mv>0 判 100%(保守挡住加仓) */
    var t = total && total > 0 ? total : 0;
    var mv = 0;
    var list = positions || [];
    for (var i = 0; i < list.length; i++) {
      var p = list[i];
      if (!p || !p.shares || p.shares <= 0) continue;
      /* [AGG-PX] 敞口按【现价】聚合: p.price 缺失时查 _QY_PX[code] 现价缓存, 仍缺失才回退成本价。
         原实现只取 cost -> 浮亏时市值按成本算, 敞口被高估 -> R3 提前挡单, 与 R6 意图相反。
         _QY_PX 由主链 qySetPx() 回填(见 [0.5pct]), 纯内存, 不联网不落盘。 */
      var px = (p.price && p.price > 0) ? p.price
        : ((typeof _QY_PX !== 'undefined' && _QY_PX[String(p.code)] > 0) ? _QY_PX[String(p.code)]
        : ((p.cost && p.cost > 0) ? p.cost : ((p.entry && p.entry > 0) ? p.entry : 0)));
      mv += px * p.shares;
    }
    return { total_mv: round2(mv), expo_pct: round2((t > 0) ? (mv / t * 100) : (mv > 0 ? 100 : 0)), count: list.filter(function(p){return p && p.shares>0;}).length };
  }

  // 新买点可用额度检查
  // 输入: positions 现有持仓, total 总资金, cash 当前真实现金, code 目标股, price 进场价, wantShares 单笔想买
  // 输出: {shares, blocked, reason, expo_before, expo_after, cap_room}
  function gate(positions, total, cash, code, price, wantShares, wantNote) {
    var t = total && total > 0 ? total : 0;   /* [FIX-P0-7] 去 30000 写死 */
    var list = (positions || []).filter(function (p) { return p && p.shares > 0; });
    var s0 = summarize(list, t);
    var res = { shares: 0, blocked: false, reason: '', expo_before: s0.expo_pct, expo_after: s0.expo_pct, cap_room: 0 };

    /* [FIX-P0-7] 总资金未知(t=0)时不装R3挡单: 报真实原因, 也别把未知当成满仓去解释 */
    if (!(t > 0)) {
      res.blocked = true;
      res.reason = '总资金未知(现金/资产未填), 不给股数';
      return res;
    }

    // R1 / R5: 同一股票已持仓 -> 不加仓
    for (var i = 0; i < list.length; i++) {
      if (String(list[i].code) === String(code)) {
        res.blocked = true;
        res.reason = 'R1 该股已持仓 ' + list[i].shares + ' 股, 破位途中不加仓';
        return res;
      }
    }

    // R6: 持仓浮亏 -> 本轮禁止加仓 (防止亏损时敞口按现价算变小、越亏越敢买)
    var _lossList = [];
    var _mvRisk = 0;
    for (var _li = 0; _li < list.length; _li++) {
      var _q = list[_li] || {};
      var _sq = Number(_q.shares) || 0;
      if (_sq <= 0) continue;
      var _qCost = Number(_q.cost) || Number(_q.entry) || 0;
      var _qPx = Number(_q.price) || _qCost;
      if (_qCost > 0) {
        _mvRisk += Math.max(_qCost, _qPx) * _sq;
        if (_qPx < _qCost) _lossList.push(String(_q.code) + '(' + _qPx + '<' + _qCost + ')');
      }
    }
    if (_lossList.length > 0) {
      res.blocked = true;
      res.lossBlocked = true;
      res.reason = 'R6 持仓浮亏, 本轮禁止加仓: ' + _lossList.join(', ');
      return res;
    }

    if (!wantShares || wantShares <= 0) {
      res.blocked = true;
      /* [P19a] wantNote 来自 qyPlanV05().sizes[].note (风险约束层的拒绝原因), 有则透传具体原因
         注意: 风险层与敞口层是两道独立约束, 不是同一个数算两遍:
           风险层 qyPlanV05: 单笔风险 = 总资产 x 2%, 股数 = floor(riskAmt/止损距离/100)*100  -> 能安全买多少
           敞口层 ACCT.gate: 单股 <= 25% 总资产, 总敞口 <= 50%, 且不超过现金                -> 最多允许多少
         最终股数 = min(风险层, 敞口层), 取小值是有意的, 不是重复计算。 */
      res.reason = (wantNote && String(wantNote).length > 0)
        ? String(wantNote)
        : '单笔仓位算不出股数(盈亏比/现金不足/买不起一手)';
      return res;
    }

    // R3: 总敞口上限
    var expo_cap_mv = t * MAX_TOTAL_EXPO;
    var room_mv = expo_cap_mv - Math.max(s0.total_mv, _mvRisk);
    if (room_mv <= 0) {
      res.blocked = true;
      res.reason = 'R3 总敞口已达 ' + s0.expo_pct + '% (上限 ' + (MAX_TOTAL_EXPO * 100) + '%)';
      res.expo_after = s0.expo_pct;
      return res;
    }

    // R2: 单股上限
    var stock_cap_mv = t * MAX_PER_STOCK;
    var by_stock = Math.floor(stock_cap_mv / price);
    var by_expo = Math.floor(room_mv / price);
    var by_cash = Math.floor(cash / price);
    var room = Math.min(by_stock, by_expo, by_cash);
    room = Math.floor(room / 100) * 100;
    res.cap_room = room;

    if (room <= 0) {
      res.blocked = true;
      res.reason = 'R4 现金 ' + round2(cash) + ' 元不足一手 或 额度已满';
      return res;
    }

    var use = Math.min(wantShares, room);
    use = Math.floor(use / 100) * 100;
    if (use <= 0) {
      res.blocked = true;
      res.reason = '额度不足一手';
      return res;
    }

    res.shares = use;
    /* [FIX-P0-7] t=0 时除零守卫: 视为满仓 100% */
    res.expo_after = round2((t > 0) ? ((s0.total_mv + price * use) / t * 100) : 100);
    if (use < wantShares) {
      res.reason = '已按账户层从 ' + wantShares + ' 股压到 ' + use + ' 股(单股≤' + (MAX_PER_STOCK*100) + '% / 总敞口≤' + (MAX_TOTAL_EXPO*100) + '% / 不超现金)';
    }
    return res;
  }

  // 逐买点批量过闸: blist 会被原地改 shares, 并挂 acct 说明
  // 同一只股票多个买点同时成立时, 只放行排序最靠前的一个(R1 的落地)
  // 候选买点排序: 可做优先 -> 盈亏比降序 -> 编号升序(稳定)
  function buyRank(b) {
    var ok = (b.enabled && !b.acct_disabled && b.shares > 0) ? 0 : 1;
    var rr = (b.rr && b.rr > 0) ? -b.rr : 0;
    return ok * 100000 + rr * 100 + (b.no || 0) * 0.001;
  }

  function applyToBuys(blist, positions, total, cash, code, price) {
    var rows = [];
    if (!blist || !blist.length) return rows;

    // 第一轮: 每个买点先各自过闸, 记录单笔结果
    var gates = [];
    for (var i = 0; i < blist.length; i++) {
      var b = blist[i];
      /* [FIX-SIZENOTE] 透传 pos_size 给出的具体原因, 让 gate 拒绝时不再说笼统话 */
      var g = gate(positions, total, cash, code, b.entry || price, b.shares, b.sizeNote);
      gates.push(g);
    }

    // 第二轮: 选出本股唯一可放行的买点 —— 盈亏比最高者
    // 依据: 回测显示买点3 盈亏比 1:3.8 最高, 同股同时成立时应优先给高盈亏比的那个
    var pickIdx = -1, pickRr = -1;
    for (var j = 0; j < blist.length; j++) {
      var bj = blist[j];
      var gj = gates[j];
      if (gj.blocked || !(gj.shares > 0)) continue;
      if (!bj.enabled || bj.acct_disabled) continue;
      /* [V05-REPLACE] v05 不设盈亏比门槛, 这里只按盈亏比排序取最优, 不淘汰 */
      var rr = bj.rr || 0;
      if (rr > pickRr) { pickRr = rr; pickIdx = j; }
    }
    /* [PLAN-A] 同股多档不再排他清零: 只标注额度优先级, 各档可独立执行 */
    if (pickIdx >= 0) gates[pickIdx].best = true;

    // 第三轮: 回填(方案A: 只标注, 不清零)
    for (var k = 0; k < blist.length; k++) {
      var bk = blist[k];
      var gk = gates[k];
      gk.best = (k === pickIdx);
      if (k !== pickIdx && !gk.blocked && gk.shares > 0 && pickIdx >= 0) {
        gk.note = "本股额度优先给 " + (blist[pickIdx].name || "自选档位") + "(盈亏比 1:" + pickRr + "), 同一时间只持一个仓位; 本档也可独立单笔执行";
      }
      if (!gk.reason) {
        if (!bk.enabled) {
          gk.shares = 0; gk.blocked = true;
          /* [FIX-ENREASON] 优先用 scan_buys 给出的真实原因(如止损距离超限/买价低于止损/资金不足),
             只有它为空时才退回笼统话术。原因不等于规则: 该档照样 0 股、照样不可下单。 */
          gk.reason = (bk.enReason && String(bk.enReason).length) ? String(bk.enReason) : "该买点本轮不成立(方向/次级折返/未激活)";
        }
      }
      if (gk.best && !gk.blocked && gk.shares > 0) {
        gk.note = "本股额度优先给本档(盈亏比 1:" + pickRr + ")";
      }
      bk.shares = gk.shares;
      bk.acct_reason = gk.reason;
      bk.acct_note = gk.note || "";
      bk.acct_best = !!gk.best;
      bk.expo_before = gk.expo_before;
      bk.expo_after = gk.expo_after;
      rows.push({ no: bk.no, name: bk.name, shares: gk.shares, blocked: gk.blocked, reason: gk.reason, rr: bk.rr, note: gk.note || "", best: !!gk.best });
    }
    return rows;
  }

  return {
    MAX_PER_STOCK: MAX_PER_STOCK,
    MAX_TOTAL_EXPO: MAX_TOTAL_EXPO,
    summarize: summarize,
    gate: gate,
    applyToBuys: applyToBuys,
    buyRank: buyRank
  };
})();
if (typeof module !== "undefined" && module.exports) module.exports.ACCT = ACCT;
// ===== 账本持久化层 v1 =====
// 设计原则:
//   1. 只认用户手填的持仓参数, 不自动记账(提醒不等于真买了)
//   2. 读写失败一律降级为"空账本", 绝不因为IO问题让看盘崩掉
//   3. 数据结构极简: {v:1, total:总资金, positions:[{code,entry,shares,stop,ts}]}
var LEDGER = (function () {
  var FN = 'acct_ledger.json';
  function empty(total) { return { v: 1, total: total && total > 0 ? total : 0, positions: [] }; }

  function normTotal(L, fallback) {
    if (!L || typeof L !== 'object') return fallback && fallback > 0 ? fallback : 0;
    var t = parseFloat(L.total);
    if (!t || isNaN(t) || t <= 0) return fallback && fallback > 0 ? fallback : 0;
    return t;
  }

  // 清洗持仓数组: 丢弃无效项, 统一类型
  function cleanPositions(arr) {
    var out = [];
    if (!arr || !arr.length) return out;
    for (var i = 0; i < arr.length; i++) {
      var p = arr[i];
      if (!p) continue;
      var code = p.code ? String(p.code) : '';
      var sh = parseInt(p.shares, 10);
      var en = parseFloat(p.entry);
      if (!code || !sh || sh <= 0) continue;
      var st = parseFloat(p.stop);
      out.push({ code: code, entry: en > 0 ? en : 0, shares: sh, stop: st > 0 ? st : null, ts: p.ts || '' });
    }
    return out;
  }

  // IO 适配: 传入 fm(FileManager) 与 baseDir; 任何异常都降级
  function load(fm, baseDir, fallbackTotal) {
    try {
      if (!fm) return empty(fallbackTotal);
      var fp = fm.joinPath(baseDir, FN);
      /* [FIX-EXISTS-7] 去掉 fileExists 前置拦截, 直接读 */
      var txt = fm.readString(fp);
      var L = JSON.parse(txt);
      if (!L || typeof L !== 'object') return empty(fallbackTotal);
      return { v: 1, total: normTotal(L, fallbackTotal), positions: cleanPositions(L.positions) };
    } catch (e) {
      return empty(fallbackTotal);
    }
  }

  function save(fm, baseDir, L) {
    try {
      if (!fm || !L) return false;
      var fp = fm.joinPath(baseDir, FN);
      var payload = { v: 1, total: normTotal(L, 0), positions: cleanPositions(L.positions) };
      fm.writeString(fp, JSON.stringify(payload));
      return true;
    } catch (e) {
      return false;
    }
  }

  // 用本次手填的持仓参数更新账本: 该股已有则覆盖, 没有则新增
  // hold = {cost, shares, stop} 或 null; shares<=0 视为"清仓该股"
  function upsert(positions, code, hold, ts) {
    var list = cleanPositions(positions).filter(function (p) { return String(p.code) !== String(code); });
    if (hold && hold.shares && hold.shares > 0 && hold.cost && hold.cost > 0) {
      list.push({ code: String(code), entry: hold.cost, shares: hold.shares,
                  stop: hold.stop && hold.stop > 0 ? hold.stop : null, ts: ts || '' });
    }
    return list;
  }

  // 当前真实现金 = 总资金 - 所有持仓成本市值
  function cashOf(L) {
    var t = normTotal(L, 0);
    var used = 0;
    var list = L && L.positions ? L.positions : [];
    for (var i = 0; i < list.length; i++) {
      var p = list[i];
      if (!p || !p.shares) continue;
      used += (p.entry || 0) * p.shares;
    }
    var c = t - used;
    return c > 0 ? Math.round(c * 100) / 100 : 0;
  }

  return { FN: FN, empty: empty, load: load, save: save, upsert: upsert, cashOf: cashOf, cleanPositions: cleanPositions };
})();
if (typeof module !== "undefined" && module.exports) module.exports.LEDGER = LEDGER;
// ===== 账户层结束 =====

/* ===== 启运 L1/L2 规则内核（A2 内联，来源 qy_L1.js / qy_L2.js）===== */
/* 第一层：纯算术，入口 QY_L1.compute(bars,opts) → L1 */
function r2(x){return x==null||!isFinite(x)?null:Math.round(x*100)/100;}
function r3(x){return x==null||!isFinite(x)?null:Math.round(x*1000)/1000;}
function r4(x){return x==null||!isFinite(x)?null:Math.round(x*10000)/10000;}
function sum(a){var s=0;for(var i=0;i<a.length;i++)s+=a[i];return s;}
function l1avg(a,n){if(!a||!a.length)return null;var k=Math.min(n||a.length,a.length);return sum(a.slice(a.length-k))/k;}
function ma(closes,n){if(!closes||closes.length<n)return null;return sum(closes.slice(closes.length-n))/n;}
function slope(vals,n){if(!vals||vals.length<n||n<2)return null;var a=vals.slice(vals.length-n);var mx=(n-1)/2,my=sum(a)/n;var num=0,den=0;for(var i=0;i<n;i++){num+=(i-mx)*(a[i]-my);den+=(i-mx)*(i-mx);}return den===0?null:num/den;}
function posIn(v,lo,hi){if(v==null||lo==null||hi==null||hi<=lo)return null;return (v-lo)/(hi-lo);}
function maxOf(a){var m=null,idx=-1;for(var i=0;i<a.length;i++){if(a[i]==null)continue;if(m===null||a[i]>m){m=a[i];idx=i;}}return {v:m,i:idx};}
function minOf(a){var m=null,idx=-1;for(var i=0;i<a.length;i++){if(a[i]==null)continue;if(m===null||a[i]<m){m=a[i];idx=i;}}return {v:m,i:idx};}

function barAnatomy(b){
  if(!b)return null;
  var o=b.o,h=b.h,l=b.l,c=b.c;
  if(o==null||h==null||l==null||c==null)return null;
  var rng=h-l; var body=Math.abs(c-o);
  var upper=h-Math.max(c,o); var lower=Math.min(c,o)-l;
  return {
    rng:r2(rng), body:r2(body), upper:r2(upper), lower:r2(lower),
    bodyPct: rng>0?r4(body/rng):null,
    upperPct: rng>0?r4(upper/rng):null,
    lowerPct: rng>0?r4(lower/rng):null,
    upperOverBody: body>0?r2(upper/body):null,
    lowerOverBody: body>0?r2(lower/body):null,
    closePos: rng>0?r4((c-l)/rng):null,
    isUp: c>o, isFlat: c===o,
    chgPct: b.pc?r2((c-b.pc)/b.pc*100):null,
    lowerZero: lower===0, upperZero: upper===0
  };
}

function compute(bars,opts){
  opts=opts||{};
  if(!bars||bars.length<5)return {ok:false,err:'K线不足5根'};
  var n=bars.length;
  var closes=bars.map(function(b){return b.c;});
  var highs=bars.map(function(b){return b.h;});
  var lows=bars.map(function(b){return b.l;});
  var vols=bars.map(function(b){return b.v;});
  var last=bars[n-1], prev=bars[n-2], price=last.c;
  var L1={ok:true,asOf:last.d||null,price:r2(price),count:n};
  L1.cur=barAnatomy(last);
  L1.prev=barAnatomy(prev);
  var maSet={};var MAs=[5,10,20,30,60,120,250];
  for(var mi=0;mi<MAs.length;mi++){
    var pp=MAs[mi]; maSet["ma"+pp]=r2(ma(closes,pp));
    if(closes.length>=pp+5){
      var series=[];
      for(var ii=closes.length-5;ii<=closes.length;ii++){
        var seg=closes.slice(0,ii);
        if(seg.length>=pp)series.push(sum(seg.slice(seg.length-pp))/pp);
      }
      maSet["ma"+pp+"_slope5"]=(series.length>=2)?r3(slope(series,series.length)):null;
    } else { maSet["ma"+pp+"_slope5"]=null; }
  }
  L1.ma=maSet;
  function rangeStat(bs,kk){
    var k=Math.min(kk,bs.length);
    var seg=bs.slice(bs.length-k);
    var hi=maxOf(seg.map(function(x){return x.h;}));
    var lo=minOf(seg.map(function(x){return x.l;}));
    return {
      n:k, high:r2(hi.v), highIdx:hi.i, low:r2(lo.v), lowIdx:lo.i,
      dropFromHigh: hi.v>0?r2((price-hi.v)/hi.v*100):null,
      riseFromLow: lo.v>0?r2((price-lo.v)/lo.v*100):null,
      posPct: posIn(price,lo.v,hi.v),
      rangePct: lo.v>0?r2((hi.v-lo.v)/lo.v*100):null
    };
  }
  L1.range={d5:rangeStat(bars,5),d10:rangeStat(bars,10),d20:rangeStat(bars,20),d60:rangeStat(bars,60),d120:rangeStat(bars,120),d250:rangeStat(bars,250)};
  var volNow=vols[n-1];
  var vAvg5=l1avg(vols.slice(0,n-1),5);
  var vAvg10=l1avg(vols.slice(0,n-1),10);
  var vAvg20=l1avg(vols.slice(0,n-1),20);
  L1.vol={
    now:volNow,
    ma5:vAvg5==null?null:Math.round(vAvg5),
    ma10:vAvg10==null?null:Math.round(vAvg10),
    ma20:vAvg20==null?null:Math.round(vAvg20),
    ratio5:vAvg5?r2(volNow/vAvg5):null,
    ratio10:vAvg10?r2(volNow/vAvg10):null,
    ratio20:vAvg20?r2(volNow/vAvg20):null,
    ratio52:(vAvg5&&vAvg20)?r2(vAvg5/vAvg20):null,
    turnover:(function(){if(opts.turnover!=null)return r2(opts.turnover);if(opts.flowShares){var fs2=Number(opts.flowShares);if(fs2>0){var tv=(volNow*100)/(fs2*10000)*100;return r2(tv);}}return null;})(),
    flowShares:opts.flowShares==null?null:opts.flowShares,
    volPos20:(function(){
      var seg=vols.slice(Math.max(0,n-20));
      var sorted=seg.slice().sort(function(a,b){return a-b;});
      var rank=0;for(var z=0;z<sorted.length;z++)if(sorted[z]<=volNow)rank++;
      return r4(rank/sorted.length);
    })()
  };
  var trs=[];
  for(var ti=1;ti<n;ti++){
    var hh=bars[ti].h, ll=bars[ti].l, pc=bars[ti-1].c;
    trs.push(Math.max(hh-ll,Math.abs(hh-pc),Math.abs(ll-pc)));
  }
  var atr14=l1avg(trs,14), atr20=l1avg(trs,20);
  var rngPcts=[];
  for(var rj=Math.max(0,n-20);rj<n;rj++){
    if(bars[rj].h>0 && bars[rj].l>=0 && bars[rj].l<bars[rj].h) rngPcts.push((bars[rj].h-bars[rj].l)/bars[rj].h*100);
  }
  L1.vola={
    atr14:r3(atr14), atr20:r3(atr20),
    atrPct:(atr20&&price)?r2(atr20/price*100):null,
    ampNow:(last.h>0)?r2((last.h-last.l)/last.h*100):null,
    ampAvg5:(function(){var s=[],k=Math.min(5,n);for(var i=n-k;i<n;i++){if(bars[i].h>0)s.push((bars[i].h-bars[i].l)/bars[i].h*100);}return s.length?r2(sum(s)/s.length):null;})(),
    ampAvg20:rngPcts.length?r2(sum(rngPcts)/rngPcts.length):null
  };
  if(L1.vola.ampNow!=null && L1.vola.ampAvg20) L1.vola.ampRatio=r2(L1.vola.ampNow/L1.vola.ampAvg20);
  else L1.vola.ampRatio=null;
  L1.openGap=(function(){
    if(n<2)return null;
    var cu=bars[n-1],pv=bars[n-2];
    if(!pv.c||!cu.o)return null;
    var g=cu.o-pv.c;
    return {dir:g>0?"up":(g<0?"down":"flat"),size:r2(Math.abs(g)),sizeOverAtr:atr20?r2(Math.abs(g)/atr20):null,pct:r2(g/pv.c*100),prevClose:r2(pv.c),open:r2(cu.o)};
  })();
  L1.gap=null;
  (function(){
    var atrV=atr20||0;
    for(var gi=n-1;gi>=Math.max(1,n-20);gi--){
      var cu=bars[gi], pv=bars[gi-1];
      if(cu.l>pv.h){
        var sz=cu.l-pv.h; var filled=false;
        for(var kj=gi+1;kj<n;kj++) if(bars[kj].l<=pv.h){filled=true;break;}
        L1.gap={kind:"up",top:r2(cu.l),bot:r2(pv.h),size:r2(sz),sizeOverAtr:atrV?r2(sz/atrV):null,filled:filled,daysAgo:n-1-gi,date:cu.d||null};
        return;
      }
      if(cu.h<pv.l){
        var sz2=pv.l-cu.h; var filled2=false;
        for(var k2=gi+1;k2<n;k2++) if(bars[k2].h>=pv.l){filled2=true;break;}
        L1.gap={kind:"down",top:r2(pv.l),bot:r2(cu.h),size:r2(sz2),sizeOverAtr:atrV?r2(sz2/atrV):null,filled:filled2,daysAgo:n-1-gi,date:cu.d||null};
        return;
      }
    }
  })();
  L1.streak=(function(){var up=0,down=0,i=n-1;while(i>0){if(bars[i].c>bars[i-1].c){if(down>0)break;up++;}else if(bars[i].c<bars[i-1].c){if(up>0)break;down++;}else break;i--;}return {up:up,down:down};})();
  L1.chg={today:L1.cur?L1.cur.chgPct:null,maxUp20:null,maxDown20:null};
  (function(){
    function sumN(k){var s=0,cnt=0;for(var i=Math.max(1,n-k);i<n;i++){if(bars[i-1].c){s+=(bars[i].c-bars[i-1].c)/bars[i-1].c*100;cnt++;}}return cnt?r2(s):null;}
    L1.chg.sum5=sumN(5); L1.chg.sum10=sumN(10); L1.chg.sum20=sumN(20);
    var chgs=[];for(var i2=Math.max(1,n-20);i2<n;i2++){if(bars[i2-1].c)chgs.push((bars[i2].c-bars[i2-1].c)/bars[i2-1].c*100);}
    if(chgs.length){L1.chg.maxUp20=r2(Math.max.apply(null,chgs));L1.chg.maxDown20=r2(Math.min.apply(null,chgs));}
  })();
  L1.zone=(function(){
    var seg=bars.slice(Math.max(0,n-20));
    if(seg.length<5)return null;
    var hi=-Infinity,lo=Infinity;
    for(var i=0;i<seg.length;i++){if(seg[i].h>hi)hi=seg[i].h;if(seg[i].l<lo)lo=seg[i].l;}
    if(!(hi>lo))return null;
    var bins=10,bucket=[];for(var b=0;b<bins;b++)bucket.push(0);
    var step=(hi-lo)/bins;
    for(var i2=0;i2<seg.length;i2++){
      var mid=(seg[i2].h+seg[i2].l+seg[i2].c)/3;
      var bi=Math.floor((mid-lo)/step);
      if(bi<0)bi=0;if(bi>=bins)bi=bins-1;
      bucket[bi]+=seg[i2].v;
    }
    var bestI=0,bestV=-1,totV=0;
    for(var b2=0;b2<bins;b2++){totV+=bucket[b2];if(bucket[b2]>bestV){bestV=bucket[b2];bestI=b2;}}
    var zTop=lo+step*(bestI+1), zBot=lo+step*bestI;
    return {top:r2(zTop),bot:r2(zBot),widthPct:r2(step/price*100),shareOfVol:totV?r4(bestV/totV):null,priceAbove:price>zTop,priceBelow:price<zBot};
  })();
  (function(){
    var m5=maSet["ma5"],m10=maSet["ma10"],m20=maSet["ma20"],m60=maSet["ma60"];
    if(m5==null||m10==null||m20==null){L1.maOrder=null;return;}
    var arr;
    if(m5>m10&&m10>m20)arr="bull";
    else if(m5<m10&&m10<m20)arr="bear";
    else arr="mix";
    L1.maOrder={order:arr,priceVsMa20:m20?r2((price-m20)/m20*100):null,priceVsMa60:m60?r2((price-m60)/m60*100):null,ma20VsMa60:(m20&&m60)?r2((m20-m60)/m60*100):null};
  })();
  return L1;
}

var QY_L1 = {compute:compute,barAnatomy:barAnatomy,version:"L1.0"};

/* 第二层：类型判定 + 结论 + 人话，入口 QY_L2.run(L1) → L2 */
function num(v){ return (typeof v==="number" && isFinite(v)) ? v : null; }
function pick(o,k){ return (o && typeof o==="object" && k in o) ? o[k] : null; }

/* [TAG3-COLOR] 三段状态分轴上色 pos/vol/form, 只用于显示 */
function _stcPos(k){ if(k==="low") return "ok"; if(k==="mid") return "near"; if(k==="high") return "bad"; return "mute"; }
function _stcVol(k){ if(k==="normal") return "ok"; if(k==="heavy") return "near"; if(k==="thin") return "bad"; return "mute"; }
function _stcForm(k){ if(k==="strong") return "ok"; if(k==="flat") return "near"; if(k==="spike"||k==="weak") return "bad"; return "mute"; }
function _qyTag3(c){
  /* [TAG-ONE] C 方案: 只输出一个最该注意的段, 优先级 形态 > 量能 > 位置 */
  if(!c) return null;
  var p=c.pos, v=c.vol, f=c.form;
  var fk=(f && f.key)?String(f.key):"";
  if(fk==="spike"||fk==="weak") return [{ t: String((f&&f.label)||fk), c: _stcForm(fk) }];
  var vk=(v && v.key)?String(v.key):"";
  if(vk==="heavy"||vk==="thin") return [{ t: String((v&&v.label)||vk), c: _stcVol(vk) }];
  var pk=(p && p.key)?String(p.key):"";
  if(pk==="high"||pk==="low") return [{ t: String((p&&p.label)||pk), c: _stcPos(pk) }];
  /* 三轴全无法识别 -> 不伪装成正常, 交回 stateTxt */
  if(pk!=="mid" && vk!=="normal" && fk!=="strong" && fk!=="flat") return null;
  return [{ t: "正常", c: "ok" }];
}
function _qyTag3Html(st){
  /* [TAG-ONE] 只渲染 _qyTag3 给出的那一个段; 无数据时回退 stateTxt */
  var a = (st && st.tag3) ? st.tag3 : null;
  if(!a || !a.length) return esc((st && (st.stateTxt || st.state)) || "--");
  var h = "";
  for(var i=0;i<a.length;i++){
    h += "<span class='" + (a[i].c || "mute") + "'>" + esc(a[i].t) + "</span>";
    if(i < a.length-1) h += " ";
  }
  return h;
}
/* ---------- 轴一：位置（二维九宫格：d60 分位定档 low/mid/high，ma20/ma60 趋势定行 bull/flat/bear，格值出强度；d250 仅参考） ---------- */
function axisPos(L1){
  var r60 = L1.range && L1.range.d60;
  var posRaw = num(pick(r60,'posPct'));
  var r250 = L1.range && L1.range.d250;
  var q250 = num(pick(r250,'posPct'));
  var mset = L1.ma || {};
  var m20 = num(mset.ma20), m60 = num(mset.ma60);
  var trend = (m20!=null && m60!=null && m60>0) ? (m20-m60)/m60 : null;
  var tKey = 'flat'; var tName = '走平';
  if(trend!=null){
    if(trend > 0.03){ tKey='bull'; tName='多头'; }
    else if(trend < -0.03){ tKey='bear'; tName='空头'; }
  }
  if(posRaw==null) return {key:'unknown', label:'位置未知', posRaw:null, adj:0, pos:null,
    trend:trend, trendKey:tKey, trendName:tName, cell:'--', q250:q250, q60:null};
  var col = posRaw < 1/3 ? 0 : (posRaw > 2/3 ? 2 : 1);
  var BASE = { bull:[0.50,0.62,0.80], flat:[0.35,0.48,0.72], bear:[0.22,0.38,0.60] };
  var row = BASE[tKey] || BASE.flat;
  var lo = col===0 ? 0 : (col===1 ? 1/3 : 2/3);
  var hi = col===0 ? 1/3 : (col===1 ? 2/3 : 1);
  var dev = (hi>lo) ? ((posRaw-lo)/(hi-lo) - 0.5) : 0;
  var pos = row[col] + dev*0.12;
  if(pos<0)pos=0; if(pos>1)pos=1;
  var key,label;
  if(posRaw < 1/3){ key='low'; label='低位'; }
  else if(posRaw > 2/3){ key='high'; label='高位'; }
  else { key='mid'; label='中位'; }
  var cell = tName + (col===0?'低':(col===1?'中':'高'));
  return {key:key, label:label, posRaw:posRaw, pos:pos, adj:pos-posRaw, trend:trend,
          trendKey:tKey, trendName:tName, cell:cell, q250:q250, q60:posRaw,
          dropFromHigh:num(pick(r250,'dropFromHigh')), riseFromLow:num(pick(r250,'riseFromLow'))};
}
function axisVol(L1){
  var v = L1.vol || {};
  var r20 = num(v.ratio20), r5 = num(v.ratio5);
  var pos20 = num(v.volPos20), turnover = num(v.turnover);
  if(r20==null) return {key:'unknown', label:'量能未知', ratio20:null, turnover:turnover};
  var key,label;
  if(r20 > 1.5){ key='heavy'; label='放量'; }
  else if(r20 < 0.7){ key='thin'; label='缩量'; }
  else { key='normal'; label='平量'; }
  return {key:key, label:label, ratio20:r20, ratio5:r5, volPos20:pos20, turnover:turnover};
}

/* ---------- 轴三：形态 ---------- */
function axisForm(L1){
  var c = L1.cur || {};
  var uob = num(c.upperOverBody), closePos = num(c.closePos);
  if(closePos==null) return {key:'unknown', label:'形态未知', upperOverBody:null, closePos:null};
  var key,label;
  if(uob!=null && uob >= 1.5 && closePos < 0.45){ key='spike'; label='冲高回落'; }
  else if(closePos >= 0.70){ key='strong'; label='收在高位'; }
  else if(closePos <= 0.30){ key='weak'; label='收在低位'; }
  else { key='flat'; label='走平'; }
  return {key:key, label:label, upperOverBody:uob, closePos:closePos,
          isUp:(c.isUp===true), chgPct:num(c.chgPct),
          lowerZero:(c.lowerZero===true), upperZero:(c.upperZero===true)};
}

/* ---------- 背景：均线 ---------- */
function axisTrend(L1){
  var o = L1.maOrder || {};
  var order = o.order || 'unknown';
  var vs20 = num(o.priceVsMa20), vs60 = num(o.priceVsMa60);
  var map = {bull:'多头排列', bear:'空头排列', mix:'均线纠缠', unknown:'均线未知'};
  return {key:order, label:map[order]||'均线未知', priceVsMa20:vs20, priceVsMa60:vs60};
}

/* ---------- 背景：波动 ---------- */
function axisVola(L1){
  var v = L1.vola || {};
  var amp = num(v.ampRatio), atrPct = num(v.atrPct);
  var key,label;
  if(amp==null){ key='unknown'; label='波动未知'; }
  else if(amp > 1.5){ key='expand'; label='波动放大'; }
  else if(amp < 0.8){ key='shrink'; label='波动收窄'; }
  else { key='normal'; label='波动正常'; }
  return {key:key, label:label, ampNow:num(v.ampNow), ampAvg20:num(v.ampAvg20), ampRatio:amp, atrPct:atrPct};
}

/* ---------- 背景：密集区 ---------- */
function axisZone(L1){
  var z = L1.zone;
  if(!z) return {key:'none', label:'无密集区', top:null, bot:null, shareOfVol:null};
  var above = z.priceAbove===true, below = z.priceBelow===true;
  return {key: above?'above':(below?'below':'inside'),
          label: above?'密集区在上方':(below?'密集区在下方':'现价位于密集区内'),
          top:num(z.top), bot:num(z.bot), shareOfVol:num(z.shareOfVol)};
}
/* ---------- 类型表：3x3x4 共 36 格 ---------- */
/* 每格给：结论档位 + 唯一理由 + 失效条件。不给买卖指令。*/
var TABLE = {
  'low|heavy|spike': {grade:'观察', tag:'低位放量冲高回落',
    reason:'价格在250日区间下部，今日放量但收盘被压回中部，说明上方有实盘抛压，放量的量没被承接',
    fail:'若次日缩量不破今日实体中部，抛压为洗盘；若放量跌破今日最低，属有效转弱'},
  'low|heavy|strong': {grade:'可关注', tag:'低位放量收在高位',
    reason:'低位放量且收盘顶在当日高位，属放量被承接，是低位放量里质量最好的一种',
    fail:'若次日高开回落到今日实体下半部，为一日游；若量能立刻缩到平量以下，承接不成立'},
  'low|heavy|weak': {grade:'观察', tag:'低位放量收在低位',
    reason:'放量却收在低位，量能方向与价格不一致，多为卖压主动出货',
    fail:'若次日缩量止跌并收回今日实体，属恐慌盘；再见放量阴线则确认出货'},
  'low|heavy|flat': {grade:'观察', tag:'低位放量走平',
    reason:'放量但价格没动，多空在同一区间大量换手，方向未定',
    fail:'若后续缩量守住今日区间，属换手完成；放量向下破区间下沿则方向明确'},
  'low|normal|spike': {grade:'回避', tag:'低位平量冲高回落',
    reason:'上冲无量、回落也无量能承接，属无人参与的试探',
    fail:'出现放量收复今日上影，才需重新评估'},
  'low|normal|strong': {grade:'观察', tag:'低位平量收在高位',
    reason:'低位收强但量没起来，属无人接盘的上涨，持续性不可信',
    fail:'若次日补量继续上攻，可升级关注；若量持续平着走，多为反弹到位'},
  'low|normal|weak': {grade:'回避', tag:'低位平量收在低位',
    reason:'无量阴跌，既无承接也无恐慌，属典型的无人管状态',
    fail:'出现明显放量（量比20日大于1.5）改变量能结构，才需重新评估'},
  'low|normal|flat': {grade:'观察', tag:'低位平量走平',
    reason:'低位横盘无量，属底部整理还是下跌中继，单日无法区分',
    fail:'看区间突破方向；无量横盘本身不构成任何结论'},
  'low|thin|spike': {grade:'回避', tag:'低位缩量冲高回落',
    reason:'缩量上冲被打回，上方套牢盘轻压即落，属弱势特征',
    fail:'放量收复今日上影才需重新评估'},
  'low|thin|strong': {grade:'观察', tag:'低位缩量收在高位',
    reason:'缩量收强，抛压极小，但也可能只是没人卖而非有人买',
    fail:'次日若不能放量跟进，多为无量反抽'},
  'low|thin|weak': {grade:'回避', tag:'低位缩量收在低位',
    reason:'缩量阴跌，卖压不大但买盘更小，价格靠无人交易往下滑',
    fail:'出现放量长下影或放量收阳，说明有人开始接'},
  'low|thin|flat': {grade:'观察', tag:'低位缩量走平',
    reason:'缩量横盘，属卖压衰竭的常见形态，但衰竭不等于启动',
    fail:'需等第一根放量阳线确认；此前任何判断都是猜'},
  'mid|heavy|spike': {grade:'回避', tag:'中位放量冲高回落',
    reason:'位置不高不低，放量上冲被打回，属放量派发，风险大于低位同类形态',
    fail:'若次日缩量守住今日实体上部，为换手；跌破今日实体下沿则确认派发'},
  'mid|heavy|strong': {grade:'观察', tag:'中位放量收在高位',
    reason:'放量收强是好事，但位置在中位，向上要面对上方密集区，空间需先算清',
    fail:'若上方密集区占比大且距离近，追进即接盘'},
  'mid|heavy|weak': {grade:'回避', tag:'中位放量收在低位',
    reason:'中位放量收低，属明确的出货特征',
    fail:'除非次日放量反包今日实体，否则不改变判断'},
  'mid|heavy|flat': {grade:'观察', tag:'中位放量走平',
    reason:'中位大量换手而价格不动，多空分歧最大，方向由后续第一根放量K线决定',
    fail:'向上放量破上沿看多，向下放量破下沿看空'},
  'mid|normal|spike': {grade:'回避', tag:'中位平量冲高回落',
    reason:'无量上冲被打回，上方压力真实存在且无人愿接',
    fail:'放量站上今日最高才需重新评估'},
  'mid|normal|strong': {grade:'观察', tag:'中位平量收在高位',
    reason:'形态不错但量能不配合，属可以看不可以追的状态',
    fail:'次日补量突破前高，才升级'},
  'mid|normal|weak': {grade:'回避', tag:'中位平量收在低位',
    reason:'无量走弱，反弹结束的常见收尾形态',
    fail:'放量收复今日实体，才重新评估'},
  'mid|normal|flat': {grade:'观察', tag:'中位平量走平',
    reason:'中位横盘，方向未定，无操作价值',
    fail:'突破区间任一侧且带量，才有结论'},
  'mid|thin|spike': {grade:'回避', tag:'中位缩量冲高回落',
    reason:'缩量上冲被打回，属无量反弹遇阻',
    fail:'放量突破今日最高，才重新评估'},
  'mid|thin|strong': {grade:'观察', tag:'中位缩量收在高位',
    reason:'缩量收强，卖压消失但不能当买盘出现',
    fail:'无量上行到密集区下沿，多半受阻'},
  'mid|thin|weak': {grade:'回避', tag:'中位缩量收在低位',
    reason:'缩量阴跌，承接不足',
    fail:'放量止跌才重新评估'},
  'mid|thin|flat': {grade:'观察', tag:'中位缩量走平',
    reason:'缩量整理，等待方向',
    fail:'看突破方向'},
  'high|heavy|spike': {grade:'回避', tag:'高位放量冲高回落',
    reason:'高位放量上冲被打回，是最典型的派发形态，风险最高的一种组合',
    fail:'此形态本身即为失效条件成立，不需再等确认'},
  'high|heavy|strong': {grade:'回避', tag:'高位放量收在高位',
    reason:'高位放量收强，看似最强，但高位放量多为主力借强势派发，量越大越危险',
    fail:'若次日缩量整理不破今日实体中部，属换手；放量阴线则确认派发'},
  'high|heavy|weak': {grade:'回避', tag:'高位放量收在低位',
    reason:'高位放量收低，出货已在进行',
    fail:'—'},
  'high|heavy|flat': {grade:'回避', tag:'高位放量走平',
    reason:'高位巨量换手而价不动，属顶部换手的典型特征',
    fail:'—'},
  'high|normal|spike': {grade:'回避', tag:'高位平量冲高回落',
    reason:'高位上冲遇阻，量能已不如前，上攻动能衰竭',
    fail:'放量突破今日最高才重新评估'},
  'high|normal|strong': {grade:'回避', tag:'高位平量收在高位',
    reason:'高位缩量收强，属无量新高，随时可回落',
    fail:'—'},
  'high|normal|weak': {grade:'回避', tag:'高位平量收在低位',
    reason:'高位无量走弱，属上涨动能耗尽',
    fail:'—'},
  'high|normal|flat': {grade:'回避', tag:'高位平量走平',
    reason:'高位横盘，方向偏下',
    fail:'—'},
  'high|thin|spike': {grade:'回避', tag:'高位缩量冲高回落',
    reason:'高位缩量上冲被打回，买盘枯竭',
    fail:'—'},
  'high|thin|strong': {grade:'回避', tag:'高位缩量收在高位',
    reason:'高位缩量收强，量价背离最严重的一种',
    fail:'—'},
  'high|thin|weak': {grade:'回避', tag:'高位缩量收在低位',
    reason:'高位缩量阴跌，无人接盘的下跌开始',
    fail:'—'},
  'high|thin|flat': {grade:'回避', tag:'高位缩量走平',
    reason:'高位缩量横盘，属顶部滞涨',
    fail:'—'}
};

var FALLBACK = {grade:'数据不足', tag:'未归类', reason:'该组合未在类型表内，或关键数据缺失，不做判断', fail:'—'};

/* ===== 第三部分：主入口 ===== */

function classify(L1){
  var pos = axisPos(L1);
  var vl = axisVol(L1);
  var fm = axisForm(L1);
  var key = pos.key + "|" + vl.key + "|" + fm.key;
  var hit = TABLE[key];
  var ok = !!hit;
  if (!ok) { hit = FALLBACK; }
  return { key: key, ok: ok, pos: pos, vol: vl, form: fm, grade: hit.grade, tag: hit.tag, reason: hit.reason, fail: hit.fail };
}

function conclude(c){
  var action = "不做判断";
  var why = "分类器未命中，数据不足";
  var next = "补足数据后重跑第一层";
  if (c.ok) {
    if (c.grade === "可关注") {
      action = "可进入备选";
      why = "三轴同时到位：位置在低位、量能明显放大、今日收盘站住，属有意义的位置异动";
      next = "等买点结构成立再谈仓位，买点在下一层";
    } else if (c.grade === "观察") {
      action = "放入观察";
      why = c.reason;
      next = "不建仓；等失效条件被否定，或量价结构改变后重跑第一层再看";
    } else {
      action = "不做";
      why = c.reason;
      next = "本轮跳过，不占位";
    }
  }
  return { action: action, reason: why, next: next };
}

function render(L1, L2){
  var c = L2.cls;
  var out = [];
  out.push("【第二层 · 类型判定】 " + fmt(L1.asOf, 0) + " 现价 " + fmt(L1.price, 2));
  out.push("");
  out.push("一、三轴定位");
  out.push("  位置：" + c.pos.label + "（60日分位 " + pct(c.pos.q60, 1) + "，250日分位 " + pct(c.pos.q250, 1) + "，格子 " + (c.pos.cell || "--") + "）");
  out.push("  量能：" + c.vol.label + "（量比20日 " + fmt(c.vol.ratio20, 2) + "，5日 " + fmt(c.vol.ratio5, 2) + "，20日量分位 " + pct(c.vol.volPos20, 0) + "）");
  out.push("  形态：" + c.form.label + "（上影/实体 " + fmt(c.form.upperOverBody, 2) + "，收盘位置 " + pct(c.form.closePos, 1) + "）");
  out.push("");
  out.push("二、类型");
  out.push("  " + c.tag + "（" + c.key + "） · " + c.grade);
  out.push("  理由：" + c.reason);
  out.push("  失效：" + c.fail);
  return out;
}

function renderTail(L1, L2, out){
  var c = L2.cls; var k = L2.conc;
  out.push("三、背景");
  out.push("  均线：" + c.trend.label + "（对MA20 " + fmt(c.trend.priceVsMa20, 2) + "%，对MA60 " + fmt(c.trend.priceVsMa60, 2) + "%）");
  out.push("  波动：" + c.vola.label + "（今日振幅 " + fmt(c.vola.ampNow, 2) + "%，20日均幅 " + fmt(c.vola.ampAvg20, 2) + "%，倍数 " + fmt(c.vola.ampRatio, 2) + "）");
  out.push("  密集区：" + c.zone.label + "（" + fmt(c.zone.bot, 2) + "~" + fmt(c.zone.top, 2) + "，占量 " + pct(c.zone.shareOfVol, 1) + "）");
  out.push("");
  out.push("四、结论");
  out.push("  动作：" + k.action);
  out.push("  理由：" + k.reason);
  out.push("  改判：" + k.next);
  out.push("");
  out.push("五、前提");
  out.push("  只读第一层数据，不含买点与股数；买点在下一层。");
  if (!L2.ok){
    out.push("");
    out.push("注：本次关键字段有缺失，判定为数据不足，不作为任何动作依据。");
  }
  return out;
}

function fmt(v, d){
  if (v === null || v === undefined || v !== v) return "";
  if (typeof v === "string") return v;
  var n = Number(v);
  if (!isFinite(n)) return String(v);
  return n.toFixed(d);
}

function pct(v, d){
  if (v === null || v === undefined || v !== v) return "";
  return (Number(v) * 100).toFixed(d) + "%";
}

function renderText(L1, L2){
  var out = render(L1, L2);
  renderTail(L1, L2, out);
  return out.join(String.fromCharCode(10));
}

function run(L1){
  var cls = classify(L1);
  cls.trend = axisTrend(L1);
  cls.vola = axisVola(L1);
  cls.zone = axisZone(L1);
  var conc = conclude(cls);
  var L2 = { asOf: L1.asOf, price: L1.price, cls: cls, conc: conc,
    key: cls.key, grade: cls.grade, tag: cls.tag, ok: cls.ok };
  L2.text = renderText(L1, L2);
  return L2;
}

var api = { classify: classify, conclude: conclude, render: renderText, run: run, TABLE: TABLE, FORMULA: "pos|vol|form" };
var QY_L2 = api;

/* ===== 启运规则内核 END ===== */

// 账户层源码文本(供 buildCalcSource 注入 WebView, ACCT 是对象没有 toString 源码的能力)
var __ACCT_SRC = '// ===== 账户层 (资金分散管理) v1 =====\n// 职责: 全局约束。单笔仓位由 pos_size 算, 本层只管"还能不能用"。\n// 规则(已与用户确认):\n//   R1 同一股票同时只允许持有一个买点的仓位 -> 已持仓则该股不再给新买点股数\n//   R2 单股总仓位上限 25% (取买点3 最严一档)\n//   R3 总敞口上限 50% (两三只股票共存时的资金池)\n//   R4 现金必须扣减, 不是每次拿全款算\n//   R5 破位途中绝不加仓 -> 已持仓股票一律不叠加\nvar ACCT = (function () {\n\n  var MAX_PER_STOCK = 0.25;   // 单股上限\n  var MAX_TOTAL_EXPO = 0.50;  // 总敞口上限\n\n  function round2(x) { return Math.round(x * 100) / 100; }\n\n  // positions: [{code, entry, shares, stop, ts}]\n  // 返回 {total_mv, cash_used, expo_pct, count}\n  function summarize(positions, total) {\n    var t = total && total > 0 ? total : 0;   /* [FIX-P0-7] 去 30000 写死: 总资产未知 t=0, expo 按 mv>0 判 100% */\n    var mv = 0;\n    var list = positions || [];\n    for (var i = 0; i < list.length; i++) {\n      var p = list[i];\n      if (!p || !p.shares || p.shares <= 0) continue;\n      /* [AGG-PX] 敞口按【现价】聚合: p.price 缺失时查 _QY_PX[code] 现价缓存, 仍缺失才回退成本价。\n         原实现只取 cost -> 浮亏时市值按成本算, 敞口被高估 -> R3 提前挡单, 与 R6 意图相反。\n         _QY_PX 由主链 qySetPx() 回填(见 [0.5pct]), 纯内存, 不联网不落盘。 */\n      var px = (p.price && p.price > 0) ? p.price\n        : ((typeof _QY_PX !== \'undefined\' && _QY_PX[String(p.code)] > 0) ? _QY_PX[String(p.code)]\n        : ((p.cost && p.cost > 0) ? p.cost : ((p.entry && p.entry > 0) ? p.entry : 0)));\n      mv += px * p.shares;\n    }\n    return { total_mv: round2(mv), expo_pct: round2((t > 0) ? (mv / t * 100) : (mv > 0 ? 100 : 0)), count: list.filter(function(p){return p && p.shares>0;}).length };\n  }\n\n  // 新买点可用额度检查\n  // 输入: positions 现有持仓, total 总资金, cash 当前真实现金, code 目标股, price 进场价, wantShares 单笔想买\n  // 输出: {shares, blocked, reason, expo_before, expo_after, cap_room}\n  function gate(positions, total, cash, code, price, wantShares, wantNote) {\n    var t = total && total > 0 ? total : 0;   /* [FIX-P0-7] 同上: 总资产未知按 0, t=0 时 R3 会因 expo=100% 挡住 */\n    var list = (positions || []).filter(function (p) { return p && p.shares > 0; });\n    var s0 = summarize(list, t);\n    var res = { shares: 0, blocked: false, reason: \'\', expo_before: s0.expo_pct, expo_after: s0.expo_pct, cap_room: 0 };\n    if (!(t > 0)) { res.blocked = true; res.reason = \'总资金未知(现金/资产未填), 不给股数\'; return res; }\n\n    // R1 / R5: 同一股票已持仓 -> 不加仓\n    for (var i = 0; i < list.length; i++) {\n      if (String(list[i].code) === String(code)) {\n        res.blocked = true;\n        res.reason = \'R1 该股已持仓 \' + list[i].shares + \' 股, 破位途中不加仓\';\n        return res;\n      }\n    }\n\n    // R6: 持仓浮亏 -> 本轮禁止加仓 (防止亏损时敞口按现价算变小、越亏越敢买)\n    var _lossList = [];\n    var _mvRisk = 0;\n    for (var _li = 0; _li < list.length; _li++) {\n      var _q = list[_li] || {};\n      var _sq = Number(_q.shares) || 0;\n      if (_sq <= 0) continue;\n      var _qCost = Number(_q.cost) || Number(_q.entry) || 0;\n      var _qPx = Number(_q.price) || _qCost;\n      if (_qCost > 0) {\n        _mvRisk += Math.max(_qCost, _qPx) * _sq;\n        if (_qPx < _qCost) _lossList.push(String(_q.code) + \'(\' + _qPx + \'<\' + _qCost + \')\');\n      }\n    }\n    if (_lossList.length > 0) {\n      res.blocked = true;\n      res.lossBlocked = true;\n      res.reason = \'R6 持仓浮亏, 本轮禁止加仓: \' + _lossList.join(\', \');\n      return res;\n    }\n\n    if (!wantShares || wantShares <= 0) {\n      res.blocked = true;\n      res.reason = (wantNote && String(wantNote).length > 0) ? String(wantNote) : \'单笔仓位算不出股数(盈亏比/现金不足/买不起一手)\';\n      return res;\n    }\n\n    // R3: 总敞口上限\n    var expo_cap_mv = t * MAX_TOTAL_EXPO;\n    var room_mv = expo_cap_mv - Math.max(s0.total_mv, _mvRisk);\n    if (room_mv <= 0) {\n      res.blocked = true;\n      res.reason = \'R3 总敞口已达 \' + s0.expo_pct + \'% (上限 \' + (MAX_TOTAL_EXPO * 100) + \'%)\';\n      res.expo_after = s0.expo_pct;\n      return res;\n    }\n\n    // R2: 单股上限\n    var stock_cap_mv = t * MAX_PER_STOCK;\n    var by_stock = Math.floor(stock_cap_mv / price);\n    var by_expo = Math.floor(room_mv / price);\n    var by_cash = Math.floor(cash / price);\n    var room = Math.min(by_stock, by_expo, by_cash);\n    room = Math.floor(room / 100) * 100;\n    res.cap_room = room;\n\n    if (room <= 0) {\n      res.blocked = true;\n      res.reason = \'R4 现金 \' + round2(cash) + \' 元不足一手 或 额度已满\';\n      return res;\n    }\n\n    var use = Math.min(wantShares, room);\n    use = Math.floor(use / 100) * 100;\n    if (use <= 0) {\n      res.blocked = true;\n      res.reason = \'额度不足一手\';\n      return res;\n    }\n\n    res.shares = use;\n    res.expo_after = round2((t > 0) ? ((s0.total_mv + price * use) / t * 100) : 100);\n    if (use < wantShares) {\n      res.reason = \'已按账户层从 \' + wantShares + \' 股压到 \' + use + \' 股(单股≤\' + (MAX_PER_STOCK*100) + \'% / 总敞口≤\' + (MAX_TOTAL_EXPO*100) + \'% / 不超现金)\';\n    }\n    return res;\n  }\n\n  // 逐买点批量过闸: blist 会被原地改 shares, 并挂 acct 说明\n  // 同一只股票多个买点同时成立时, 只放行排序最靠前的一个(R1 的落地)\n  // 候选买点排序: 可做优先 -> 盈亏比降序 -> 编号升序(稳定)\n  function buyRank(b) {\n    var ok = (b.enabled && !b.acct_disabled && b.shares > 0) ? 0 : 1;\n    var rr = (b.rr && b.rr > 0) ? -b.rr : 0;\n    return ok * 100000 + rr * 100 + (b.no || 0) * 0.001;\n  }\n\n  function applyToBuys(blist, positions, total, cash, code, price) {\n    var rows = [];\n    if (!blist || !blist.length) return rows;\n\n    // 第一轮: 每个买点先各自过闸, 记录单笔结果\n    var gates = [];\n    for (var i = 0; i < blist.length; i++) {\n      var b = blist[i];\n      var g = gate(positions, total, cash, code, b.entry || price, b.shares, b.sizeNote);\n      gates.push(g);\n    }\n\n    // 第二轮: 选出本股唯一可放行的买点 —— 盈亏比最高者\n    // 依据: 回测显示买点3 盈亏比 1:3.8 最高, 同股同时成立时应优先给高盈亏比的那个\n    var pickIdx = -1, pickRr = -1;\n    for (var j = 0; j < blist.length; j++) {\n      var bj = blist[j];\n      var gj = gates[j];\n      if (gj.blocked || !(gj.shares > 0)) continue;\n      if (!bj.enabled || bj.acct_disabled) continue;\n      /* [V05-REPLACE] v05 不设盈亏比门槛, 这里只按盈亏比排序取最优, 不淘汰 */\n      var rr = bj.rr || 0;\n      if (rr > pickRr) { pickRr = rr; pickIdx = j; }\n    }\n\n    /* [PLAN-A] 同股多档不再排他清零: 只标注额度优先级, 各档可独立执行 */\n    if (pickIdx >= 0) gates[pickIdx].best = true;\n\n    // 第三轮: 回填(方案A: 只标注, 不清零)\n    for (var k = 0; k < blist.length; k++) {\n      var bk = blist[k];\n      var gk = gates[k];\n      gk.best = (k === pickIdx);\n      if (k !== pickIdx && !gk.blocked && gk.shares > 0 && pickIdx >= 0) {\n        gk.note = "本股额度优先给 " + (blist[pickIdx].name || "自选档位") + "(盈亏比 1:" + pickRr + "), 同一时间只持一个仓位; 本档也可独立单笔执行";\n      }\n      if (!gk.reason) {\n        if (!bk.enabled) {\n          gk.shares = 0; gk.blocked = true;\n          gk.reason = (bk.enReason && String(bk.enReason).length) ? String(bk.enReason) : "该买点本轮不成立(方向/次级折返/未激活)";\n        }\n      }\n      if (gk.best && !gk.blocked && gk.shares > 0) {\n        gk.note = "本股额度优先给本档(盈亏比 1:" + pickRr + ")";\n      }\n      bk.shares = gk.shares;\n      bk.acct_reason = gk.reason;\n      bk.acct_note = gk.note || "";\n      bk.acct_best = !!gk.best;\n      bk.expo_before = gk.expo_before;\n      bk.expo_after = gk.expo_after;\n      rows.push({ no: bk.no, name: bk.name, shares: gk.shares, blocked: gk.blocked, reason: gk.reason, rr: bk.rr, note: gk.note || "", best: !!gk.best });\n    }\n    return rows;\n  }\n\n  return {\n    MAX_PER_STOCK: MAX_PER_STOCK,\n    MAX_TOTAL_EXPO: MAX_TOTAL_EXPO,\n    summarize: summarize,\n    gate: gate,\n    applyToBuys: applyToBuys,\n    buyRank: buyRank\n  };\n})();';
// 启运 L1/L2 内核源码文本(供 buildCalcSource 注入 WebView, QY_L1/QY_L2 是对象, 没有 toString 源码的能力, 同 __ACCT_SRC 先例)
// 该段自包含(已静态验证: 除 String.fromCharCode 外无外部依赖), 与宿主 avg/sma/round 不冲突
var __L1L2_SRC = "function r2(x){return x==null||!isFinite(x)?null:Math.round(x*100)/100;}\nfunction r3(x){return x==null||!isFinite(x)?null:Math.round(x*1000)/1000;}\nfunction r4(x){return x==null||!isFinite(x)?null:Math.round(x*10000)/10000;}\nfunction sum(a){var s=0;for(var i=0;i<a.length;i++)s+=a[i];return s;}\nfunction l1avg(a,n){if(!a||!a.length)return null;var k=Math.min(n||a.length,a.length);return sum(a.slice(a.length-k))/k;}\nfunction ma(closes,n){if(!closes||closes.length<n)return null;return sum(closes.slice(closes.length-n))/n;}\nfunction slope(vals,n){if(!vals||vals.length<n||n<2)return null;var a=vals.slice(vals.length-n);var mx=(n-1)/2,my=sum(a)/n;var num=0,den=0;for(var i=0;i<n;i++){num+=(i-mx)*(a[i]-my);den+=(i-mx)*(i-mx);}return den===0?null:num/den;}\nfunction posIn(v,lo,hi){if(v==null||lo==null||hi==null||hi<=lo)return null;return (v-lo)/(hi-lo);}\nfunction maxOf(a){var m=null,idx=-1;for(var i=0;i<a.length;i++){if(a[i]==null)continue;if(m===null||a[i]>m){m=a[i];idx=i;}}return {v:m,i:idx};}\nfunction minOf(a){var m=null,idx=-1;for(var i=0;i<a.length;i++){if(a[i]==null)continue;if(m===null||a[i]<m){m=a[i];idx=i;}}return {v:m,i:idx};}\n\nfunction barAnatomy(b){\n  if(!b)return null;\n  var o=b.o,h=b.h,l=b.l,c=b.c;\n  if(o==null||h==null||l==null||c==null)return null;\n  var rng=h-l; var body=Math.abs(c-o);\n  var upper=h-Math.max(c,o); var lower=Math.min(c,o)-l;\n  return {\n    rng:r2(rng), body:r2(body), upper:r2(upper), lower:r2(lower),\n    bodyPct: rng>0?r4(body/rng):null,\n    upperPct: rng>0?r4(upper/rng):null,\n    lowerPct: rng>0?r4(lower/rng):null,\n    upperOverBody: body>0?r2(upper/body):null,\n    lowerOverBody: body>0?r2(lower/body):null,\n    closePos: rng>0?r4((c-l)/rng):null,\n    isUp: c>o, isFlat: c===o,\n    chgPct: b.pc?r2((c-b.pc)/b.pc*100):null,\n    lowerZero: lower===0, upperZero: upper===0\n  };\n}\n\nfunction compute(bars,opts){\n  opts=opts||{};\n  if(!bars||bars.length<5)return {ok:false,err:'K线不足5根'};\n  var n=bars.length;\n  var closes=bars.map(function(b){return b.c;});\n  var highs=bars.map(function(b){return b.h;});\n  var lows=bars.map(function(b){return b.l;});\n  var vols=bars.map(function(b){return b.v;});\n  var last=bars[n-1], prev=bars[n-2], price=last.c;\n  var L1={ok:true,asOf:last.d||null,price:r2(price),count:n};\n  L1.cur=barAnatomy(last);\n  L1.prev=barAnatomy(prev);\n  var maSet={};var MAs=[5,10,20,30,60,120,250];\n  for(var mi=0;mi<MAs.length;mi++){\n    var pp=MAs[mi]; maSet[\"ma\"+pp]=r2(ma(closes,pp));\n    if(closes.length>=pp+5){\n      var series=[];\n      for(var ii=closes.length-5;ii<=closes.length;ii++){\n        var seg=closes.slice(0,ii);\n        if(seg.length>=pp)series.push(sum(seg.slice(seg.length-pp))/pp);\n      }\n      maSet[\"ma\"+pp+\"_slope5\"]=(series.length>=2)?r3(slope(series,series.length)):null;\n    } else { maSet[\"ma\"+pp+\"_slope5\"]=null; }\n  }\n  L1.ma=maSet;\n  function rangeStat(bs,kk){\n    var k=Math.min(kk,bs.length);\n    var seg=bs.slice(bs.length-k);\n    var hi=maxOf(seg.map(function(x){return x.h;}));\n    var lo=minOf(seg.map(function(x){return x.l;}));\n    return {\n      n:k, high:r2(hi.v), highIdx:hi.i, low:r2(lo.v), lowIdx:lo.i,\n      dropFromHigh: hi.v>0?r2((price-hi.v)/hi.v*100):null,\n      riseFromLow: lo.v>0?r2((price-lo.v)/lo.v*100):null,\n      posPct: posIn(price,lo.v,hi.v),\n      rangePct: lo.v>0?r2((hi.v-lo.v)/lo.v*100):null\n    };\n  }\n  L1.range={d5:rangeStat(bars,5),d10:rangeStat(bars,10),d20:rangeStat(bars,20),d60:rangeStat(bars,60),d120:rangeStat(bars,120),d250:rangeStat(bars,250)};\n  var volNow=vols[n-1];\n  var vAvg5=l1avg(vols.slice(0,n-1),5);\n  var vAvg10=l1avg(vols.slice(0,n-1),10);\n  var vAvg20=l1avg(vols.slice(0,n-1),20);\n  L1.vol={\n    now:volNow,\n    ma5:vAvg5==null?null:Math.round(vAvg5),\n    ma10:vAvg10==null?null:Math.round(vAvg10),\n    ma20:vAvg20==null?null:Math.round(vAvg20),\n    ratio5:vAvg5?r2(volNow/vAvg5):null,\n    ratio10:vAvg10?r2(volNow/vAvg10):null,\n    ratio20:vAvg20?r2(volNow/vAvg20):null,\n    ratio52:(vAvg5&&vAvg20)?r2(vAvg5/vAvg20):null,\n    turnover:(function(){if(opts.turnover!=null)return r2(opts.turnover);if(opts.flowShares){var fs2=Number(opts.flowShares);if(fs2>0){var tv=(volNow*100)/(fs2*10000)*100;return r2(tv);}}return null;})(),\n    flowShares:opts.flowShares==null?null:opts.flowShares,\n    volPos20:(function(){\n      var seg=vols.slice(Math.max(0,n-20));\n      var sorted=seg.slice().sort(function(a,b){return a-b;});\n      var rank=0;for(var z=0;z<sorted.length;z++)if(sorted[z]<=volNow)rank++;\n      return r4(rank/sorted.length);\n    })()\n  };\n  var trs=[];\n  for(var ti=1;ti<n;ti++){\n    var hh=bars[ti].h, ll=bars[ti].l, pc=bars[ti-1].c;\n    trs.push(Math.max(hh-ll,Math.abs(hh-pc),Math.abs(ll-pc)));\n  }\n  var atr14=l1avg(trs,14), atr20=l1avg(trs,20);\n  var rngPcts=[];\n  for(var rj=Math.max(0,n-20);rj<n;rj++){\n    if(bars[rj].h>0 && bars[rj].l>=0 && bars[rj].l<bars[rj].h) rngPcts.push((bars[rj].h-bars[rj].l)/bars[rj].h*100);\n  }\n  L1.vola={\n    atr14:r3(atr14), atr20:r3(atr20),\n    atrPct:(atr20&&price)?r2(atr20/price*100):null,\n    ampNow:(last.h>0)?r2((last.h-last.l)/last.h*100):null,\n    ampAvg5:(function(){var s=[],k=Math.min(5,n);for(var i=n-k;i<n;i++){if(bars[i].h>0)s.push((bars[i].h-bars[i].l)/bars[i].h*100);}return s.length?r2(sum(s)/s.length):null;})(),\n    ampAvg20:rngPcts.length?r2(sum(rngPcts)/rngPcts.length):null\n  };\n  if(L1.vola.ampNow!=null && L1.vola.ampAvg20) L1.vola.ampRatio=r2(L1.vola.ampNow/L1.vola.ampAvg20);\n  else L1.vola.ampRatio=null;\n  L1.openGap=(function(){\n    if(n<2)return null;\n    var cu=bars[n-1],pv=bars[n-2];\n    if(!pv.c||!cu.o)return null;\n    var g=cu.o-pv.c;\n    return {dir:g>0?\"up\":(g<0?\"down\":\"flat\"),size:r2(Math.abs(g)),sizeOverAtr:atr20?r2(Math.abs(g)/atr20):null,pct:r2(g/pv.c*100),prevClose:r2(pv.c),open:r2(cu.o)};\n  })();\n  L1.gap=null;\n  (function(){\n    var atrV=atr20||0;\n    for(var gi=n-1;gi>=Math.max(1,n-20);gi--){\n      var cu=bars[gi], pv=bars[gi-1];\n      if(cu.l>pv.h){\n        var sz=cu.l-pv.h; var filled=false;\n        for(var kj=gi+1;kj<n;kj++) if(bars[kj].l<=pv.h){filled=true;break;}\n        L1.gap={kind:\"up\",top:r2(cu.l),bot:r2(pv.h),size:r2(sz),sizeOverAtr:atrV?r2(sz/atrV):null,filled:filled,daysAgo:n-1-gi,date:cu.d||null};\n        return;\n      }\n      if(cu.h<pv.l){\n        var sz2=pv.l-cu.h; var filled2=false;\n        for(var k2=gi+1;k2<n;k2++) if(bars[k2].h>=pv.l){filled2=true;break;}\n        L1.gap={kind:\"down\",top:r2(pv.l),bot:r2(cu.h),size:r2(sz2),sizeOverAtr:atrV?r2(sz2/atrV):null,filled:filled2,daysAgo:n-1-gi,date:cu.d||null};\n        return;\n      }\n    }\n  })();\n  L1.streak=(function(){var up=0,down=0,i=n-1;while(i>0){if(bars[i].c>bars[i-1].c){if(down>0)break;up++;}else if(bars[i].c<bars[i-1].c){if(up>0)break;down++;}else break;i--;}return {up:up,down:down};})();\n  L1.chg={today:L1.cur?L1.cur.chgPct:null,maxUp20:null,maxDown20:null};\n  (function(){\n    function sumN(k){var s=0,cnt=0;for(var i=Math.max(1,n-k);i<n;i++){if(bars[i-1].c){s+=(bars[i].c-bars[i-1].c)/bars[i-1].c*100;cnt++;}}return cnt?r2(s):null;}\n    L1.chg.sum5=sumN(5); L1.chg.sum10=sumN(10); L1.chg.sum20=sumN(20);\n    var chgs=[];for(var i2=Math.max(1,n-20);i2<n;i2++){if(bars[i2-1].c)chgs.push((bars[i2].c-bars[i2-1].c)/bars[i2-1].c*100);}\n    if(chgs.length){L1.chg.maxUp20=r2(Math.max.apply(null,chgs));L1.chg.maxDown20=r2(Math.min.apply(null,chgs));}\n  })();\n  L1.zone=(function(){\n    var seg=bars.slice(Math.max(0,n-20));\n    if(seg.length<5)return null;\n    var hi=-Infinity,lo=Infinity;\n    for(var i=0;i<seg.length;i++){if(seg[i].h>hi)hi=seg[i].h;if(seg[i].l<lo)lo=seg[i].l;}\n    if(!(hi>lo))return null;\n    var bins=10,bucket=[];for(var b=0;b<bins;b++)bucket.push(0);\n    var step=(hi-lo)/bins;\n    for(var i2=0;i2<seg.length;i2++){\n      var mid=(seg[i2].h+seg[i2].l+seg[i2].c)/3;\n      var bi=Math.floor((mid-lo)/step);\n      if(bi<0)bi=0;if(bi>=bins)bi=bins-1;\n      bucket[bi]+=seg[i2].v;\n    }\n    var bestI=0,bestV=-1,totV=0;\n    for(var b2=0;b2<bins;b2++){totV+=bucket[b2];if(bucket[b2]>bestV){bestV=bucket[b2];bestI=b2;}}\n    var zTop=lo+step*(bestI+1), zBot=lo+step*bestI;\n    return {top:r2(zTop),bot:r2(zBot),widthPct:r2(step/price*100),shareOfVol:totV?r4(bestV/totV):null,priceAbove:price>zTop,priceBelow:price<zBot};\n  })();\n  (function(){\n    var m5=maSet[\"ma5\"],m10=maSet[\"ma10\"],m20=maSet[\"ma20\"],m60=maSet[\"ma60\"];\n    if(m5==null||m10==null||m20==null){L1.maOrder=null;return;}\n    var arr;\n    if(m5>m10&&m10>m20)arr=\"bull\";\n    else if(m5<m10&&m10<m20)arr=\"bear\";\n    else arr=\"mix\";\n    L1.maOrder={order:arr,priceVsMa20:m20?r2((price-m20)/m20*100):null,priceVsMa60:m60?r2((price-m60)/m60*100):null,ma20VsMa60:(m20&&m60)?r2((m20-m60)/m60*100):null};\n  })();\n  return L1;\n}\n\nvar QY_L1 = {compute:compute,barAnatomy:barAnatomy,version:\"L1.0\"};\n\n/* 第二层：类型判定 + 结论 + 人话，入口 QY_L2.run(L1) → L2 */\nfunction num(v){ return (typeof v===\"number\" && isFinite(v)) ? v : null; }\nfunction pick(o,k){ return (o && typeof o===\"object\" && k in o) ? o[k] : null; }\n\n/* ---------- 轴一：位置（二维九宫格：d60 分位定档，ma20/ma60 趋势定行，格值出强度） ---------- */\nfunction axisPos(L1){\n  var r60 = L1.range && L1.range.d60;\n  var posRaw = num(pick(r60,'posPct'));\n  var r250 = L1.range && L1.range.d250;\n  var q250 = num(pick(r250,'posPct'));\n  var mset = L1.ma || {};\n  var m20 = num(mset.ma20), m60 = num(mset.ma60);\n  var trend = (m20!=null && m60!=null && m60>0) ? (m20-m60)/m60 : null;\n  var tKey = 'flat'; var tName = '走平';\n  if(trend!=null){\n    if(trend > 0.03){ tKey='bull'; tName='多头'; }\n    else if(trend < -0.03){ tKey='bear'; tName='空头'; }\n  }\n  if(posRaw==null) return {key:'unknown', label:'位置未知', posRaw:null, adj:0, pos:null,\n    trend:trend, trendKey:tKey, trendName:tName, cell:'--', q250:q250, q60:null};\n  var col = posRaw < 1/3 ? 0 : (posRaw > 2/3 ? 2 : 1);\n  var BASE = { bull:[0.50,0.62,0.80], flat:[0.35,0.48,0.72], bear:[0.22,0.38,0.60] };\n  var row = BASE[tKey] || BASE.flat;\n  var lo = col===0 ? 0 : (col===1 ? 1/3 : 2/3);\n  var hi = col===0 ? 1/3 : (col===1 ? 2/3 : 1);\n  var dev = (hi>lo) ? ((posRaw-lo)/(hi-lo) - 0.5) : 0;\n  var pos = row[col] + dev*0.12;\n  if(pos<0)pos=0; if(pos>1)pos=1;\n  var key,label;\n  if(posRaw < 1/3){ key='low'; label='低位'; }\n  else if(posRaw > 2/3){ key='high'; label='高位'; }\n  else { key='mid'; label='中位'; }\n  var cell = tName + (col===0?'低':(col===1?'中':'高'));\n  return {key:key, label:label, posRaw:posRaw, pos:pos, adj:pos-posRaw, trend:trend,\n          trendKey:tKey, trendName:tName, cell:cell, q250:q250, q60:posRaw,\n          dropFromHigh:num(pick(r250,'dropFromHigh')), riseFromLow:num(pick(r250,'riseFromLow'))};\n}\n\n/* ---------- 轴二：量能 ---------- */\n/* ---------- 轴二：量能 ---------- */\nfunction axisVol(L1){\n  var v = L1.vol || {};\n  var r20 = num(v.ratio20), r5 = num(v.ratio5);\n  var pos20 = num(v.volPos20), turnover = num(v.turnover);\n  if(r20==null) return {key:'unknown', label:'量能未知', ratio20:null, turnover:turnover};\n  var key,label;\n  if(r20 > 1.5){ key='heavy'; label='放量'; }\n  else if(r20 < 0.7){ key='thin'; label='缩量'; }\n  else { key='normal'; label='平量'; }\n  return {key:key, label:label, ratio20:r20, ratio5:r5, volPos20:pos20, turnover:turnover};\n}\n\n/* ---------- 轴三：形态 ---------- */\nfunction axisForm(L1){\n  var c = L1.cur || {};\n  var uob = num(c.upperOverBody), closePos = num(c.closePos);\n  if(closePos==null) return {key:'unknown', label:'形态未知', upperOverBody:null, closePos:null};\n  var key,label;\n  if(uob!=null && uob >= 1.5 && closePos < 0.45){ key='spike'; label='冲高回落'; }\n  else if(closePos >= 0.70){ key='strong'; label='收在高位'; }\n  else if(closePos <= 0.30){ key='weak'; label='收在低位'; }\n  else { key='flat'; label='走平'; }\n  return {key:key, label:label, upperOverBody:uob, closePos:closePos,\n          isUp:(c.isUp===true), chgPct:num(c.chgPct),\n          lowerZero:(c.lowerZero===true), upperZero:(c.upperZero===true)};\n}\n\n/* ---------- 背景：均线 ---------- */\nfunction axisTrend(L1){\n  var o = L1.maOrder || {};\n  var order = o.order || 'unknown';\n  var vs20 = num(o.priceVsMa20), vs60 = num(o.priceVsMa60);\n  var map = {bull:'多头排列', bear:'空头排列', mix:'均线纠缠', unknown:'均线未知'};\n  return {key:order, label:map[order]||'均线未知', priceVsMa20:vs20, priceVsMa60:vs60};\n}\n\n/* ---------- 背景：波动 ---------- */\nfunction axisVola(L1){\n  var v = L1.vola || {};\n  var amp = num(v.ampRatio), atrPct = num(v.atrPct);\n  var key,label;\n  if(amp==null){ key='unknown'; label='波动未知'; }\n  else if(amp > 1.5){ key='expand'; label='波动放大'; }\n  else if(amp < 0.8){ key='shrink'; label='波动收窄'; }\n  else { key='normal'; label='波动正常'; }\n  return {key:key, label:label, ampNow:num(v.ampNow), ampAvg20:num(v.ampAvg20), ampRatio:amp, atrPct:atrPct};\n}\n\n/* ---------- 背景：密集区 ---------- */\nfunction axisZone(L1){\n  var z = L1.zone;\n  if(!z) return {key:'none', label:'无密集区', top:null, bot:null, shareOfVol:null};\n  var above = z.priceAbove===true, below = z.priceBelow===true;\n  return {key: above?'above':(below?'below':'inside'),\n          label: above?'密集区在上方':(below?'密集区在下方':'现价位于密集区内'),\n          top:num(z.top), bot:num(z.bot), shareOfVol:num(z.shareOfVol)};\n}\n/* ---------- 类型表：3x3x4 共 36 格 ---------- */\n/* 每格给：结论档位 + 唯一理由 + 失效条件。不给买卖指令。*/\nvar TABLE = {\n  'low|heavy|spike': {grade:'观察', tag:'低位放量冲高回落',\n    reason:'价格在250日区间下部，今日放量但收盘被压回中部，说明上方有实盘抛压，放量的量没被承接',\n    fail:'若次日缩量不破今日实体中部，抛压为洗盘；若放量跌破今日最低，属有效转弱'},\n  'low|heavy|strong': {grade:'可关注', tag:'低位放量收在高位',\n    reason:'低位放量且收盘顶在当日高位，属放量被承接，是低位放量里质量最好的一种',\n    fail:'若次日高开回落到今日实体下半部，为一日游；若量能立刻缩到平量以下，承接不成立'},\n  'low|heavy|weak': {grade:'观察', tag:'低位放量收在低位',\n    reason:'放量却收在低位，量能方向与价格不一致，多为卖压主动出货',\n    fail:'若次日缩量止跌并收回今日实体，属恐慌盘；再见放量阴线则确认出货'},\n  'low|heavy|flat': {grade:'观察', tag:'低位放量走平',\n    reason:'放量但价格没动，多空在同一区间大量换手，方向未定',\n    fail:'若后续缩量守住今日区间，属换手完成；放量向下破区间下沿则方向明确'},\n  'low|normal|spike': {grade:'回避', tag:'低位平量冲高回落',\n    reason:'上冲无量、回落也无量能承接，属无人参与的试探',\n    fail:'出现放量收复今日上影，才需重新评估'},\n  'low|normal|strong': {grade:'观察', tag:'低位平量收在高位',\n    reason:'低位收强但量没起来，属无人接盘的上涨，持续性不可信',\n    fail:'若次日补量继续上攻，可升级关注；若量持续平着走，多为反弹到位'},\n  'low|normal|weak': {grade:'回避', tag:'低位平量收在低位',\n    reason:'无量阴跌，既无承接也无恐慌，属典型的无人管状态',\n    fail:'出现明显放量（量比20日大于1.5）改变量能结构，才需重新评估'},\n  'low|normal|flat': {grade:'观察', tag:'低位平量走平',\n    reason:'低位横盘无量，属底部整理还是下跌中继，单日无法区分',\n    fail:'看区间突破方向；无量横盘本身不构成任何结论'},\n  'low|thin|spike': {grade:'回避', tag:'低位缩量冲高回落',\n    reason:'缩量上冲被打回，上方套牢盘轻压即落，属弱势特征',\n    fail:'放量收复今日上影才需重新评估'},\n  'low|thin|strong': {grade:'观察', tag:'低位缩量收在高位',\n    reason:'缩量收强，抛压极小，但也可能只是没人卖而非有人买',\n    fail:'次日若不能放量跟进，多为无量反抽'},\n  'low|thin|weak': {grade:'回避', tag:'低位缩量收在低位',\n    reason:'缩量阴跌，卖压不大但买盘更小，价格靠无人交易往下滑',\n    fail:'出现放量长下影或放量收阳，说明有人开始接'},\n  'low|thin|flat': {grade:'观察', tag:'低位缩量走平',\n    reason:'缩量横盘，属卖压衰竭的常见形态，但衰竭不等于启动',\n    fail:'需等第一根放量阳线确认；此前任何判断都是猜'},\n  'mid|heavy|spike': {grade:'回避', tag:'中位放量冲高回落',\n    reason:'位置不高不低，放量上冲被打回，属放量派发，风险大于低位同类形态',\n    fail:'若次日缩量守住今日实体上部，为换手；跌破今日实体下沿则确认派发'},\n  'mid|heavy|strong': {grade:'观察', tag:'中位放量收在高位',\n    reason:'放量收强是好事，但位置在中位，向上要面对上方密集区，空间需先算清',\n    fail:'若上方密集区占比大且距离近，追进即接盘'},\n  'mid|heavy|weak': {grade:'回避', tag:'中位放量收在低位',\n    reason:'中位放量收低，属明确的出货特征',\n    fail:'除非次日放量反包今日实体，否则不改变判断'},\n  'mid|heavy|flat': {grade:'观察', tag:'中位放量走平',\n    reason:'中位大量换手而价格不动，多空分歧最大，方向由后续第一根放量K线决定',\n    fail:'向上放量破上沿看多，向下放量破下沿看空'},\n  'mid|normal|spike': {grade:'回避', tag:'中位平量冲高回落',\n    reason:'无量上冲被打回，上方压力真实存在且无人愿接',\n    fail:'放量站上今日最高才需重新评估'},\n  'mid|normal|strong': {grade:'观察', tag:'中位平量收在高位',\n    reason:'形态不错但量能不配合，属可以看不可以追的状态',\n    fail:'次日补量突破前高，才升级'},\n  'mid|normal|weak': {grade:'回避', tag:'中位平量收在低位',\n    reason:'无量走弱，反弹结束的常见收尾形态',\n    fail:'放量收复今日实体，才重新评估'},\n  'mid|normal|flat': {grade:'观察', tag:'中位平量走平',\n    reason:'中位横盘，方向未定，无操作价值',\n    fail:'突破区间任一侧且带量，才有结论'},\n  'mid|thin|spike': {grade:'回避', tag:'中位缩量冲高回落',\n    reason:'缩量上冲被打回，属无量反弹遇阻',\n    fail:'放量突破今日最高，才重新评估'},\n  'mid|thin|strong': {grade:'观察', tag:'中位缩量收在高位',\n    reason:'缩量收强，卖压消失但不能当买盘出现',\n    fail:'无量上行到密集区下沿，多半受阻'},\n  'mid|thin|weak': {grade:'回避', tag:'中位缩量收在低位',\n    reason:'缩量阴跌，承接不足',\n    fail:'放量止跌才重新评估'},\n  'mid|thin|flat': {grade:'观察', tag:'中位缩量走平',\n    reason:'缩量整理，等待方向',\n    fail:'看突破方向'},\n  'high|heavy|spike': {grade:'回避', tag:'高位放量冲高回落',\n    reason:'高位放量上冲被打回，是最典型的派发形态，风险最高的一种组合',\n    fail:'此形态本身即为失效条件成立，不需再等确认'},\n  'high|heavy|strong': {grade:'回避', tag:'高位放量收在高位',\n    reason:'高位放量收强，看似最强，但高位放量多为主力借强势派发，量越大越危险',\n    fail:'若次日缩量整理不破今日实体中部，属换手；放量阴线则确认派发'},\n  'high|heavy|weak': {grade:'回避', tag:'高位放量收在低位',\n    reason:'高位放量收低，出货已在进行',\n    fail:'—'},\n  'high|heavy|flat': {grade:'回避', tag:'高位放量走平',\n    reason:'高位巨量换手而价不动，属顶部换手的典型特征',\n    fail:'—'},\n  'high|normal|spike': {grade:'回避', tag:'高位平量冲高回落',\n    reason:'高位上冲遇阻，量能已不如前，上攻动能衰竭',\n    fail:'放量突破今日最高才重新评估'},\n  'high|normal|strong': {grade:'回避', tag:'高位平量收在高位',\n    reason:'高位缩量收强，属无量新高，随时可回落',\n    fail:'—'},\n  'high|normal|weak': {grade:'回避', tag:'高位平量收在低位',\n    reason:'高位无量走弱，属上涨动能耗尽',\n    fail:'—'},\n  'high|normal|flat': {grade:'回避', tag:'高位平量走平',\n    reason:'高位横盘，方向偏下',\n    fail:'—'},\n  'high|thin|spike': {grade:'回避', tag:'高位缩量冲高回落',\n    reason:'高位缩量上冲被打回，买盘枯竭',\n    fail:'—'},\n  'high|thin|strong': {grade:'回避', tag:'高位缩量收在高位',\n    reason:'高位缩量收强，量价背离最严重的一种',\n    fail:'—'},\n  'high|thin|weak': {grade:'回避', tag:'高位缩量收在低位',\n    reason:'高位缩量阴跌，无人接盘的下跌开始',\n    fail:'—'},\n  'high|thin|flat': {grade:'回避', tag:'高位缩量走平',\n    reason:'高位缩量横盘，属顶部滞涨',\n    fail:'—'}\n};\n\nvar FALLBACK = {grade:'数据不足', tag:'未归类', reason:'该组合未在类型表内，或关键数据缺失，不做判断', fail:'—'};\n\n/* ===== 第三部分：主入口 ===== */\n\nfunction classify(L1){\n  var pos = axisPos(L1);\n  var vl = axisVol(L1);\n  var fm = axisForm(L1);\n  var key = pos.key + \"|\" + vl.key + \"|\" + fm.key;\n  var hit = TABLE[key];\n  var ok = !!hit;\n  if (!ok) { hit = FALLBACK; }\n  return { key: key, ok: ok, pos: pos, vol: vl, form: fm, grade: hit.grade, tag: hit.tag, reason: hit.reason, fail: hit.fail };\n}\n\nfunction conclude(c){\n  var action = \"不做判断\";\n  var why = \"分类器未命中，数据不足\";\n  var next = \"补足数据后重跑第一层\";\n  if (c.ok) {\n    if (c.grade === \"可关注\") {\n      action = \"可进入备选\";\n      why = \"三轴同时到位：位置在低位、量能明显放大、今日收盘站住，属有意义的位置异动\";\n      next = \"等买点结构成立再谈仓位，买点在下一层\";\n    } else if (c.grade === \"观察\") {\n      action = \"放入观察\";\n      why = c.reason;\n      next = \"不建仓；等失效条件被否定，或量价结构改变后重跑第一层再看\";\n    } else {\n      action = \"不做\";\n      why = c.reason;\n      next = \"本轮跳过，不占位\";\n    }\n  }\n  return { action: action, reason: why, next: next };\n}\n\nfunction render(L1, L2){\n  var c = L2.cls;\n  var out = [];\n  out.push(\"【第二层 · 类型判定】 \" + fmt(L1.asOf, 0) + \" 现价 \" + fmt(L1.price, 2));\n  out.push(\"\");\n  out.push(\"一、三轴定位\");\n  out.push(\"  位置：\" + c.pos.label + \"（60日分位 \" + pct(c.pos.q60, 1) + \"，250日分位 \" + pct(c.pos.q250, 1) + \"，格子 \" + (c.pos.cell || \"--\") + \"）\");\n  out.push(\"  量能：\" + c.vol.label + \"（量比20日 \" + fmt(c.vol.ratio20, 2) + \"，5日 \" + fmt(c.vol.ratio5, 2) + \"，20日量分位 \" + pct(c.vol.volPos20, 0) + \"）\");\n  out.push(\"  形态：\" + c.form.label + \"（上影/实体 \" + fmt(c.form.upperOverBody, 2) + \"，收盘位置 \" + pct(c.form.closePos, 1) + \"）\");\n  out.push(\"\");\n  out.push(\"二、类型\");\n  out.push(\"  \" + c.tag + \"（\" + c.key + \"） · \" + c.grade);\n  out.push(\"  理由：\" + c.reason);\n  out.push(\"  失效：\" + c.fail);\n  return out;\n}\n\nfunction renderTail(L1, L2, out){\n  var c = L2.cls; var k = L2.conc;\n  out.push(\"三、背景\");\n  out.push(\"  均线：\" + c.trend.label + \"（对MA20 \" + fmt(c.trend.priceVsMa20, 2) + \"%，对MA60 \" + fmt(c.trend.priceVsMa60, 2) + \"%）\");\n  out.push(\"  波动：\" + c.vola.label + \"（今日振幅 \" + fmt(c.vola.ampNow, 2) + \"%，20日均幅 \" + fmt(c.vola.ampAvg20, 2) + \"%，倍数 \" + fmt(c.vola.ampRatio, 2) + \"）\");\n  out.push(\"  密集区：\" + c.zone.label + \"（\" + fmt(c.zone.bot, 2) + \"~\" + fmt(c.zone.top, 2) + \"，占量 \" + pct(c.zone.shareOfVol, 1) + \"）\");\n  out.push(\"\");\n  out.push(\"四、结论\");\n  out.push(\"  动作：\" + k.action);\n  out.push(\"  理由：\" + k.reason);\n  out.push(\"  改判：\" + k.next);\n  out.push(\"\");\n  out.push(\"五、前提\");\n  out.push(\"  只读第一层数据，不含买点与股数；买点在下一层。\");\n  if (!L2.ok){\n    out.push(\"\");\n    out.push(\"注：本次关键字段有缺失，判定为数据不足，不作为任何动作依据。\");\n  }\n  return out;\n}\n\nfunction fmt(v, d){\n  if (v === null || v === undefined || v !== v) return \"\";\n  if (typeof v === \"string\") return v;\n  var n = Number(v);\n  if (!isFinite(n)) return String(v);\n  return n.toFixed(d);\n}\n\nfunction pct(v, d){\n  if (v === null || v === undefined || v !== v) return \"\";\n  return (Number(v) * 100).toFixed(d) + \"%\";\n}\n\nfunction renderText(L1, L2){\n  var out = render(L1, L2);\n  renderTail(L1, L2, out);\n  return out.join(String.fromCharCode(10));\n}\n\nfunction run(L1){\n  var cls = classify(L1);\n  cls.trend = axisTrend(L1);\n  cls.vola = axisVola(L1);\n  cls.zone = axisZone(L1);\n  var conc = conclude(cls);\n  var L2 = { asOf: L1.asOf, price: L1.price, cls: cls, conc: conc,\n    key: cls.key, grade: cls.grade, tag: cls.tag, ok: cls.ok };\n  L2.text = renderText(L1, L2);\n  return L2;\n}\n\n\n\nfunction r2(v){ return (typeof v===\"number\"&&isFinite(v))?Math.round(v*100)/100:v; }\nfunction T(v,why){ return {hit:!!v,why:why||\"\"}; }\n/* ===== _t_p1.js ===== */\n// ===== qiyun types v1  base =====\nfunction qyPeaks(bars,n){\n  n=n||3; var out=[];\n  if(!bars||bars.length<n*2+1) return out;\n  var i,j,isH,isL;\n  for(i=n;i<bars.length-n;i++){\n    isH=true; isL=true;\n    for(j=i-n;j<=i+n;j++){\n      if(j===i) continue;\n      if(bars[j].h>=bars[i].h) isH=false;\n      if(bars[j].l<=bars[i].l) isL=false;\n    }\n    if(isH) out.push({i:i,type:\"H\",v:bars[i].h});\n    else if(isL) out.push({i:i,type:\"L\",v:bars[i].l});\n  }\n  var m=[],p,q;\n  for(i=0;i<out.length;i++){\n    p=out[i]; q=m[m.length-1];\n    if(q&&q.type===p.type){\n      if(p.type===\"H\"&&p.v>q.v) m[m.length-1]=p;\n      else if(p.type===\"L\"&&p.v<q.v) m[m.length-1]=p;\n    } else m.push(p);\n  }\n  return m;\n}\nfunction qyCost(bars,n){\n  n=n||120; var bs=bars||[]; var k=Math.min(n,bs.length);\n  var seg=bs.slice(bs.length-k);\n  if(!seg.length) return null;\n  var i,mid,w;\n  var lo=null, hi=null;\n  for(i=0;i<seg.length;i++){\n    mid=(seg[i].h+seg[i].l+seg[i].c)/3;\n    if(lo===null||mid<lo) lo=mid;\n    if(hi===null||mid>hi) hi=mid;\n  }\n  var step=(hi-lo)/20; if(!step||!isFinite(step)) step=0.01;\n  var bins=[],b;\n  for(b=0;b<20;b++) bins.push({lo:r2(lo+step*b), hi:r2(lo+step*(b+1)), w:0});\n  var tw=0, idx;\n  for(i=0;i<seg.length;i++){\n    mid=(seg[i].h+seg[i].l+seg[i].c)/3;\n    w=(seg[i].v||0)*mid;\n    idx=Math.floor((mid-lo)/step);\n    if(idx<0) idx=0; if(idx>19) idx=19;\n    bins[idx].w+=w; tw+=w;\n  }\n  var q;\n  for(q=0;q<20;q++){ bins[q].pct = tw? r2(bins[q].w/tw*100) : 0; }\n  return {lo:r2(lo), hi:r2(hi), step:r2(step), bins:bins, total:r2(tw)};\n}\n/* ===== _t_p2.js ===== */\n// ===== indicators =====\nfunction qyMA(bars,n){\n  if(!bars||bars.length<n) return null;\n  var s=0,i;\n  for(i=bars.length-n;i<bars.length;i++) s+=bars[i].c;\n  return r2(s/n);\n}\nfunction qyATR(bars,n){\n  n=n||14; if(!bars||bars.length<n+1) return null;\n  var s=0,i,tr,pc,hl;\n  for(i=bars.length-n;i<bars.length;i++){\n    pc=bars[i-1].c;\n    hl=bars[i].h-bars[i].l;\n    tr=Math.max(hl, Math.abs(bars[i].h-pc), Math.abs(bars[i].l-pc));\n    s+=tr;\n  }\n  return r2(s/n);\n}\nfunction qyRange(bars,n){\n  if(!bars||bars.length<1) return null;\n  var k=Math.min(n||bars.length, bars.length);\n  var seg=bars.slice(bars.length-k);\n  var lo=seg[0].l, hi=seg[0].h, i,o;\n  for(i=1;i<seg.length;i++){ o=seg[i]; if(o.l<lo) lo=o.l; if(o.h>hi) hi=o.h; }\n  return {lo:r2(lo), hi:r2(hi), amp:r2((hi-lo)/lo*100), n:k};\n}\nfunction qyVR(bars,a,b){\n  if(!bars||bars.length<Math.max(a,b)) return null;\n  var sa=0,sb=0,i;\n  for(i=bars.length-a;i<bars.length;i++) sa+=bars[i].v;\n  for(i=bars.length-b;i<bars.length;i++) sb+=bars[i].v;\n  if(!sb) return null;\n  return r2((sa/a)/(sb/b));\n}\nfunction qyChg(bars,n,price){\n  if(!bars||bars.length<n+1) return null;\n  var ref=bars[bars.length-1-n].c;\n  var p=price||bars[bars.length-1].c;\n  if(!ref) return null;\n  return r2((p-ref)/ref*100);\n}\nfunction qyGaps(bars,lookback,price){\n  var out=[],i,g,prev,cur;\n  if(!bars||bars.length<2) return out;\n  var st=Math.max(1, bars.length-(lookback||60));\n  for(i=st;i<bars.length;i++){\n    prev=bars[i-1]; cur=bars[i];\n    if(cur.l>prev.h){ out.push({i:i,t:cur.t,dir:\"up\",lo:r2(prev.h),hi:r2(cur.l)}); }\n    else if(cur.h<prev.l){ out.push({i:i,t:cur.t,dir:\"dn\",lo:r2(cur.h),hi:r2(prev.l)}); }\n  }\n  var p=price||bars[bars.length-1].c;\n  var j,r;\n  for(j=0;j<out.length;j++){\n    r=out[j];\n    r.amp=r2((r.hi-r.lo)/r.lo*100);\n    if(r.dir===\"dn\") r.distR2=r2((r.hi-p)/p*100);\n    else r.distR2=r2((p-r.lo)/p*100);\n  }\n  return out;\n}\n/* ===== _t_p3.js ===== */\n// ===== helpers for peaks-based rules =====\nfunction qyLast(arr,type){\n  var i;\n  for(i=arr.length-1;i>=0;i--){ if(!type||arr[i].type===type) return arr[i]; }\n  return null;\n}\nfunction qyTops(pk,n){\n  var r=[],i;\n  for(i=pk.length-1;i>=0&&r.length<n;i--){ if(pk[i].type===\"H\") r.unshift(pk[i]); }\n  return r;\n}\nfunction qyBots(pk,n){\n  var r=[],i;\n  for(i=pk.length-1;i>=0&&r.length<n;i--){ if(pk[i].type===\"L\") r.unshift(pk[i]); }\n  return r;\n}\nfunction qyRng(arr,key){\n  if(!arr||arr.length<2) return null;\n  var lo=arr[0][key], hi=arr[0][key], i;\n  for(i=1;i<arr.length;i++){ if(arr[i][key]<lo) lo=arr[i][key]; if(arr[i][key]>hi) hi=arr[i][key]; }\n  if(!lo) return null;\n  return r2((hi-lo)/lo*100);\n}\nfunction qyMono(arr,key,dir){\n  var i;\n  if(!arr||arr.length<2) return false;\n  for(i=1;i<arr.length;i++){\n    if(dir===1 && !(arr[i][key]>arr[i-1][key])) return false;\n    if(dir===-1 && !(arr[i][key]<arr[i-1][key])) return false;\n  }\n  return true;\n}\n/* ===== _t_p4.js ===== */\n// ===== 38 types registry =====\nvar QY_META=[\n  {c:\"A1\",g:\"A\",n:\"强势上行\"},\n  {c:\"A2\",g:\"A\",n:\"温和上行\"},\n  {c:\"A3\",g:\"A\",n:\"上行中继\"},\n  {c:\"A4\",g:\"A\",n:\"弱势下行\"},\n  {c:\"A5\",g:\"A\",n:\"加速下行\"},\n  {c:\"A6\",g:\"A\",n:\"横盘震荡\"},\n  {c:\"B1\",g:\"B\",n:\"高位滞涨\"},\n  {c:\"B2\",g:\"B\",n:\"低位企稳\"},\n  {c:\"B3\",g:\"B\",n:\"通道上沿\"},\n  {c:\"B4\",g:\"B\",n:\"通道下沿\"},\n  {c:\"B5\",g:\"B\",n:\"破位下杀\"},\n  {c:\"B6\",g:\"B\",n:\"突破回踩\"},\n  {c:\"C1\",g:\"C\",n:\"放量上攻\"},\n  {c:\"C2\",g:\"C\",n:\"缩量回调\"},\n  {c:\"C3\",g:\"C\",n:\"放量下杀\"},\n  {c:\"C4\",g:\"C\",n:\"缩量上行\"},\n  {c:\"C5\",g:\"C\",n:\"量价背离\"},\n  {c:\"C6\",g:\"C\",n:\"异常放量\"},\n  {c:\"D1\",g:\"D\",n:\"严重超跌\"},\n  {c:\"D2\",g:\"D\",n:\"短线急跌\"},\n  {c:\"D3\",g:\"D\",n:\"超跌反弹\"},\n  {c:\"D4\",g:\"D\",n:\"跌势衰竭\"},\n  {c:\"E1\",g:\"E\",n:\"双顶\"},\n  {c:\"E2\",g:\"E\",n:\"V型反转\"},\n  {c:\"E3\",g:\"E\",n:\"圆弧顶底\"},\n  {c:\"E4\",g:\"E\",n:\"三重顶底\"},\n  {c:\"E5\",g:\"E\",n:\"头肩顶底\"},\n  {c:\"E6\",g:\"E\",n:\"三角收敛\"},\n  {c:\"E6b\",g:\"E\",n:\"下降通道\"},\n  {c:\"E6u\",g:\"E\",n:\"上升通道\"},\n  {c:\"E7\",g:\"E\",n:\"旗形楔形\"},\n  {c:\"F1\",g:\"F\",n:\"量增价平\"},\n  {c:\"F2\",g:\"F\",n:\"地量见底\"},\n  {c:\"F3\",g:\"F\",n:\"天量见顶\"},\n  {c:\"G1\",g:\"G\",n:\"套牢区压制\"},\n  {c:\"G2\",g:\"G\",n:\"密集成交区\"},\n  {c:\"G3\",g:\"G\",n:\"支撑有效\"},\n  {c:\"H1\",g:\"H\",n:\"数据不足\"}\n];\n/* ===== _t_p5.js ===== */\n/* ---- A组：趋势(6) / B组：位置(6) ---- */\nfunction qyAB(ctx,out){\n var P=ctx.P,ma5=ctx.ma5,ma10=ctx.ma10,ma20=ctx.ma20,ma60=ctx.ma60;\n var c5=ctx.c5,c10=ctx.c10,c20=ctx.c20,pctA=ctx.pctA;\n var r20=ctx.rng20,r60=ctx.rng60,bars=ctx.bars,bins=ctx.cost.bins;\n var bull=ma5>ma10&&ma10>ma20&&ma20>ma60;\n var bear=ma5<ma10&&ma10<ma20&&ma20<ma60;\n var rng20p=r20.hi>0?(r20.hi-r20.lo)/P*100:0;\n\n out.A1= T(bull&&c20>=8&&pctA<5,\"均线多头，20日涨\"+r2(c20)+\"%\");\n out.A2= T(bull&&c20>0&&c20<8,\"均线多头，20日涨\"+r2(c20)+\"%\");\n out.A3= T(bull&&c10>0&&c5<0,\"10日涨\"+r2(c10)+\"% 但5日回\"+r2(c5)+\"%\");\n out.A4= T(bear&&c20<0&&P<ma20,\"均线空头，20日跌\"+r2(c20)+\"%，价在MA20下\");\n out.A5= T(bear&&c5<=-6&&c5<c20,\"5日跌\"+r2(c5)+\"% 快于20日\"+r2(c20)+\"%\");\n out.A6= T(Math.abs(c20)<4&&rng20p>0&&rng20p<15,\"20日振幅\"+r2(rng20p)+\"%，20日涨\"+r2(c20)+\"%\");\n\n out.B1= T(r60.hi>0&&P>=r60.lo+(r60.hi-r60.lo)*0.8&&c20<0,\"60日区间上沿且20日转跌\");\n out.B2= T(r60.hi>0&&P<=r60.lo+(r60.hi-r60.lo)*0.2&&c10>-3&&c5>0,\"60日区间下沿且5日转正\");\n out.B3= T(r20.hi>r20.lo&&(r20.hi-P)/P*100<2&&c5>0,\"距20日高\"+r2(r20.hi)+\"仅\"+r2((r20.hi-P)/P*100)+\"%\");\n out.B4= T(r20.hi>r20.lo&&(P-r20.lo)/P*100<3&&c5<0,\"距20日低\"+r2(r20.lo)+\"仅\"+r2((P-r20.lo)/P*100)+\"%\");\n var nbl=0;\n for(var i=bars.length-5;i<bars.length-1;i++){ if(i>0&&bars[i].c<r20.lo){ nbl++; } }\n out.B5= T(nbl>=1&&c5<=-4,\"近5日有\"+nbl+\"根收在20日低\"+r2(r20.lo)+\"下方\");\n var pbr=null;\n if(r20.hi>r20.lo){\n  for(var j=bars.length-6;j<bars.length-1;j++){\n   if(j>20){ var rg=qyRange(bars.slice(0,j+1),20); if(bars[j].c>rg.hi&&rg.hi>0){ pbr=rg.hi; } }\n  }\n }\n out.B6= T(!!pbr&&Math.abs(P-pbr)/pbr*100<3,\"回踩前突破位\"+r2(pbr));\n return out;\n}\n/* ===== _t_p6.js ===== */\n/* ---- C组：量能(6) / D组：跌幅(4) ---- */\nfunction qyCD(ctx,out){\n var P=ctx.P,bars=ctx.bars,c1=ctx.c1,c5=ctx.c5,c10=ctx.c10,c20=ctx.c20;\n var vr5=ctx.vr5,vr20=ctx.vr20,ma20=ctx.ma20,ma60=ctx.ma60,pctA=ctx.pctA;\n var r20=ctx.rng20,bins=ctx.cost.bins;\n var n5Amp=0,n5max=0,n5min=0;\n for(var i=bars.length-5;i<bars.length;i++){ if(i<0)continue; if(n5max===0||bars[i].h>n5max)n5max=bars[i].h; if(n5min===0||bars[i].l<n5min)n5min=bars[i].l; }\n n5Amp=n5min>0?(n5max-n5min)/n5min*100:0;\n var upC=c5>0,dnC=c5<0;\n\n out.C1= T(upC&&vr5>=1.3&&c5>=3,\"5日涨\"+r2(c5)+\"%，量比\"+r2(vr5)+\" 放量上攻\");\n out.C2= T(dnC&&vr5<=0.8&&c5>-5,\"回踩缩量，量比\"+r2(vr5)+\"，5日跌\"+r2(c5)+\"%\");\n out.C3= T(dnC&&vr5>=1.3&&c5<=-3,\"5日跌\"+r2(c5)+\"%，量比\"+r2(vr5)+\" 放量下杀\");\n out.C4= T(upC&&vr5<=0.8,\"缩量上行，量比\"+r2(vr5)+\"，5日涨\"+r2(c5)+\"%\");\n var dv=0;\n for(var k=bars.length-5;k<bars.length;k++){ if(k<1)continue; var pc=bars[k-1].c; if(pc>0){ var e=(bars[k].c-pc)/pc*100; dv+= e<0? e : 0; } }\n out.C5= T(upC===false&&dv<=-6&&vr5>=1.0,\"5日累跌\"+r2(dv)+\"%，价格新低但量未缩(\"+r2(vr5)+\")\");\n var mx=0,mxAvg=0;\n for(var m=bars.length-20;m<bars.length;m++){ if(m<0)continue; if(bars[m].v>mx){ mx=bars[m].v; mxAvg=bars[m].c; } }\n out.C6= T(mx>0&&vr5>=2.0,\"5日量比\"+r2(vr5)+\"，单日最大量\"+Math.round(mx/10000)+\"万\");\n\n out.D1= T(c20<=-20&&P<ma60,\"20日跌\"+r2(c20)+\"%，价在MA60下，严重超跌\");\n out.D2= T(c5<=-10,\"5日跌\"+r2(c5)+\"%，短线急跌\");\n out.D3= T(c20<=-12&&c5>=3,\"20日跌\"+r2(c20)+\"% 后5日反弹\"+r2(c5)+\"%\");\n out.D4= T(c20<=-10&&n5Amp<6&&Math.abs(c5)<3,\"20日跌\"+r2(c20)+\"%，近5日振幅仅\"+r2(n5Amp)+\"% 跌势衰竭\");\n return out;\n}\n/* ===== _t_p7.js ===== */\n/* ---- E组：形态(10) ---- */\nfunction qyE(ctx,out){\n var P=ctx.P,bars=ctx.bars,tops=ctx.tops,bots=ctx.bots,c20=ctx.c20;\n var lH=ctx.lH,lL=ctx.lL,vr5=ctx.vr5;\n var nt=tops.length,nb=bots.length;\n function ex(a){ if(a.length<2) return 99; var mx=-1e9,mn=1e9; for(var i=0;i<a.length;i++){ if(a[i].v>mx)mx=a[i].v; if(a[i].v<mn)mn=a[i].v; } return mn>0?(mx-mn)/mn*100:99; }\n\n var dbl=nt>=2&&ex([tops[nt-1],tops[nt-2]])<=5;\n out.E1= T(dbl&&P<tops[nt-1].v&&P<tops[nt-2].v,\"双顶间距\"+r2(ex([tops[nt-1],tops[nt-2]]))+\"%，价已回落\");\n\n out.E2= T(!!lH&&!!lL&&lH.i>lL.i&&P>=lL.v&&(lH.v-lL.v)/lL.v*100>=5,\"先跌至\"+r2(lL.v)+\"再涨至\"+r2(lH.v)+\"，现价\"+r2(P)+\"守在前低上方\");\n\n var arcTop=false,arcBot=false;\n if(nt>=3){ var t3=[tops[nt-3],tops[nt-2],tops[nt-1]]; var mid=Math.abs(t3[1].v-t3[0].v)+Math.abs(t3[2].v-t3[1].v); if(mid>0){ var lin=(t3[2].v-t3[0].v)/2; arcTop=(mid>0&&Math.abs(lin)<Math.abs(t3[1].v-t3[0].v)*0.4); } }\n if(nb>=3){ var b3=[bots[nb-3],bots[nb-2],bots[nb-1]]; var mid2=Math.abs(b3[1].v-b3[0].v)+Math.abs(b3[2].v-b3[1].v); if(mid2>0){ var lin2=(b3[2].v-b3[0].v)/2; arcBot=(mid2>0&&Math.abs(lin2)<Math.abs(b3[1].v-b3[0].v)*0.4); } }\n out.E3= T(arcTop||arcBot,(arcTop?\"三峰走弧顶状\":\"\")+(arcBot?\"三谷走弧底状\":\"\"));\n\n var trp1=nt>=3&&ex([tops[nt-1],tops[nt-2],tops[nt-3]])<=5;\n var trp2=nb>=3&&ex([bots[nb-1],bots[nb-2],bots[nb-3]])<=5;\n out.E4= T(trp1||trp2,(trp1?\"近3峰极差\"+r2(ex([tops[nt-1],tops[nt-2],tops[nt-3]]))+\"%\":\"\")+(trp2?\"近3谷极差\"+r2(ex([bots[nb-1],bots[nb-2],bots[nb-3]]))+\"%\":\"\"));\n\n var hs=false,why5=\"\";\n if(nt>=3&&nb>=2){ if(tops[nt-1].v>tops[nt-2].v&&tops[nt-2].v<tops[nt-3].v){ hs=true; why5=\"头肩顶：中峰高\"; } }\n if(nb>=3&&nt>=2){ if(bots[nb-2].v<bots[nb-1].v&&bots[nb-2].v<bots[nb-3].v){ hs=true; why5=\"头肩底：中谷最低(\"+r2(bots[nb-2].v)+\")，两肩\"+r2(bots[nb-3].v)+\"/\"+r2(bots[nb-1].v); } }\n out.E5= T(hs,why5||\"峰谷未成头肩结构\");\n\n var pkd=nt>=2&&tops[nt-1].v<tops[nt-2].v,pgd=nb>=2&&bots[nb-1].v<bots[nb-2].v;\n var pku=nt>=2&&tops[nt-1].v>tops[nt-2].v,pgu=nb>=2&&bots[nb-1].v>bots[nb-2].v;\n out.E6= T(pkd&&pgu,\"峰降\"+r2((tops.length&&nt>=2)?(tops[nt-1].v-tops[nt-2].v)/tops[nt-2].v*100:0)+\"%且谷升，收敛三角\");\n out.E6b= T(pkd&&pgd,\"峰降且谷降，下降通道\");\n out.E6u= T(pku&&pgu,\"峰升且谷升，上升通道\");\n\n var poleAmp=0;\n if(bars.length>=30){ var pm=0,pn=1e9; for(var i=bars.length-30;i<bars.length-15;i++){ if(i<0)continue; if(bars[i].h>pm)pm=bars[i].h; if(bars[i].l<pn)pn=bars[i].l; } if(pn>0&&pm>0)poleAmp=(pm-pn)/pn*100; }\n var n6m=0,n6n=1e9;\n for(var j=bars.length-6;j<bars.length;j++){ if(j<0)continue; if(bars[j].h>n6m)n6m=bars[j].h; if(bars[j].l<n6n)n6n=bars[j].l; }\n var amp6=n6n>0?(n6m-n6n)/n6n*100:0;\n var flag=(Math.abs(ctx.c5)>=6||Math.abs(ctx.c10)>=12)&&poleAmp>0&&amp6<poleAmp*0.5&&amp6<8;\n out.E7= T(flag,\"5日\"+r2(ctx.c5)+\"%/10日\"+r2(ctx.c10)+\"%，旗面振幅\"+r2(amp6)+\"% vs 杆\"+r2(poleAmp)+\"%\");\n return out;\n}\n/* ===== _t_p8.js ===== */\n/* ---- F/G/H组 + 总调度 ---- */\nfunction qyFGH(ctx,out){\n var P=ctx.P,bars=ctx.bars,c5=ctx.c5,c20=ctx.c20,vr5=ctx.vr5,vr20=ctx.vr20;\n var cost=ctx.cost,bins=cost.bins,r20=ctx.rng20,r60=ctx.rng60,tops=ctx.tops;\n var n=bars.length;\n var vLast20=0; for(var i=Math.max(0,n-20);i<n;i++) vLast20+=bars[i].v;\n var vAvg20=vLast20/20;\n var amp20=r20.hi>0?(r20.hi-r20.lo)/P*100:0;\n\n out.F1= T(amp20<12&&vr20>=1.2&&Math.abs(c20)<5,\"20日振幅\"+r2(amp20)+\"%，量比\"+r2(vr20)+\" 量增价平\");\n\n var minV=1e18,minI=-1;\n for(var j=Math.max(0,n-20);j<n;j++){ if(bars[j].v<minV){ minV=bars[j].v; minI=j; } }\n var dv0=vAvg20>0?minV/vAvg20:1;\n out.F2= T(minI>=0&&dv0<=0.5&&amp20<15,\"20日最低量\"+Math.round(minV/10000)+\"万，仅为均量\"+r2(dv0*100)+\"%，地量\");\n\n var maxV=0,maxI=-1;\n for(var k=Math.max(0,n-20);k<n;k++){ if(bars[k].v>maxV){ maxV=bars[k].v; maxI=k; } }\n var dv1=vAvg20>0?maxV/vAvg20:0;\n out.F3= T(maxI>=0&&dv1>=2.5&&maxI>=n-3&&c5<0,\"近3日天量\"+Math.round(maxV/10000)+\"万(\"+r2(dv1)+\"倍)\"+\"，5日跌\"+r2(c5)+\"%\");\n\n var bandHi=0,bandLo=0,bandW=0;\n var dens=[],dmax=0;\n for(var q=0;q<bins.length;q++){ if(bins[q].pct>dmax){ dmax=bins[q].pct; } }\n for(var q2=0;q2<bins.length;q2++){ if(dmax>0&&bins[q2].pct>=5){ dens.push(bins[q2]); } }\n if(dens.length){ bandLo=dens[0].lo; bandHi=dens[dens.length-1].hi; bandW=bandLo>0?(bandHi-bandLo)/bandLo*100:0; }\n\n var above=bandHi>0&&P<bandHi; \n out.G1= T(above&&bandW>=6&&c20<=0,\"密集区\"+r2(bandLo)+\"~\"+r2(bandHi)+\"(\"+r2(bandW)+\"%)在现价上方，套牢压制\");\n\n var inBand=bandHi>0&&P>=bandLo&&P<=bandHi;\n var densePct=dmax;\n out.G2= T(inBand&&bandW>=4&&densePct>=5,\"现价\"+r2(P)+\"落在成交额密集区\"+r2(bandLo)+\"~\"+r2(bandHi)+\"，峰值占比\"+r2(densePct)+\"%\");\n\n var nearL=r60.hi>0&&Math.abs(P-r60.lo)/P*100<3&&c5>=0;\n out.G3= T(nearL,\"贴近60日低\"+r2(r60.lo)+\"且5日不再下跌，支撑有效\");\n\n out.H1= T(false,\"K线充足，不使用降级判据\");\n return out;\n}\n/* ===== _t_p9.js ===== */\n/* ---- 总调度 qyTypes ---- */\nfunction qyTypes(bars){\n if(!bars||bars.length<60) return [{code:\"H1\",name:\"数据不足\",hit:true,why:\"K线\"+(bars?bars.length:0)+\"根，不足60根\"}];\n var n=bars.length,P=bars[n-1].c;\n var pk=qyPeaks(bars,3);\n var tops=qyTops(pk,3),bots=qyBots(pk,3);\n var r20=qyRange(bars,20),r60=qyRange(bars,60);\n var atr=qyATR(bars,14);\n var cost=qyCost(bars,120);\n var ctx={bars:bars,P:P,tops:tops,bots:bots,\n  lH:tops.length?tops[tops.length-1]:null,\n  lL:bots.length?bots[bots.length-1]:null,\n  ma5:qyMA(bars,5),ma10:qyMA(bars,10),ma20:qyMA(bars,20),ma60:qyMA(bars,60),\n  atr:atr,pctA:atr&&P?atr/P*100:0,\n  rng20:r20,rng60:r60,r61:r60,\n  vr5:qyVR(bars,5,60),vr20:qyVR(bars,20,60),\n  c1:qyChg(bars,1),c5:qyChg(bars,5),c10:qyChg(bars,10),c20:qyChg(bars,20),\n  cost:cost,gaps:qyGaps(bars,20)};\n var out={},hits=[];\n var T=function(v,why){ return {hit:!!v,why:why||\"\"}; };\n ctx.T=T;\n qyAB(ctx,out); qyCD(ctx,out); qyE(ctx,out); qyFGH(ctx,out);\n var i,m;\n for(i=0;i<QY_META.length;i++){\n  m=QY_META[i]; var o=out[m.c];\n  hits.push({code:m.c,name:m.n,hit:o?o.hit:false,why:o?o.why:\"未实现\"});\n }\n return hits;\n}\n\n\nvar api = { types: qyTypes, QY_META: QY_META, classify: classify, conclude: conclude, render: renderText, run: run, TABLE: TABLE, FORMULA: \"pos|vol|form\" };\nvar QY_L2 = api;";

var __TAG3_SRC = "function _stcPos(k){ if(k===\"low\") return \"ok\"; if(k===\"mid\") return \"near\"; if(k===\"high\") return \"bad\"; return \"mute\"; }\nfunction _stcVol(k){ if(k===\"normal\") return \"ok\"; if(k===\"heavy\") return \"near\"; if(k===\"thin\") return \"bad\"; return \"mute\"; }\nfunction _stcForm(k){ if(k===\"strong\") return \"ok\"; if(k===\"flat\") return \"near\"; if(k===\"spike\"||k===\"weak\") return \"bad\"; return \"mute\"; }\nfunction _qyTag3(c){\n  /* [TAG-ONE] C 方案: 只输出一个最该注意的段, 优先级 形态 > 量能 > 位置 */\n  if(!c) return null;\n  var p=c.pos, v=c.vol, f=c.form;\n  var fk=(f && f.key)?String(f.key):\"\";\n  if(fk===\"spike\"||fk===\"weak\") return [{ t: String((f&&f.label)||fk), c: _stcForm(fk) }];\n  var vk=(v && v.key)?String(v.key):\"\";\n  if(vk===\"heavy\"||vk===\"thin\") return [{ t: String((v&&v.label)||vk), c: _stcVol(vk) }];\n  var pk=(p && p.key)?String(p.key):\"\";\n  if(pk===\"high\"||pk===\"low\") return [{ t: String((p&&p.label)||pk), c: _stcPos(pk) }];\n  /* 三轴全无法识别 -> 不伪装成正常, 交回 stateTxt */\n  if(pk!==\"mid\" && vk!==\"normal\" && fk!==\"strong\" && fk!==\"flat\") return null;\n  return [{ t: \"正常\", c: \"ok\" }];\n}\nfunction _qyTag3Html(st){\n  /* [TAG-ONE] 只渲染 _qyTag3 给出的那一个段; 无数据时回退 stateTxt */\n  var a = (st && st.tag3) ? st.tag3 : null;\n  if(!a || !a.length) return esc((st && (st.stateTxt || st.state)) || \"--\");\n  var h = \"\";\n  for(var i=0;i<a.length;i++){\n    h += \"<span class='\" + (a[i].c || \"mute\") + \"'>\" + esc(a[i].t) + \"</span>\";\n    if(i < a.length-1) h += \" \";\n  }\n  return h;\n}";   /* [FIX-TAG3HTML] 含 _stcPos/_stcVol/_stcForm/_qyTag3/_qyTag3Html, 页面侧 renderStruct 需要 _qyTag3Html */
/* [L3-ASYNC-INJECT] _QY_FLOW_CACHE/_QY_FLOW_INFLY 是对象, refs 的 toString 机制带不过去,
   与 __ACCT_SRC / __L1L2_SRC / __TAG3_SRC 同一先例, 直接以源码文本注入。 */
var __QYFLOW_SRC = "var _QY_FLOW_CACHE = {};\nvar _QY_FLOW_INFLY = {};";
/* [FIX-SCOPE] _qyTag3 会在页面侧被调用, 必须作为源码文本注入, 不能只存在于宿主作用域 */
function buildCalcSource() {
  // 不用 eval: 显式引用表, 避免严格作用域下取不到函数
  // 注意: fn.toString() 只带函数自身源码, 不带它调用的外部辅助函数。
  // 因此这里必须列出【依赖闭包】, 否则页面里会出现 sma is not defined。
  // 闭包由 dep.js 自动扫出(roots=14 导出函数 -> closure=29), 改动计算层后须重跑。
  var refs = [
    // ===== 启运 L1/L2 两层内核 + 启运决策层(2026-11 全量补齐) =====
    // 三类职责: ①基础工具 ②结构计算器(笔/中枢/二次回调) ③关键位与裸K验真 ④买点与仓位
    // 旧 v0.6 规则引擎(state_L1/qyRankV6/buyUsable/posCalc/holdAdvice/qy_size/
    //   qyDecisionTxt/detect_gap/pos_size/realStop/t1Locked/stopByBuyNo/
    //   detect_bottom_fractal/is_pinbar) 确已删除, 不得再出现在此表。
    // 但 qyKeyLevel/qyConfirmBuy/qyKeyLevelSell/qyConfirmSell/qyStopOf 是启运新写的
    //   关键位与裸K验真函数(2026-11 落地), 必须在此表内, 否则页面侧报 xxx is not defined。
    // --- 基础工具 ---
    avg, pysum, sma, atr, round, fx, ymd, todayYmd,
    // --- 结构计算器: 笔 -> 中枢 -> 二次回调 ---
    find_bi, find_zhongshu, secondary_pullback,
    // --- 关键位与裸K验真 (启运决策层: 结构位 -> 裸K到位确认 -> 股数反推) ---
    qyGapList, qyVAvg, qyRoundStep, qyKeyScore,
    /* [MISS-MEDIAN] 窗口半宽反推: qyKeyLevel/qyKeyLevelSell 内部依赖, 必须一并注入 */
    qyMissStat,
    qyKeyLevel, qyConfirmBuy, qyKeyLevelSell, qyConfirmSell, qyStopOf,
    /* [VOL-RANGE v2] 波动区间与失守率: 供 scan_buys 止损联动(halfMax>10% 淘汰) 与页面展示 */
    qyVolRange, qyVolMiss,
    // --- 买点与仓位计算器 (唯一生产 rank 与股数的地方) ---
    scan_buys, qyPlanV05, prevHighs, qyCostTp, qyTpPlan,
    /* [FVG-INJECT] qyPlanV05 的依赖漏注入导致页面侧整函数抛 ReferenceError:
       ① qyScoreLadder(794) / qyResistLadder(804) 在 FVG 段之前调用, 缺一个就整条链断,
          packWeb 的 catch 把异常吞成 [] / '', 页面外观上只是"FVG 无";
       ② qyFVG(1010) / qyFVGAt(1017) 同样缺失, typeof 检查恒 false。
       四者均自包含或依赖已在表内(依赖 atr/qyKeyLevel/qyMissStat/qyVAvg/qyKeyScore), 一并注入。 */
    qyScoreLadder, qyResistLadder, qyFVG, qyFVGAt,
    /* [QUALITY-INJECT] 第二层隐式依赖: qyResistLadder 在 653/689 行【无 typeof 保护】地
       直接调用 qyQuality(...), 该函数不在 refs 表 -> 页面侧必抛 ReferenceError ->
       被 qyResistLadder 自身 720 行的 catch(e){ return empty; } 静默吞成 {cands:[]},
       于是 _up 恒为空、tpScore1/tpScore2 恒 null、scoreLadder 恒 n=0。
       表象只有"止盈评分位不显示", 与 FVG 那次是同一类病: catch 把 ReferenceError 伪装成空结果。
       qyQuality 内部十因子等权, 依赖 9 个因子函数, 必须整组注入才算真补齐。
       因子闭包已核: 除 round(已在表内) 外无其它外部函数依赖。 */
    qyQuality,
    qyTouchStat, qyAgeDecay, qyVolAtKey, qyBelowHard,
    qxKeyDensity, qxMultiTf, qxWickReject, qxSqueeze, qxVolDiverge,
    /* [SCORE-INJECT] 止损/止盈打分函数: 调用点(928/945/950)均有 typeof 保护,
       缺函数时保护不通过 -> stopScore/stopScoreTag/stopScoreSrc 恒空。一并补入。 */
    /* [L3-UNIT-FIX2] qyFlowL3 的 detail 改为调 qyFlowVol(股->万/股), 该函数必须一并注入,
       否则页面侧抛 ReferenceError 被 qyFlowL3 的 catch 吞成「判级异常」, L3 又变未判。 */
    qyStopScore, qxStopScore, qxTpScore, qyFlowText, qyFlowVol,
    /* [L3-ASYNC-INJECT] 页面侧 hsCompute 要自己 await qyFlowAsync(code) 取 L3 逐笔;
       该函数及其整条取数链此前不在本表 -> 页面抛 ReferenceError: Can't find variable: qyFlowAsync,
       被 hsCompute 的 catch 捕获后只显示「异常」。依赖闭包已逐个静态核过:
         qyFlowAsync -> _QY_FLOW_CACHE/_QY_FLOW_INFLY(源码文本注入) + qyFlowFetch
         qyFlowFetch -> QY_FLOW_ON/qyFlowSecid/QY_FLOW_NUM/QY_FLOW_TIMEOUT/UA/
                        qyFlowGBKDetect/qyFlowParseSina/flowStats/qyFlowL3
         flowStats   -> QY_FLOW_BIG_LOT/QY_FLOW_BUY_MIN_PCT/QY_FLOW_FAKE_ORD/QY_FLOW_FAKE_NET_RATIO
         qyFlowL3    -> QY_FLOW_ON + qyFlowVol(已在表内)
       三个底层(qyFlowSecid/qyFlowGBKDetect/qyFlowParseSina)自包含, 仅用 QY_FLOW_NEUTRAL_CUT。
       注意 flowStats / qyFlowL3 本身此前也漏在表外, 一并补入。 */
    qyFlowSecid, qyFlowGBKDetect, qyFlowParseSina, flowStats, qyFlowL3, qyFlowFetch, qyFlowAsync,
    /* [L3-EM] 东财逐笔链路: 取址/解析/三层统计/三层判级 */
    qyFlowSecidEM, qyFlowParseEM, flowStats3, qyFlowL3x, qyFlowVol,
    // --- 风控辅助 ---
    _rkStep, _rkRr, qyIsUp,
    // --- 页面渲染入口 ---
    packWeb, hsSecid, fillPos
  ];

  // 模块级配置常量: 计算层函数会读它们, 必须一并注入页面
  var consts = [
    'var _FILTER = ' + (typeof _FILTER !== 'undefined' ? (_FILTER ? 'true' : 'false') : 'true') + ';',
    'var HOLD_NEAR = ' + (typeof HOLD_NEAR !== 'undefined' ? HOLD_NEAR : 0.02) + ';',
    // [A2] v0.6 的 QY_STOP_MIN_PCT / QY_STOP_MAX_PCT / QY_RR_MIN / QY_RISK_PER_TRADE
    //      只为已删除的 qy_size 服务, 一并移除; 单笔风险口径改由 QY_RISK_PCT 单一口径承载
    'var QY_RISK_PCT = ' + (typeof QY_RISK_PCT !== 'undefined' ? QY_RISK_PCT : 0.02) + ';   /* 单笔风险 = 当前总资产 x 2% */',
    /* [L3-CONST-INJECT] 逐笔判级常量: qyFlowL3/flowStats 在页面侧执行, 缺这些常量会直接抛
       ReferenceError(本机已实际踩过: QY_FLOW_BUY_MIN_PCT is not defined), 必须显式下发。 */
    'var QY_FLOW_ON = ' + (typeof QY_FLOW_ON !== 'undefined' ? QY_FLOW_ON : true) + ';',
    'var QY_FLOW_BIG_LOT = ' + (typeof QY_FLOW_BIG_LOT !== 'undefined' ? QY_FLOW_BIG_LOT : 50000) + ';',
    'var QY_FLOW_BUY_MIN_PCT = ' + (typeof QY_FLOW_BUY_MIN_PCT !== 'undefined' ? QY_FLOW_BUY_MIN_PCT : 55) + ';',
    'var QY_FLOW_FAKE_LOT = ' + (typeof QY_FLOW_FAKE_LOT !== 'undefined' ? QY_FLOW_FAKE_LOT : 200000) + ';',
    'var QY_FLOW_FAKE_ORD = ' + (typeof QY_FLOW_FAKE_ORD !== 'undefined' ? QY_FLOW_FAKE_ORD : 50) + ';',
    /* [L3-FAKE-FIX] 页面侧 flowStats 也要读这个新常量, 不下发就会 ReferenceError */
    'var QY_FLOW_FAKE_NET_RATIO = ' + (typeof QY_FLOW_FAKE_NET_RATIO !== 'undefined' ? QY_FLOW_FAKE_NET_RATIO : 0.10) + ';',
    'var QY_FLOW_NEUTRAL_CUT = ' + JSON.stringify(typeof QY_FLOW_NEUTRAL_CUT !== 'undefined' ? QY_FLOW_NEUTRAL_CUT : '145700') + ';' ,
    /* [L3-DENS-INJECT] + 真机踩过: Can't find variable: QY_FLOW_DENS_MIN。
       qyFlowL3x 在 refs 表内被 toString 注入页面, 但其内部 2164/2168 行比较用的
       QY_FLOW_DENS_MIN 从未下发 -> 页面侧整函数抛 ReferenceError。与 QY_FLOW_BUY_MIN_PCT
       / qyFlowAsync 是同一种病。此处显式下发, 默认值须与宿主 L2023 的 15000 一致。 */
    'var QY_FLOW_DENS_MIN = ' + (typeof QY_FLOW_DENS_MIN !== 'undefined' ? QY_FLOW_DENS_MIN : 15000) + ';',
    /* [L3-ASYNC-CONST] qyFlowFetch 在页面侧直接读这三个, 不下发就是下一个 ReferenceError:
       UA(取数 User-Agent) / QY_FLOW_NUM(单次笔数) / QY_FLOW_TIMEOUT(超时秒)。 */
    'var UA = ' + JSON.stringify(typeof UA !== 'undefined' ? UA : 'Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15') + ';',
    'var QY_FLOW_NUM = ' + (typeof QY_FLOW_NUM !== 'undefined' ? QY_FLOW_NUM : 6000) + ';',
    'var QY_FLOW_TIMEOUT = ' + (typeof QY_FLOW_TIMEOUT !== 'undefined' ? QY_FLOW_TIMEOUT : 4) + ';' ,
    /* [L3-EM] 东财逐笔链路常量: qyFlowFetch/flowStats3 在页面侧也读它们 */
    'var QY_FLOW_EM_ON = ' + (typeof QY_FLOW_EM_ON !== 'undefined' ? (QY_FLOW_EM_ON ? 'true' : 'false') : 'true') + ';',
    'var QY_FLOW_EM_POS = ' + (typeof QY_FLOW_EM_POS !== 'undefined' ? QY_FLOW_EM_POS : 5000) + ';',
    'var QY_FLOW_L2_LOTS = ' + JSON.stringify(typeof QY_FLOW_L2_LOTS !== 'undefined' ? QY_FLOW_L2_LOTS : [300, 500, 1000, 2000]) + ';'
  ];
  var out = consts.concat([]);
  // 账户层: ACCT 是 IIFE 变量不是函数, refs 机制带不过去, 直接把源码文本灌进页面
  out.push(__ACCT_SRC);
  // [A2] 启运 L1/L2 内核: QY_L1/QY_L2 同为对象, refs 机制带不过去, 同样以源码文本灌入
  out.push(__L1L2_SRC);
  out.push(__TAG3_SRC);   /* [FIX-SCOPE] 页面侧 hsCompute 要自己算 tag3, 依赖 _stcPos/Vol/Form + _qyTag3 */
  out.push(__QYFLOW_SRC);   /* [L3-ASYNC-INJECT] qyFlowAsync 的缓存对象, 必须早于 refs 循环注入 */
  for (var i = 0; i < refs.length; i++) {
    var fn = refs[i];
    if (typeof fn === 'function') out.push(fn.toString());
  }
  return out.join('\n');
}

function packWeb(ctx) {
  var price = ctx.price || 0;
  var zs = ctx.zs;
  var st = ctx.st || {};
  var pos = ctx.pos || {};
  var rank = ctx.rank || [];
  var L2 = ctx.L2 || (ctx.l2 || null);   /* [A2] 启运第二层结论, 由宿主注入; 缺失时降级为不显示 */

  /* [A2] 买点可用性判定(纯展示层, 不参与任何交易规则):
     旧 v0.6 决策层的 buyUsable 已删除; showTable 回退路径(1153 行)内另有一份同名的纯展示判定,
     仅供 iOS 原生表格降级时使用, 与本函数的 _usable 语义等价但互不调用。这里只按"能否真的下单"两态展示:
       ① 记录被禁用/无触发价/已错过 -> 不可用
       ② shares>0 -> 可下单
       ③ shares<=0 但结构未被否决 -> 结构成立但被占/待资金(仅观察区)
     不再做"向下型破止损/向上型追高"那套旧口径淘汰, 那是旧决策层的职责, 已随 L2 取代。 */
  function _usable(r, onlyStruct) {
    if (!r) return false;
    if (!(r.trig > 0)) return false;
    if (r.state === "已错过") return false;
    /* [FIX-ENREASON] 因风控被判死的档(如止损距离超 10% 上限) shares 已被账户层清零且 enabled=false,
       但它不是"结构不成立", 而是"结构成立但被规则拦"。仅观察层(onlyStruct=true)放行它,
       让它带着 enReason 进观察区; 可下单层(onlyStruct=false)仍严格要求 enabled!==false 且 shares>0。 */
    if (r.enabled === false) {
      if (!onlyStruct) return false;
      return (r.enReason && String(r.enReason).length) ? true : false;
    }
    if (onlyStruct) return (r.shares > 0) || (r.structOk !== false);
    return (r.shares > 0);
  }

  // ---- 价格地图价位 ----
  var levels = [];
  // [C-ZS-4] 失效中枢不再画成当前有效支撑/压力: tone 降级为 zsOff, 标签带失效说明
  var _zsOff = !!(zs && zs.valid === false);
  var _zsT = _zsOff ? 'zsOff' : 'zs';
  var _zsTag = _zsOff ? ('(已' + (zs.zsState === 'up' ? '上破' : (zs.zsState === 'down' ? '下破' : '偏离')) + (zs.distPct > 0 ? (' ' + Math.round(zs.distPct * 100) + '%') : '') + ', 失效)') : '';
  if (zs && zs.zd > 0) levels.push({ p: zs.zd, label: '中枢下沿' + _zsTag, tone: _zsT, kind: 'zs' });
  if (zs && zs.zg > 0) levels.push({ p: zs.zg, label: '中枢上沿' + _zsTag, tone: _zsT, kind: 'zs' });
  if (st.ma5 > 0)  levels.push({ p: st.ma5,  label: 'MA5',  tone: 'ma', kind: 'ma' });
  if (st.ma10 > 0) levels.push({ p: st.ma10, label: 'MA10', tone: 'ma', kind: 'ma' });
  if (st.ma20 > 0) levels.push({ p: st.ma20, label: 'MA20', tone: 'ma', kind: 'ma' });
  /* [V05-REF-LINE] 空仓参考线: 仅无持仓时, 从已排序买点表取最靠前一条, 画“若买·触发/若买·止损”。
     性质是测算参考, 非档位信号。只在 L2 回避/不做(档位线本身不画)时补位, 避免与“档位触发/档位止损”同价重叠。
     不改买点表与顶部横幅。 */
  /* [FIX-REF-LINE-2] 判断本次是否已生成档位线, 用于决定要不要画若买参考线 */
  function _levelsHasTier(arr) {
    for (var _li = 0; _li < arr.length; _li++) {
      if (arr[_li] && (arr[_li].kind === 'bt' || arr[_li].kind === 'bs')) return true;
    }
    return false;
  }
  var _l2Block = !!(L2 && (L2.grade === "回避" || L2.grade === "不做"));
  /* [FIX-REF-LINE-2] 档位线已恢复在回避态照画(见 FIX-CONTRA-2), 若买·触发/止损不再补位,
     否则每条档位会多出两条同价参考线, 图面反而更乱。保留该段仅在「档位线一条都没生成」时兜底。
     故前置条件增加 _levelsHasTier: 本次已画过档位触发/止损则不补位。 */
  if (!pos.hold && _l2Block && !_levelsHasTier(levels)) {
    var _refR = null;
    for (var _ri = 0; _ri < rank.length; _ri++) {
      var _rr2 = rank[_ri];
      if (!_rr2) continue;
      if (_rr2.enabled === false) continue;
      if (!(_rr2.trig > 0)) continue;
      if (!(_rr2.stop > 0)) continue;
      if (_rr2.state === '已错过') continue;
      _refR = _rr2; break;
    }
    if (_refR) {
      levels.push({ p: _refR.trig, label: '若买·触发', tone: 'ref', kind: 'reft' });
      levels.push({ p: _refR.stop, label: '若买·止损', tone: 'ref', kind: 'refs' });
    }
  }
  /* [V05-REPLACE] 持仓止盈: 三档止盈, 落到图表上只画第一档(最先到的那个)。
     来源 qyPlanV05 的 tps[0], 用当前持仓股数与现价直接算, 不与买点表混。 */
  /* [TIER-STOP] 档位止损接入持仓风控: 买点表同源档位的 stop 是更近一档的结构位,
     比 min(20日最低, 60日高-2.5%) 更早动作, 符合启运"先保命再等结构"的口径。
      取法: 不看 enabled(能不能下单与止损价是否成立无关), 但必须 0 < stop < price(现价已破位的不算);
     多档时取最高者(离现价最近, 最先触发)。结构止损降为最后防线, 不再作主止损。 */
  var _tierStop = 0, _tierStopName = "";
  try {
    if (pos.hold && price > 0) {
      var _structStop = (pos.hold && pos.stop > 0) ? pos.stop : 0;
      for (var _tsI = 0; _tsI < rank.length; _tsI++) {
        var _tsR = rank[_tsI];
        if (!_tsR) continue;
        /* [TIER-VIS] 账户层挡下(enabledByAcct) 不代表档位不存在, 其止损价仍成立, 不得跳过 */
         /* [TIER-VIS-2] stop 是否成立与「能不能下单」无关: 结构层/账户层拦下的档, 其止损价依然有效。
         旧写法 enabled===false 且无 enabledByAcct 就跳过, 导致被 10% 距离上限淘汰的档(如档3) 参与不了 _tierStop。 */
        /* [TIER-NO-IMM] 排除「现价单」档位: 买价等于现价的档是市价推演, 不是挂单, 不参与档位止损 */
        /* [TIER-STOP-NOTRIG] 不再要求本档买价仍在现价上方: 价格跌穿某档买价后, 作废的是这一档的“买”, 那条止损价依然成立。 */
        if (!(_tsR.stop > 0)) continue;
        /* [TIER-STOP-REACH] 止损必须落在现价下方一个"买得起"的距离内; ATR 过大或结构位离得太远时, 那条线只是远处理论位, 不当作主止损。 */
        if (!(_tsR.stop > price * 1e-6 ? (_tsR.stop >= price * (1 - 0.10)) : false)) continue;   /* 距现价 > 10% 的止损不参与 */
        /* [TIER-STOP-FREE] 止损线是否成立只看自己(0<stop<price), 不再要求本档买价仍在现价下方。
           理由: 价格跌破某档挂单买价后, 该档作废的是"买", 不是"这条止损"——4.83 失守时 4.83 才是最近的结构,
           它的止损 4.83 仍是最贴近的防守位, 滤掉它反而只剩远处结构位 4.44。 */
        if (!(_tsR.stop < price)) continue;
        if (!(_tsR.stop > _structStop + 1e-6)) continue;   /* 不比结构止损更近的档不能顶替结构位 */
        if (_tsR.stop > _tierStop) { _tierStop = _tsR.stop; _tierStopName = String(_tsR.name || _tsR.no || ""); }
      }
    }
  } catch (_eTS) { }
  /* 档位止损必须比结构止损更近才算有效; 否则仍按结构止损 */
  /* _structStop 已在循环前声明 */
  var _effStop = _structStop, _effStopWhy = "结构位";
  if (_tierStop > 0 && (!(_structStop > 0) || _tierStop > _structStop + 1e-6)) {
    _effStop = _tierStop;
    _effStopWhy = "档位止损" + (_tierStopName ? ("(" + _tierStopName + ")") : "");
  }
  if (!(_effStop > 0)) { _effStop = 0; _effStopWhy = "未定"; }
  /* [STOP-ABCD] 止损位类别共振评分: 复用买卖两侧同一套候选池与 fscore 口径。
     止损线本身不因分数低而取消(保命优先), 评分只用于告知这条线"有多硬"。
     候选池来源: 买入侧 qyKeyLevel 的 cands(下方支撑全集), 归簇容差 0.5ATR 与 ABCD 一致。 */
  var _stopSc = { score: 0, kinds: [], kindN: 0, n: 0, tag: "", src: "无", near: 0 };
  var _stopScTier = null, _stopScStruct = null;
  try {
    if (typeof qyStopScore === "function" && (_effStop > 0 || _tierStop > 0 || _structStop > 0)) {
      var _A_sc = (typeof atr === "function") ? (atr(ctx.bars || [], 14) || 0) : 0;
      var _tol_sc = _A_sc * 0.5;
      var _cands_sc = [];
      if (typeof qyKeyLevel === "function" && ctx.bars && price > 0) {
        var _kl_sc = qyKeyLevel(ctx.bars, ctx.zs, price);
        if (_kl_sc && _kl_sc.cands) _cands_sc = _kl_sc.cands;
      }
      if (_effStop > 0) _stopSc = qyStopScore(_cands_sc, _effStop, _tol_sc);
      if (_tierStop > 0) _stopScTier = qyStopScore(_cands_sc, _tierStop, _tol_sc);
      if (_structStop > 0) _stopScStruct = qyStopScore(_cands_sc, _structStop, _tol_sc);
    }
  } catch (_eSS) { }
  /* 评分文案: 2 类以上称"共振", 1 类列出类别, 0 类标"孤立" */
  function _stopScTxt(sc) {
    if (!sc || !(sc.kindN > 0)) return "孤立";
    if (sc.kindN > 1) return ("共振 " + sc.tag + " " + sc.score.toFixed(2));
    return ((sc.tag || "单类") + " " + sc.score.toFixed(2));
  }
  /* [COST-TP] 持仓止盈重构: 成本止盈 + 压力止盈 双轨, 谁先到算谁。
     口径: 成本止盈 tpCost 由 qyCostTp 算(成本/保本位基准); 压力止盈 tpPress 仍取 qyPlanV05.tps[0]。
     硬校验: 两者都必须高于保本位, 低于保本位的不叫止盈, 直接丢弃。 */
  var holdLine = null;
  if (pos.hold && price > 0) {
    try {
      var _sh5 = pos.shares || 0;
      var _ct5 = (typeof pos.cost === "number" && isFinite(pos.cost)) ? pos.cost : 0;
      var _A5 = (typeof atr === "function") ? (atr(ctx.bars || [], 14) || 0) : 0;
      var _cst = (typeof qyCostTp === "function") ? qyCostTp(_ct5, _sh5, _A5, price) : { tp: 0, be: 0, base: "", pct: 0 };
      var _be5 = _cst.be || 0;
      /* 压力止盈: 沿用原逻辑, 不动 qyPlanV05 签名 */
      var _tpPress = 0, _tpPressSrc = "";
      if (typeof qyPlanV05 === "function") {
        var _t5 = (typeof ctx.total === "number" && isFinite(ctx.total) && ctx.total > 0) ? ctx.total
                   : ((typeof ctx.cash === "number" ? ctx.cash : 0) + price * _sh5);
        var _p5 = qyPlanV05(ctx.bars || [], price, _t5, _sh5, { totalAsset: _t5, lockedStop: (pos.stop > 0 ? pos.stop : null) });
        _tpPress = (_p5 && _p5.tps && _p5.tps.length) ? _p5.tps[0] : 0;
        _tpPressSrc = (_p5 && _p5.tpSrc) ? String(_p5.tpSrc) : "前高";
      }
      /* 硬校验: 低于保本位 -> 不算止盈 */
      var _tpCost = _cst.tp || 0;
      if (_tpCost > 0 && _be5 > 0 && _tpCost <= _be5) _tpCost = 0;
      if (_tpPress > 0 && _be5 > 0 && _tpPress <= _be5) _tpPress = 0;
      /* 首档: 取两者中更近且有效的那个 */
      var _tp1 = 0, _tp1Kind = "", _tp1Base = "";
      if (_tpCost > 0 && _tpPress > 0) {
        if (_tpCost <= _tpPress) { _tp1 = _tpCost; _tp1Kind = "成本止盈"; _tp1Base = _cst.base; }
        else { _tp1 = _tpPress; _tp1Kind = "压力止盈"; _tp1Base = _tpPressSrc; }
      } else if (_tpCost > 0) { _tp1 = _tpCost; _tp1Kind = "成本止盈"; _tp1Base = _cst.base; }
        else if (_tpPress > 0) { _tp1 = _tpPress; _tp1Kind = "压力止盈"; _tp1Base = _tpPressSrc; }
      /* 画线: 首档 + 若两者不同且都存在, 把另一档也画出来, 标不同语义 */
      if (_tp1 > 0) {
        levels.push({ p: _tp1, label: '我的止盈', tone: 'buy', kind: 'tp' });
      }
      if (_tpCost > 0 && _tpPress > 0 && Math.abs(_tpCost - _tpPress) / Math.max(_tpCost, _tpPress) > 0.005) {
        var _tpFar = (_tpCost > _tpPress) ? _tpCost : _tpPress;
        levels.push({ p: _tpFar, label: (_tpCost > _tpPress ? '成本止盈' : '压力止盈'), tone: 'buy', kind: 'tp2' });
      }
      /* [FIX-TPPLAN] 分批止盈三档 + 移动止盈线. 全部只读计算, 不改持仓文件 */
      /* [FIX-TPPLAN] 移动止盈需要"持仓期内真实最高价". pos 里没有这个字段,
         直接从 bars 按买入日回溯; 买入日缺失时用可见区间最高价(偏保守, 只会让移动线更松). */
      var _hi5 = price;
      try {
        var _bs5 = ctx.bars || [];
        var _bd5 = (typeof pos.buyDate === "string" && pos.buyDate) ? String(pos.buyDate).slice(0,10) : "";
        for (var _bi5 = 0; _bi5 < _bs5.length; _bi5++) {
          var _b5 = _bs5[_bi5];
          if (!_b5 || !(_b5.h > 0)) continue;
          if (_bd5 && String(_b5.d || "").slice(0,10) < _bd5) continue;
          if (_b5.h > _hi5) _hi5 = _b5.h;
        }
      } catch (_eH5) { }
      if (!(_hi5 > 0)) _hi5 = price;
      var _tpp = { t1: 0, t2: 0, t3: 0, trail: 0, trailPct: 0, stage: "", tip: "" };
      if (typeof qyTpPlan === "function") {
        try { _tpp = qyTpPlan(_ct5, _sh5, _A5, price, _hi5, _structStop); } catch (_ePP) { }
      }
      /* 地图: 第二档/第三档各画一条, 移动止盈线用不同 kind 以便区分 */
      if (_tpp.t2 > 0 && _tpp.t2 > price * 1.001) levels.push({ p: _tpp.t2, label: "止盈二档", tone: "buy", kind: "tp2b" });
      if (_tpp.t3 > 0 && _tpp.t3 > price * 1.001) levels.push({ p: _tpp.t3, label: "止盈三档", tone: "buy", kind: "tp3b" });
      if (_tpp.trail > 0 && _tpp.trail > _effStop + 1e-6) levels.push({ p: _tpp.trail, label: "移动止盈", tone: "sell", kind: "trail" });
      /* [CHANDELIER] 吊灯止损: 近段最高 − 3×ATR, 只作参照不替任何止损.
         最高价复用 _hi5(持仓期内最高, 缺失时用可见区间最高), ATR 复用 _A5(与成本止盈同一口径).
         只在低于现价时才画 —— 高于现价它就不是止损, 不占位. */
      if (_A5 > 0 && _hi5 > 0) {
        var _chand = Math.round((_hi5 - 3 * _A5) * 1000) / 1000;
        if (_chand > 0 && _chand < price * 0.9999) {
          levels.push({ p: _chand, label: "吊灯 3×ATR", tone: "sell", kind: "chandelier" });
        }
      }
      /* [TIER-STOP-LINE2] 档位止损必须可见: 即使主止损就是它(_effStop===_tierStop)也要画,
         否则地图上只剩结构位, 看不出档位已顶替. 顶替时文案标「主」. */
      if (_tierStop > 0) {
        var _isTierMain = Math.abs(_tierStop - _effStop) <= 1e-6;
        if (_isTierMain) {
          /* 档位顶替结构位: 档位标"主", 结构位另画一条 */
          levels.push({ p: _tierStop, label: "止损档位·主" + (_tierStopName ? ("(" + _tierStopName + ")") : "") + ("〔" + _stopScTxt(_stopScTier) + "〕"), tone: "sell", kind: "tierstop" });
          if (_structStop > 0 && Math.abs(_structStop - _tierStop) > 1e-6) levels.push({ p: _structStop, label: "结构止损" + ("〔" + _stopScTxt(_stopScStruct) + "〕"), tone: "sell", kind: "stopstruct" });
        } else {
          /* 档位未顶替: 主止损=结构位(或成本位), 档位线单独画 */
          if (_effStop > 0) levels.push({ p: _effStop, label: "我的止损" + ("〔" + _stopScTxt(_stopSc) + "〕"), tone: "sell", kind: "stop" });
          if (_structStop > 0 && Math.abs(_structStop - _effStop) > 1e-6) levels.push({ p: _structStop, label: "结构止损" + ("〔" + _stopScTxt(_stopScStruct) + "〕"), tone: "sell", kind: "stopstruct" });
          levels.push({ p: _tierStop, label: "止损档位" + (_tierStopName ? ("(" + _tierStopName + ")") : "") + ("〔" + _stopScTxt(_stopScTier) + "〕"), tone: "sell", kind: "tierstop" });
        }
      } else {
        /* 无档位止损: 主止损单独画 */
        if (_effStop > 0) levels.push({ p: _effStop, label: "我的止损" + (_effStopWhy && _effStopWhy !== "未定" ? ("(" + _effStopWhy + ")") : "") + ("〔" + _stopScTxt(_stopSc) + "〕"), tone: "sell", kind: "stop" });
        if (_structStop > 0 && Math.abs(_structStop - _effStop) > 1e-6) levels.push({ p: _structStop, label: "结构止损" + ("〔" + _stopScTxt(_stopScStruct) + "〕"), tone: "sell", kind: "stopstruct" });
      }
      holdLine = {
        tp: (_tp1 > 0 ? _tp1 : 0),
        tpKind: _tp1Kind,
        tpBase: _tp1Base,
        tpCost: (_tpCost > 0 ? _tpCost : 0),
        tpCostBase: _cst.base || "",
        tpPress: (_tpPress > 0 ? _tpPress : 0),
        tpPressBase: _tpPressSrc,
        be: _be5,
        stop: (_effStop > 0 ? _effStop : 0),
        stopWhy: _effStopWhy,
        stopTier: (_tierStop > 0 ? _tierStop : 0),
        stopTierName: _tierStopName,
        stopStruct: (_structStop > 0 ? _structStop : 0),
        stopScore: (_stopSc && _stopSc.score ? _stopSc.score : 0),
        stopKinds: (_stopSc && _stopSc.kinds ? _stopSc.kinds.slice(0) : []),
        stopScTag: (_stopSc && _stopSc.tag ? _stopSc.tag : ""),
        stopScTxt: _stopScTxt(_stopSc),
        stopScTierTxt: (_stopScTier ? _stopScTxt(_stopScTier) : ""),
        stopScStructTxt: (_stopScStruct ? _stopScTxt(_stopScStruct) : ""),
        tp2: (_tpp.t2 > 0 ? _tpp.t2 : 0),
        tp3: (_tpp.t3 > 0 ? _tpp.t3 : 0),
        trail: (_tpp.trail > 0 ? _tpp.trail : 0),
        trailPct: _tpp.trailPct,
        tpStage: _tpp.stage,
        tpTip: _tpp.tip,
        high: _hi5
      };
    } catch (_eTP) { }
  }
  // 买点触发/止损位(只画当前可下单的点, 与买点表同源, 保证卡片有地图才有)
  var blist = ctx.blist || [];
  var _mp = ctx.price || 0;
  var _rkByIdx = {};
  for (var qi = 0; qi < rank.length; qi++) { _rkByIdx[String(rank[qi].no)] = rank[qi]; }
  for (var i = 0; i < blist.length; i++) {
    var b = blist[i];
    if (!b.enabled) continue;
    var _rb = _rkByIdx[String(b.no)];
    if (!_rb || !_usable(_rb)) continue;
    /* [FIX-CONTRA-2] L2 判回避/不做时照画档位触发/止损线, 只在 label 上标「已回避」以示区别。
       旧写法直接 continue 把线全部吞掉, 导致首屏有线、L2 数据到达后线消失(同票同刻两种图面), 用户看到的是「线无故消失」。
       回避归回避, 挡的是下单, 不是看位; 顶部横幅仍由 4248 照常显示「本轮不做」。 */
    var _l2Tag = (L2 && (L2.grade === "回避" || L2.grade === "不做")) ? ("·已回避") : "";
    if (b.trig > 0) levels.push({ p: b.trig, label: '档位触发' + _l2Tag, tone: 'buy', kind: 'bt' });
    /* [DEDUP-TIER] 该档止损恰为当前主止损(档位顶替)时, 同价已由 tierstop 画过, 不再重复画 bs */
    var _dupTier = (_tierStop > 0 && Math.abs(b.stop - _tierStop) <= 1e-6);
    if (b.stop > 0 && !_dupTier) levels.push({ p: b.stop, label: '档位止损' + _l2Tag, tone: 'sell', kind: 'bs' });
  }
  // 卖点里的止盈位(向上型)也标出来
  var sells = ctx.sells || [];
  for (var j = 0; j < sells.length; j++) {
    var s2 = sells[j];
    if (s2.kind === 'target' && s2.trig > 0) levels.push({ p: s2.trig, label: s2.name, tone: 'sell', kind: 'tgt' });
  }
  /* [BUY-LEVELS] 买入侧关键价位(支撑)画到价格地图: 与卖点 target 同构, tone=buy, kind=sup。
     数据全来自 ctx.buysLv, 不在页面侧调 qyKeyLevel(见 FIX-SCOPE)。 */
  var _blv = ctx.buysLv || [];
  for (var _bi = 0; _bi < _blv.length; _bi++) {
    var _bx = _blv[_bi];
    if (!_bx || !(_bx.trig > 0)) continue;
    levels.push({ p: _bx.trig, label: _bx.name, tone: 'buy', kind: 'sup' });
  }

  /* [LEVELS-DEDUP] 价位图统一去重: T类(档位)并入后 sup/bt/bs/zs/ma 可能落在同一价格, 逐条画会叠字叠线。
     规则: 价格相近(<=max(1e-6, 0.001*price)) 且 kind 相同 -> 合并为一条, label 去重后以斜线连接。
     不同 kind 不合并(语义不同: 档位触发 vs 支撑 vs 中枢沿 必须各自可见)。 */
  try {
    var _lvKeep = [];
    var _lvTol = (price > 0 ? price * 0.001 : 0.01);
    if (_lvTol < 1e-6) _lvTol = 1e-6;
    for (var _lvI = 0; _lvI < levels.length; _lvI++) {
      var _lvA = levels[_lvI];
      if (!_lvA || !(_lvA.p > 0)) { _lvKeep.push(_lvA); continue; }
      var _lvHit = null;
      for (var _lvJ = 0; _lvJ < _lvKeep.length; _lvJ++) {
        var _lvB = _lvKeep[_lvJ];
        if (!_lvB || !(_lvB.p > 0)) continue;
        if (String(_lvB.kind) !== String(_lvA.kind)) continue;
        if (Math.abs(_lvB.p - _lvA.p) > _lvTol) continue;
        _lvHit = _lvB;
        break;
      }
      if (!_lvHit) { _lvKeep.push(_lvA); continue; }
      var _lvLb = String(_lvA.label || "");
      var _lvOld = String(_lvHit.label || "");
      if (_lvLb && _lvOld.indexOf(_lvLb) < 0) _lvHit.label = _lvOld + " / " + _lvLb;
      _lvHit.cnt = (_lvHit.cnt || 1) + 1;
      if ((_lvA.score || 0) > (_lvHit.score || 0)) _lvHit.score = _lvA.score;
    }
    levels = _lvKeep;
  } catch (_eLD) { }
  // ---- 买点表 ----
  var buys = [];
  var buysHold = [];
  for (var k = 0; k < rank.length; k++) {
    var r = rank[k];
    if (_usable(r)) {
      buys.push({ no: r.no, name: r.name, trig: r.trig, stop: r.stop,
                  rr: r.rr, shares: r.shares, state: r.state, tag: r.tag, gapPct: r.gapPct || 0,
                  enReason: r.enReason || '', l2Grade: r.l2Grade || '', l2Hint: r.l2Hint || '', l2Blocked: !!r.l2Blocked,
                  l3Tag: r.l3Tag || 'L3 未判', l3Text: r.l3Text || '', l3Detail: r.l3Detail || '', l3Lvl: (r.l3Lvl === undefined ? null : r.l3Lvl) });
      continue;
    }
    // 结构成立(shares=0 但未被结构否决) -> 进"同时成立"区
    if (_usable(r, true) && !(r.shares > 0)) {
      var rn2 = '';
      try { rn2 = (r.acct_reason || r.reason || ''); } catch (e) { rn2 = ''; }
      buysHold.push({ no: r.no, name: r.name, trig: r.trig, stop: r.stop,
                      rr: r.rr, shares: 0, state: r.state, tag: r.tag,
                      gapPct: r.gapPct || 0, reason: rn2, enReason: r.enReason || "",
                      l2Grade: r.l2Grade || '', l2Hint: r.l2Hint || '', l2Blocked: !!r.l2Blocked,
                      l3Tag: r.l3Tag || 'L3 未判', l3Text: r.l3Text || '', l3Detail: r.l3Detail || '', l3Lvl: (r.l3Lvl === undefined ? null : r.l3Lvl) });
    }
  }

  // ---- 卖点表 ----
  var sl = [];
  for (var m = 0; m < sells.length; m++) {
    var x = sells[m];
    sl.push({ name: x.name, trig: x.trig, state: x.state, dir: x.dir, up: x.up, kind: x.kind });
  }

  // ---- 动作横幅 ----
  /* [A2] 横幅改为只读启运第二层结论 L2.conc:
     action=唯一动作 / reason=为什么 / next=下一步; grade=关注度分级。
     旧 v0.6 决策层(唯一动作+股数+止损)已删, 不再产生 decision。 */
  var act = { tone: 'hold', text: '无新信号, 按纪律等待', alert: false };
  var _l2c = (L2 && L2.conc) ? L2.conc : null;
  if (_l2c) {
    var _g = (L2 && L2.grade) ? String(L2.grade) : '';
    var _tone = (_g === '可关注') ? 'buy' : ((_g === '回避') ? 'sell' : 'hold');
    act = { tone: _tone, text: (_g ? ('[' + _g + '] ') : '') + _l2c.action + ' · ' + _l2c.next, alert: false };
  }
  var now = new Date();
  var hh = ('0' + now.getHours()).slice(-2);
  var mm = ('0' + now.getMinutes()).slice(-2);
  var ssc = ('0' + now.getSeconds()).slice(-2);

  // 原始 rank 明细(未过滤): 前端调试/备用, 不影响 buys 展示
  var rankView = [];
  for (var q = 0; q < rank.length; q++) {
    var rq = rank[q];
    rankView.push({ no: rq.no, name: rq.name, trig: rq.trig, stop: rq.stop, rr: rq.rr,
                    shares: rq.shares, state: rq.state, tag: rq.tag, gapPct: rq.gapPct || 0,
                    enabled: rq.enabled, usable: !!_usable(rq),
                    acct_reason: (rq.acct_reason || ''),
                    usableStruct: !!_usable(rq, true) });
  }
  /* [FIX-HOLDLINE-ECHO] holdLine 是 packWeb 局部变量, 只进了返回值; 而原生表 showTable(ctx) 读 ctx.holdLine,
     两者不双通, 导致分批止盈/移动止盈/止盈进度三行在原生表永远不出现(BugFix: 缺失回写).
     必须写在 return 之前, 写在 return 之后是不可达代码. 不改任何计算口径, 只修补通道. */
  try { ctx.holdLine = holdLine; } catch (_eHL) { }
  return {
    code: ctx.code, name: ctx.name, price: price,
    chgPct: ctx.chgPct, upTime: hh + ':' + mm + ':' + ssc,
    rank: rankView,
    rankV6: null,               /* [A2] 旧决策层已删, 字段保留为空以兼容页面 */
    decision: (act && act.text) ? { txt: String(act.text), tone: String(act.tone || "hold"), alert: !!act.alert, grade: ((L2 && L2.grade) ? String(L2.grade) : ""), src: "L2" } : null,   /* [FIX-LINK] 与 act 同源回填, 不再恒 null; 无 L2 结论时仍为 null */
    decisionTxt: (L2 && L2.text) ? String(L2.text) : "",   /* [A2] 改由 L2.text 承载 */
    L2: L2,                     /* [A2] 启运第二层完整结论, 供页面渲染 */
    st: { state: st.state, stateTxt: st.stateTxt, tag3: (ctx.tag3 !== undefined) ? ctx.tag3 : null, up: st.up, upHigh: st.upHigh, upLow: st.upLow, lastType: st.lastType, nowVal: st.nowVal, prevVal: st.prevVal, ma5: st.ma5, ma10: st.ma10, ma20: st.ma20 },
    zs: zs ? { zd: zs.zd, zg: zs.zg, valid: zs.valid, distPct: zs.distPct, zsState: zs.zsState } : null,
    pb: ctx.pb && ctx.pb.pb, volTxt: ctx.volTxt,
    levels: levels, buys: buys, buysHold: buysHold, sells: sl, pos: pos, act: act,
    /* [BUY-LEVELS] 买入侧关键价位表: 支撑主条 + 候选参考, 与 sells 表同构 */
    buysLv: (function(){ var _o=[]; var _s=(ctx.buysLv||[]); for(var _k=0;_k<_s.length;_k++){ var _x=_s[_k]; if(!_x) continue; _o.push({ name:_x.name, trig:_x.trig, kind:_x.kind, dir:_x.dir, up:_x.up, state:_x.state, why:_x.why||'', score:_x.score||0, gapPct:_x.gapPct||0, confirmed:!!_x.confirmed }); } return _o; })(),
    hold: (L2 && L2.conc) ? { txt: String(L2.conc.reason || ''), tone: 'hold' } : null,   /* [A2] 旧 holdAdvice 已删, 改由 L2.conc.reason 承载 */
    holdLine: holdLine,
    /* [FVG-ECHO] FVG 缺口区间随图面下发: renderMap 直接读 d.fvg 画区间带。
       获取方式: 同价重算一次 qyPlanV05 的 FVG 段。为什么不从 rank 里取 —— rank 每条都带同一份 fvg,
       取 rank[0] 会在无买点时(rank 为空)丢数据, 而 FVG 与有没有买点无关。
       qyPlanV05 是纯函数, 重算一次无副作用, 且这里只需要 fvg 三个字段, 不污染任何决策值。 */
    fvg: (function(){
      try {
        if (ctx.fvg && ctx.fvg.length) return ctx.fvg;   /* 调用方已算好则直接用 */
        var _fb = ctx.bars || [];
        var _fp = price;
        if (!(_fp > 0) || _fb.length < 20) return [];
        var _fpv = (typeof qyPlanV05 === 'function')
          ? qyPlanV05(_fb, _fp, (typeof ctx.cash === 'number' ? ctx.cash : 0), 0, {})
          : null;
        return (_fpv && _fpv.fvg) ? _fpv.fvg : [];
      } catch (_eFG) { return []; }
    })(),
    fvgText: (function(){
      try {
        var _fb2 = ctx.bars || [];
        if (!(price > 0) || _fb2.length < 20) return '';
        var _fpv2 = (typeof qyPlanV05 === 'function')
          ? qyPlanV05(_fb2, price, (typeof ctx.cash === 'number' ? ctx.cash : 0), 0, {})
          : null;
        return (_fpv2 && _fpv2.fvgText) ? String(_fpv2.fvgText) : '';
      } catch (_eFT) { return ''; }
    })(),
    /* [L3-ECHO] 订单流结论独立下发: 页面在买点表之外单独一行展示,
       不依赖有没有买点 —— 今天没买点, 主动买占多少也仍是客观事实。
       来源: rank 每条都带同一份 l3*, 取第一条即可; rank 为空时退回 rankView/空。
       l3 口径恒为三态: 真 / 假 / 未判。未判照样下发, 由页面显示「L3 未判」, 不静默隐藏。 */
    l3: (function(){
      /* [L3-FIX] 三级取值, 优先级与 fvg 段同构 —— 为什么不全从 rank 取:
         1) rank 每条都带 l3*, 但 rank 为空(今天没买点)时整条链路断掉, L3 属于客观盘口事实,
            与有没有买点无关, 不能因为它而丢;
         2) 旧版就是这么丢的 —— 兜底对象 detail 恒为 '', 页面只能显示裸「L3 未判」,
            看起来像没判, 实际是判了没传下来;
         3) 兜底对象 detail 写清楚取值失败原因, 让页面区分「真未判」与「没取到」。 */
      try {
        var _pick = function(_o){
          if (!_o) return null;
          return { tag: _o.tag || 'L3 未判', text: _o.text || _o.tag || 'L3 未判',
                   detail: _o.detail || '', lvl: (_o.lvl === undefined ? null : _o.lvl) };
        };
        /* 一级: 调用方已算好的 flow(网页侧/宿主侧都是先 await qyFlowAsync 再传进来) */
        if (ctx && ctx.flow) { var _r1 = _pick(ctx.flow); if (_r1) return _r1; }
        /* 二级: rank 首条带 l3 的(FVG 同款老路, 保留作为后备) */
        var _src = null;
        for (var _la = 0; _la < rank.length; _la++) {
          var _lr = rank[_la];
          if (_lr && _lr.l3Detail) { _src = _lr; break; }
        }
        if (_src) {
          return { tag: _src.l3Tag || 'L3 未判', text: _src.l3Text || 'L3 未判',
                   detail: _src.l3Detail || '', lvl: (_src.l3Lvl === undefined ? null : _src.l3Lvl) };
        }
        /* 三级: 直接读 qyFlowAsync 的 60 秒缓存(宿主可能在别处已经拉过一次) */
        try {
          var _ck = String(ctx && ctx.code || '') + '|' + String(ctx && ctx.dateStr || '');
          var _cc = (typeof _QY_FLOW_CACHE !== 'undefined' && _QY_FLOW_CACHE) ? _QY_FLOW_CACHE[_ck] : null;
          if (_cc && _cc.v) { var _r3 = _pick(_cc.v); if (_r3) return _r3; }
        } catch (_eC) {}
        return { tag: 'L3 未判', text: 'L3 未判', detail: '未取到盘口数据', lvl: null };
      } catch (_eL3) { return { tag: 'L3 未判', text: 'L3 未判', detail: '提取异常', lvl: null }; }
    })(),
    cash: (typeof ctx.cash === 'number' ? ctx.cash : _CASH),
    total: (typeof ctx.total === 'number' && ctx.total > 0) ? ctx.total : 0,   /* [FIX-TOTAL-ECHO] 只读回显: 原 packWeb 产不出 total, 页面/验收拿不到总资产口径 */
    types: (ctx && ctx.types) ? ctx.types : null,   /* [FIX-TYPES] 38子类判据层结果, 由调用点算好传入; packWeb 体内的 toString 注入限制见 FIX-SCOPE */
    capTxt: (typeof ctx.capTxt === 'string' && ctx.capTxt ? ctx.capTxt : ''),
    scan: (ctx && ctx.scan) ? ctx.scan : (function(){ try{ return (window.__HSCFG && window.__HSCFG.scan) ? window.__HSCFG.scan : null; }catch(e){ return null; } })(),
    r10: '',
    /* [VP-1] 成交量分布(成交量剖面): 纯叠加层, 不参与任何买卖决策, 不往 levels[] 写东西。
       数据源必须用 ctx.bars(含 v), 不能用 d.kline —— 宿主注入的 kline 只带 d/o/h/l/c, v 被丢掉了。
       口径: 最近 60 日; 24 个等宽价格桶; 每根 K 线把它的全部成交量按 (h+l+c)/3 落到所在桶
       (与 L1.zone 同口径, A 股无日内分钟量可拆, 不做臆造的多重分配)。
       产出: buckets(归一化条长, 供画横条) / poc(成交量最大桶的中值) / vaHi / vaLo(70% 价值区上下界)。 */
    vp: (function(){
      try{
        var _vb = ctx.bars || [];
        if(!_vb.length) return null;
        /* [VP-1] 窗口 60 日, 与蜡烛窗口一致: 用户看到的蜡烛就是算它的量 */
        var _vN = _vb.length > 60 ? 60 : _vb.length;
        if(_vN < 10) return null;   /* 数据太少不出图, 免得给一个误导性的形状 */
        var _vFrom = _vb.length - _vN;
        /* 价格范围 */
        var _vh = -Infinity, _vl = Infinity, _vseg = [], _vi, _vbk;
        for(_vi=_vFrom;_vi<_vb.length;_vi++){
          _vbk = _vb[_vi]; if(!_vbk) continue;
          var _vo=Number(_vbk.o), _vhh=Number(_vbk.h), _vll=Number(_vbk.l), _vc=Number(_vbk.c), _vv=Number(_vbk.v);
          if(!(_vc>0) || !(_vv>0)) continue;
          if(!(_vhh>0)) _vhh = _vc;
          if(!(_vll>0)) _vll = _vc;
          if(_vhh < _vc) _vhh = _vc;
          if(_vll > _vc) _vll = _vc;
          if(_vhh > _vh) _vh = _vhh;
          if(_vll < _vl) _vl = _vll;
          _vseg.push({ h:_vhh, l:_vll, c:_vc, v:_vv });
        }
        if(!_vseg.length || !(_vh > _vl)) return null;
        var _vBins = 24;
        var _vStep = (_vh - _vl) / _vBins;
        if(!(_vStep > 0)) return null;
        var _vBk = [], _vbi;
        for(_vbi=0;_vbi<_vBins;_vbi++) _vBk.push(0);
        for(_vi=0;_vi<_vseg.length;_vi++){
          var _vs = _vseg[_vi];
          var _mid = (_vs.h + _vs.l + _vs.c) / 3;
          var _ix = Math.floor((_mid - _vl) / _vStep);
          if(_ix < 0) _ix = 0;
          if(_ix > _vBins-1) _ix = _vBins-1;
          _vBk[_ix] += _vs.v;
        }
        var _vMax = 0, _vTot = 0, _vPocI = 0;
        for(_vbi=0;_vbi<_vBins;_vbi++){
          _vTot += _vBk[_vbi];
          if(_vBk[_vbi] > _vMax){ _vMax = _vBk[_vbi]; _vPocI = _vbi; }
        }
        if(!(_vMax > 0)) return null;
        /* 价值区 VA: 从 POC 向成交量大的邻侧扩张, 累计到 70% */
        var _vAcc = _vBk[_vPocI], _vLoI = _vPocI, _vHiI = _vPocI;
        while(_vAcc < _vTot * 0.7 && (_vLoI > 0 || _vHiI < _vBins-1)){
          var _vUp = (_vHiI < _vBins-1) ? _vBk[_vHiI+1] : -1;
          var _vDn = (_vLoI > 0) ? _vBk[_vLoI-1] : -1;
          if(_vUp >= _vDn){ _vHiI++; _vAcc += _vUp; } else { _vLoI--; _vAcc += _vDn; }
        }
        /* 输出: 每桶的中心价 + 归一化条长(0~1) */
        var _vOut = [];
        for(_vbi=0;_vbi<_vBins;_vbi++){
          _vOut.push({
            p: _vl + _vStep * (_vbi + 0.5),
            r: _vBk[_vbi] / _vMax,
            va: (_vbi >= _vLoI && _vbi <= _vHiI) ? 1 : 0
          });
        }
        return {
          bins: _vOut,
          n: _vN,
          step: _vStep,
          lo: _vl, hi: _vh,
          poc: _vl + _vStep * (_vPocI + 0.5),
          pocShare: Math.round(_vMax / _vTot * 1000) / 10,
          vaLo: _vl + _vStep * _vLoI,
          vaHi: _vl + _vStep * (_vHiI + 1),
          /* [VP-DESC-1] 以下三字段仅供 vpDescribe 做事实描述用, 纯新增, 不改动上面任何既有字段 */
          vol: _vBk,        /* 24 档原始成交量 */
          tot: _vTot,       /* 60 日总成交量 */
          pocI: _vPocI      /* POC 所在档索引 0~23 */
        };
      }catch(_eVP){ return null; }
    })(),
/* [VP-DESC-1] vpDescribe(vp, price) —— 成交量分布的事实描述器。
   定位: 只输出数字与占比, 不输出形容词、不输出结论、不做形态命名(P型/b型/双峰/真空区一概不认)。
   不参与任何买卖判定, 不进 levels[], 不出是/否。它只把直方图念成人话。
   入参: vp = 上面 vp() 的返回对象(必须带 vol/tot/pocI); price = 现价(可省略)
   返回: 纯文本多行字符串; 数据不足返回空串。 */
vpDescribe: function(vp, price){
  try{
    if(!vp || !vp.vol || !(vp.tot > 0)) return '';
    var V = vp.vol, T = vp.tot, N = V.length, ST = vp.step, LO = vp.lo;
    var mid = function(i){ return LO + ST * (i + 0.5); };
    var pc  = function(i){ return V[i] / T * 100; };
    var f2  = function(x){ return x.toFixed(2); };
    var f3  = function(x){ return x.toFixed(3); };
    var L = [];
    L.push('量能分布（' + vp.n + '日，' + N + '档，区间 ' + f3(LO) + ' – ' + f3(vp.hi) + '）');

    /* 逐档占比排序: 只排序, 不命名 */
    var idx = [];
    for(var i=0;i<N;i++) idx.push(i);
    idx.sort(function(a,b){ return V[b] - V[a]; });
    var top1 = idx[0], top2 = idx[1], thin = idx[N-1];

    L.push(' 最厚档 ' + f3(mid(top1) - ST/2) + '~' + f3(mid(top1) + ST/2) +
           '，占 ' + pc(top1).toFixed(1) + '%' + (top1===vp.pocI ? '（即 POC）' : ''));
    L.push(' 次厚档 ' + f3(mid(top2) - ST/2) + '~' + f3(mid(top2) + ST/2) +
           '，占 ' + pc(top2).toFixed(1) + '%');
    L.push(' 最薄档 ' + f3(mid(thin) - ST/2) + '~' + f3(mid(thin) + ST/2) +
           '，占 ' + pc(thin).toFixed(1) + '%');

    /* 零成交档: 纯计数, 不叫它“真空区” */
    var zero = [], thinCnt = 0;
    for(i=0;i<N;i++){ if(V[i] <= 0) zero.push(i); else if(pc(i) < 0.5) thinCnt++; }
    if(zero.length) L.push(' 零成交档 ' + zero.length + ' 个（第 ' + zero.map(function(x){return x+1;}).join('/') + ' 档）');
    else L.push(' 零成交档 0 个' + (thinCnt ? ('，占比<0.5%的薄档 ' + thinCnt + ' 个') : ''));

    /* 覆盖区间: 以 POC 为原点逐档向两侧量大者扩张, 记录每步边界快照 */
    var snap = [{pct: pc(vp.pocI), lo: vp.pocI, hi: vp.pocI}], acc = pc(vp.pocI);
    var loI = vp.pocI, hiI = vp.pocI;
    while(acc < 99.999 && (loI > 0 || hiI < N-1)){
      var up = (hiI < N-1) ? V[hiI+1] : -1;
      var dn = (loI > 0)   ? V[loI-1] : -1;
      if(up >= dn){ hiI++; acc += pc(hiI); } else { loI--; acc += pc(loI); }
      snap.push({pct: acc, lo: loI, hi: hiI});
    }
    var cover = function(t){
      for(var k=0;k<snap.length;k++){ if(snap[k].pct >= t) return snap[k]; }
      return snap[snap.length-1];
    };
    var c50 = cover(50), c70 = cover(70), c90 = cover(90);
    var seg = function(c){
      return f3(LO + ST*c.lo) + ' – ' + f3(LO + ST*(c.hi+1)) +
             '（' + (c.hi-c.lo+1) + '档，占 ' + c.pct.toFixed(1) + '%）';
    };
    L.push(' 集中 50% 的区间 ' + seg(c50));
    L.push(' 集中 70% 的区间 ' + seg(c70));
    L.push(' 集中 90% 的区间 ' + seg(c90));

    /* 现价定位: 只说它在第几档、多少量在上下 */
    var P = Number(price);
    if(!(P > 0)) L.push(' 现价定位: 未取到现价（宿主未注入价格）');
    if(P > 0){
      var pi = Math.floor((P - LO) / ST);
      if(pi < 0 || pi > N-1){
        L.push(' 现价 ' + f3(P) + ' 在统计区间之外');
      }else{
        var above = 0, below = 0;
        for(i=0;i<N;i++){ if(i > pi) above += pc(i); else if(i < pi) below += pc(i); }
        L.push(' 现价 ' + f3(P) + ' 在第 ' + (pi+1) + '/' + N + ' 档 ' +
               f3(mid(pi)-ST/2) + '~' + f3(mid(pi)+ST/2) + '，该档占 ' + pc(pi).toFixed(1) + '%');
        L.push(' 现价上方累计成交 ' + above.toFixed(1) + '%，下方 ' + below.toFixed(1) + '%');
        /* 上下方余量: 距离最厚档多远, 纯距离 */
        L.push(' 距 POC ' + f3(vp.poc) + ' 相差 ' + f3(P - vp.poc) + '（' + ((P-vp.poc)/vp.poc*100).toFixed(1) + '%）');
      }
    }
    return L.join('\n');
  }catch(e){ return ''; }
},
/* [VWAP-1] 成交量加权均价 AVWAP —— [VWAP-7-DUAL] 双线固定锚点版
   改动: 取消“自动取窗口内最大量日”的漂移锚点(该锚点每天随数据滑动, 线失去参照意义)。
   改为两条固定锚点的 AVWAP, 锚点一经确定不再漂移, 也不参与任何买卖判定:
     线1 持仓线(紫 #B47CFF): 锚定持仓买入日(默认 2026-10-20), 用于回答“现价在我成本之上还是之下”。
     线2 年内低点线(蓝 #3EA6C8): 锚定年内最低点那一日, 用于回答“从最悲观起点看, 平均成本在哪”。
   两线同一套算法: 自锚点起累积到当日, 锚点当日只计一次; 锚点左侧反向累加(保证铺满全窗口、无断头),
   锚点左与右在锚点处严格相等(都是锚点当日 tp), 无折角。
   [VWAP-7-DUAL] 锚点查找: 先在全量 ctx.bars 里找, 找不到则退回窗口内就近匹配, 均无则不出该线。 */
vwap: (function(){
  try{
    var _wb = ctx.bars || [];
    var _wn = _wb.length;
    if(!_wn) return null;
    var _wN = _wn > 60 ? 60 : _wn;
    if(_wN < 10) return null;
    var _w0 = _wn - _wN;
    var _w = [];
    for(var _wi = 0; _wi < _wN; _wi++){
      var _wx = _wb[_w0 + _wi] || {};
      var _wH = parseFloat(_wx.h), _wL = parseFloat(_wx.l), _wC = parseFloat(_wx.c), _wV = parseFloat(_wx.v);
      if(!(_wH > 0) || !(_wL > 0) || !(_wC > 0) || !(_wV > 0)) continue;
      _w.push({ i: _w0 + _wi, wi: _wi, tp: (_wH + _wL + _wC) / 3, v: _wV, l: _wL, h: _wH, d: _wx.day || _wx.d || "" });
    }
    if(_w.length < 10) return null;

    var _mkLine = function(gAnc){
      if(!(gAnc >= 0) || gAnc >= _wn) return null;
      var _gv = new Array(_wn), _accPV = 0, _accV = 0, _kk, _bx, _h2, _l2, _c2, _v2;
      for(_kk = gAnc; _kk < _wn; _kk++){
        _bx = _wb[_kk] || {};
        _h2 = parseFloat(_bx.h); _l2 = parseFloat(_bx.l); _c2 = parseFloat(_bx.c); _v2 = parseFloat(_bx.v);
        if(!(_h2 > 0) || !(_l2 > 0) || !(_c2 > 0) || !(_v2 > 0)){ _gv[_kk] = null; continue; }
        _accPV += ((_h2 + _l2 + _c2) / 3) * _v2;
        _accV  += _v2;
        _gv[_kk] = (_accV > 0) ? Math.round(_accPV / _accV * 1000) / 1000 : null;
      }
      _accPV = 0; _accV = 0;
      for(_kk = gAnc; _kk >= 0; _kk--){
        _bx = _wb[_kk] || {};
        _h2 = parseFloat(_bx.h); _l2 = parseFloat(_bx.l); _c2 = parseFloat(_bx.c); _v2 = parseFloat(_bx.v);
        if(!(_h2 > 0) || !(_l2 > 0) || !(_c2 > 0) || !(_v2 > 0)) continue;
        _accPV += ((_h2 + _l2 + _c2) / 3) * _v2;
        _accV  += _v2;
        if(_accV > 0){ _gv[_kk] = Math.round(_accPV / _accV * 1000) / 1000; }
      }
      var _pts = [], _pv;
      for(_kk = 0; _kk < _w.length; _kk++){
        _pv = _gv[_w[_kk].i];
        if(typeof _pv === "number"){ _pts.push({ i: _kk, gi: _w[_kk].i, p: _pv }); }
      }
      if(!_pts.length) return null;
      var _ab = _wb[gAnc] || {};
      var _atp = (parseFloat(_ab.h) + parseFloat(_ab.l) + parseFloat(_ab.c)) / 3;
      return { pts: _pts, n: _pts.length,
               now: _pts[_pts.length - 1].p,
               anchor: { d: String(_ab.day || _ab.d || ""), tp: Math.round(_atp * 1000) / 1000,
                         v: parseFloat(_ab.v), gi: gAnc, inWin: (gAnc >= _w0) },
               gAnc: gAnc };
    };

    /* ---- [VWAP-8-DUAL-FIX] 锚点全部在 _wb 全量定位, 不再夹紧到窗口首根 ---- */

    var _wBuyDay = (ctx.buyDay && String(ctx.buyDay).length >= 8) ? String(ctx.buyDay) : "2026-10-20";
    var _gBuy = -1, _i1, _gd, _gBef = -1;
    for(_i1 = 0; _i1 < _wn; _i1++){
      _gd = String((_wb[_i1] && (_wb[_i1].day || _wb[_i1].d)) || "");
      if(_gd === _wBuyDay){ _gBuy = _i1; break; }
      if(_gd && _gd <= _wBuyDay) _gBef = _i1;
    }
    if(_gBuy < 0) _gBuy = _gBef;
    var _linePos = (_gBuy >= 0) ? _mkLine(_gBuy) : null;

    var _gLow = -1, _lowV = Infinity, _i2, _gl;
    for(_i2 = 0; _i2 < _wn; _i2++){
      _gl = parseFloat((_wb[_i2] && _wb[_i2].l));
      if(_gl > 0 && _gl < _lowV){ _lowV = _gl; _gLow = _i2; }
    }
    var _lineLow = (_gLow >= 0) ? _mkLine(_gLow) : null;

    /* ---- 锚点3: 近20日资金成本线 (锚点 = 倒数第20根), 短线资金成本参考 ---- */
    var _gW20 = _wn - 20;
    if(_gW20 < 0) _gW20 = 0;
    var _lineW20 = _mkLine(_gW20);

    /* [VWAP-9-INST] 机构主次分级: 只保留 3 条, 透明度区分主次。
       紫 持仓(0.85, 最重) > 绿 20日(0.72) > 蓝 窗内低(0.42, 长周期背景, 弱化)。
       已删掉“窗内高”线: 与蓝线同为长周期、同处现价上方 20%, 语义重复, 叠在一起只是噪音。 */
    var _lines = [];
    /* [FIX-POSLABEL] 紫线锚点是「买入日(或指定日)起算的资金成本线」, 与是否真持仓无关。
       空仓时这条线仍在画, 但语义不再是持仓成本, 标签必须改为「成本参考」, 否则界面在说谎。
       判定依据: 该 code 在 posLoadAll 里 shares>0 才算真持仓。 */
    var _hasPos = (function(){ try { var _pa0 = posLoadAll(); var _pc0 = String((ctx && ctx.code) || _CODE || ""); var _pv0 = _pa0[_pc0]; return !!(_pv0 && _pv0.shares > 0); } catch(_ePL){ return false; } })();
    if(_linePos) _lines.push({ key: "pos", label: (_hasPos ? "持仓" : "成本参考"), color: "#B47CFF", op: 0.85, line: _linePos });
    if(_lineW20) _lines.push({ key: "w20", label: "20日",   color: "#5FB87A", op: 0.72, line: _lineW20 });
    if(_lineLow) _lines.push({ key: "low", label: "窗内低", color: "#3EA6C8", op: 0.42, line: _lineLow });
    if(!_lines.length) return null;

    var _main = _lines[0].line;
    return { pts: _main.pts, n: _main.n, now: _main.now, anchor: _main.anchor,
             lines: _lines,
             buyDay: _wBuyDay };
  }catch(_eVW){ return null; }
})(),
    kline: (function(){
      try{
        var _bb = ctx.bars || [];
        var _n = _bb.length;
        if(!_n) return [];
        var _from = _n>60 ? _n-60 : 0;
        var _out=[];
        for(var _i=_from;_i<_n;_i++){
          var _b=_bb[_i];
          if(!_b) continue;
          _out.push({ d:String(_b.d||''), o:Number(_b.o), h:Number(_b.h), l:Number(_b.l), c:Number(_b.c) });
        }
        return _out;
      }catch(_e){ return []; }
    })()
  };
}

function buildHTML(payload, cfg) {
  // JSON 里若出现 </script> 会提前闭合标签, 必须转义成 <\/script>
  function safeJson(o) { return JSON.stringify(o).replace(/<\//g, '<\\/'); }
  var body = payload ? safeJson(payload) : 'null';
  var cfgJs = cfg ? safeJson(cfg) : 'null';
  // [FIX-inject] 注入段必须排在 _WEB_BODY 内所有 <script> 之前!
  // 因为 _WEB_BODY 里有 window.__HSCFG = (function(){ ... })() 是立即执行的,
  // 它读 window.__HSCFG_INIT; 若注入段排在其后, d 恒为 null -> posByCode={} -> 换股丢持仓。
  var inject = '<script>window.__INIT__=' + body + ';'
             + 'window.__HSCFG_INIT=' + cfgJs + ';</script>';
  /* [FIX-SCAN-INLINE] 把 scan_data.json 内联进页面, 与上面的注入段同处 <body> 后、第一个 <script> 前。
     单独一个 script 块: 扫描体积可达 800KB+, 拆开可避免撑大本来就要解析的 __HSCFG_INIT。
     页面侧 hsLoadScan 第一优先读 window.__SCAN_INIT__(见其开头), 打开即得、零延时。
     取不到就注入 null, hsLoadScan 自动退回旧的三地址轮询。 */
  var scanJs = 'null';
  try {
    var _scIn = payload ? payload.scan : null;
    if (_scIn && _scIn.rows && _scIn.rows.length) scanJs = safeJson(_scIn);
  } catch (_eScIn) { scanJs = 'null'; }
  inject = inject + '<script>window.__SCAN_INIT__=' + scanJs + ';</script>';
  // 计算层源码(avg/find_bi/.../packWeb)在运行时拼进页面: 保证与宿主同一套算法
  var calcSrc = '';
  try { calcSrc = buildCalcSource(); } catch (e) { calcSrc = ''; }
  // 源码里若有 </script> 会提前闭合, 同样转义
  calcSrc = String(calcSrc).replace(/<\//g, '<\\/');
  var body2 = _WEB_BODY.replace('/*__HSCALC_SRC__*/', function(){ return calcSrc; });
  // [FIX-inject] 插到 <body> 之后、第一个 <script> 之前; 找不到就退回 <head> 之后
  var _b = body2.indexOf('<body>');
  var _ins = -1;
  if (_b >= 0) {
    var _sp = body2.toLowerCase().indexOf('<script', _b);
    _ins = (_sp >= 0) ? _sp : (_b + 6);
  } else {
    var _h = body2.indexOf('</head>');
    if (_h >= 0) _ins = _h;
  }
  if (_ins < 0) return inject + body2;
  return body2.slice(0, _ins) + inject + body2.slice(_ins);
}

// ===== 追踪日志: 每一步写入 Documents/huansu_trace.txt =====
var TRACE_ON = false; /* [TRACE-OFF] 与 _DIAG.armed=false 口径统一。tr() 每次整读整写 huansu_trace.txt, 换股时阻塞主线程(历史 45s 超时嫌疑), 故默认关闭。需要排障时临时改 true。 */
var _DIAGBUF = [];
function _DIAG(msg){
  try{
    _DIAGBUF.push(msg);
    if(_DIAGBUF.length > 200) _DIAGBUF.shift();
    if(!_DIAG.armed) return;
    var fm = FileManager.local();
    var fp = fm.joinPath(fm.documentsDirectory(), 'huansu_diag.txt');
    fm.writeString(fp, _DIAGBUF.join('\n') + '\n');   /* 整写不读, 开销极小 */
  }catch(e){}
}
_DIAG.armed = false;   /* 已武装: 写 Documents/huansu_diag.txt */   // 改G1: 真机取证 —— 单项测试全过(纯请求/带header/WebView后)但脚本内换股45s超时, 最大嫌疑是 tr() 每次整文件读写阻塞主线程。先全关, 验证是否元凶
var _wvRef = null;
function tr(tag, extra) {
  if (!TRACE_ON) return;
  try {
    var fm = FileManager.local();
    var fp = fm.joinPath(fm.documentsDirectory(), 'huansu_trace.txt');
    var old = ''; try { var _o = fm.readString(fp); if (_o) old = String(_o); } catch (_oE) { }   /* [FIX-EXISTS-8] */
    if (old.length > 16000) old = old.slice(-12000);
    var t = new Date();
    function p2(n) { return (n < 10 ? '0' : '') + n; }
    var ts = p2(t.getHours()) + ':' + p2(t.getMinutes()) + ':' + p2(t.getSeconds());
    var line = ts + ' ' + tag + (extra === undefined || extra === null ? '' : ' | ' + String(extra));
    fm.writeString(fp, old + line + '\n');
  } catch (e) {}
  /* 已移除: 原先此处用悬空 evaluateJavaScript 抢写 foot, 不 await 不 catch,
     会污染 WebView 串行 JS 队列, 使后续 applyData/swBusy 调用挂住 -> 换股假成功、
     前端 never 收到 applyData、40s 后翻红。只保留文件日志, 不再触碰 WebView。 */
}

async function showWeb(ctx) {
  /* ===== 版A(前端自治) =====
     本函数不再取数、不再计算、不再注入。
     页面内的启动器 hsBoot 自己 fetch腾讯K线 + 跑同源缠论算法 + 自己渲染。
     宿主只负责: 包首屏 payload(供秒开) -> loadHTML -> present -> waitForClose。
     由此彻底消除 evaluateJavaScript 队列中毒(所有悬空注入已删除)。
     持仓: 本版为只读快照, 通过 __HSCFG.pos 注入, 前端只显示不可改。 */
  tr('showWeb.enter', 'code=' + ctx.code);
  var wv = new WebView();
  /* [SCAN-ONCE] loadScan 内含多路径探测与读盘, 只读一次同时供 payload 与 cfg 使用,
     避免两次读盘结果不一致 + 减少主线程阻塞。 */
  var _scanOnce = (function(){
  /* [SCAN-INLINE] 宿主内联快照: Scriptable 中 ctx.scan/jloadScan/loadScan 三级全灭, */
  /* 唯一通道是把扫描结果烧进脚本。来源 qiyun_scan.json, tradeDate=2026-11-02, */
  /* 全池 5023 只, 此处内联前 300 只(按20日涨幅降序)。 */
  var _SNAP = {"time":"2026-11-02 05:10:48","tradeDate":"2026-11-02","total":5025,"klineOk":5013,"fmt":"arr8","boards":[["白酒Ⅱ",18,6.88,12.92],["影视院线",14,-0.3,10.83],["数字媒体",14,-5.79,9.23],["出版",26,-0.7,9.18],["休闲食品",18,5.41,5.34],["银行Ⅱ",42,3.17,4.87],["游戏Ⅱ",21,-1.05,4.72],["照明设备Ⅱ",10,-1.67,2.23],["铁路公路",31,-0.4,1.55],["航空机场",11,1.79,1.21],["酒店餐饮",8,3.08,0.81],["饮料乳品",20,0.76,0.03],["小家电",19,-2.36,-0.32],["调味发酵品Ⅱ",12,-2.63,-0.9],["医药商业",27,-2.06,-1.01],["白色家电",8,1.86,-1.73],["电视广播Ⅱ",9,-5.09,-2.03],["航运港口",32,2.08,-2.55],["中药Ⅱ",56,-1.42,-2.61],["广告营销",24,-5.57,-2.9],["一般零售",47,-2.84,-3.01],["基础建设",34,-3.37,-3.14],["油服工程",9,-3.73,-3.33],["工程机械",24,-1,-3.46],["饲料",14,-2.9,-3.52],["保险Ⅱ",5,0.42,-3.54],["证券Ⅱ",48,-2.42,-3.92],["食品加工",19,-2.45,-4.16],["电机Ⅱ",23,-6.3,-4.69],["贸易Ⅱ",11,-2.19,-4.93],["多元金融",23,-1.98,-5.08],["普钢",22,-4.02,-5.39],["房屋建设Ⅱ",7,-3.94,-5.42],["专业连锁Ⅱ",6,-3.73,-5.59],["IT服务Ⅱ",100,-7.71,-5.81],["乘用车",8,-2.17,-5.9],["汽车服务",5,-6.01,-6.39],["养殖业",20,-3.12,-6.4],["物流",40,-3.92,-6.61],["航天装备Ⅱ",8,-0.91,-6.68],["煤炭开采",25,-0.3,-6.95],["农产品加工",19,-2.76,-7.11],["医疗器械",106,-4.24,-7.4],["黑色家电",9,-6.6,-7.44],["炼化及贸易",27,-3,-7.51],["非白酒",11,-2.33,-7.51],["旅游及景区",19,-0.34,-7.54],["电力",101,-3.02,-7.71],["饰品",12,-3.95,-7.98],["轨交设备Ⅱ",22,-5.73,-8.06],["水泥",20,-5.57,-8.18],["软件开发",111,-9.83,-8.21],["纺织制造",26,-4.22,-8.26],["汽车零部件",198,-4.59,-8.41],["装修建材",26,-5,-8.53],["燃气Ⅱ",22,-2.94,-8.87],["地面兵装Ⅱ",10,-10.5,-9.07],["专业服务",25,-5.44,-9.07],["通信服务",31,-6.52,-9.3],["服装家纺",44,-4.52,-9.39],["化学制药",124,-4.61,-9.63],["动物保健Ⅱ",8,-6.41,-9.7],["航空装备Ⅱ",44,-8.04,-9.86],["医疗服务",50,0.9,-9.99],["个护用品",11,-5.8,-10.12],["商用车",13,-4.66,-10.17],["冶钢原料",9,-4.4,-10.19],["化妆品",9,-8.37,-10.31],["光伏设备",51,-3.49,-10.43],["军工电子Ⅱ",53,-5.15,-10.65],["特钢Ⅱ",10,-6.4,-10.7],["互联网电商",14,-6.2,-10.72],["厨卫电器",7,-8.7,-10.72],["环境治理",87,-4.89,-10.73],["焦炭Ⅱ",6,-3.59,-10.89],["计算机设备",68,-8.2,-10.95],["造纸",19,-4.83,-11.03],["教育",10,-5.94,-11.43],["文娱用品",19,-6.22,-11.48],["专业工程",29,-4.47,-11.49],["生物制品",49,-4,-11.53],["电网设备",112,-6.1,-11.69],["自动化设备",71,-7.32,-11.69],["包装印刷",35,-5.73,-11.77],["电池",83,-6.18,-11.83],["化学纤维",19,-5.97,-11.87],["农化制品",52,-5.71,-12.17],["综合Ⅱ",18,-7.21,-12.26],["房地产开发",61,-6.94,-12.46],["专用设备",151,-6.3,-12.52],["家居用品",57,-6.62,-12.84],["家电零部件Ⅱ",24,-4.92,-12.89],["通用设备",191,-5.37,-12.99],["装修装饰Ⅱ",14,-6.24,-13.01],["塑料",61,-5.21,-13.02],["航海装备Ⅱ",10,-9.2,-13.31],["摩托车及其他",12,-6.22,-13.33],["工业金属",51,-4.92,-13.37],["橡胶",14,-7.05,-13.56],["化学原料",48,-6.1,-13.68],["化学制品",147,-5.95,-14],["小金属",24,-4.1,-14.29],["环保设备Ⅱ",21,-5.26,-15.2],["工程咨询服务Ⅱ",34,-8.05,-15.33],["房地产服务",7,-6.53,-15.4],["消费电子",78,-8.39,-15.99],["风电设备",26,-3.52,-16.51],["非金属材料Ⅱ",10,-0.82,-16.77],["能源金属",12,-7.13,-16.9],["种植业",16,-6.24,-17.4],["金属新材料",29,-6.69,-17.53],["光学光电子",81,-7.55,-17.76],["玻璃玻纤",13,-4.99,-18.56],["贵金属",13,-11.7,-19.46],["其他电源设备Ⅱ",31,-5.58,-19.62],["其他电子Ⅱ",28,-9.39,-20.38],["通信设备",77,-11.28,-23.43],["电子化学品Ⅱ",33,-5.86,-25.2],["半导体",165,-9.7,-26.37],["元件",56,-9.58,-27.21]],"rows":[["600000","浦发银行",10.19,1.7,5.82,11.14,73141,"银行Ⅱ"],["600004","白云机场",8.15,1.24,3.16,6.96,10537,"航空机场"],["600006","东风股份",4.97,2.26,-3.5,-14.75,5460,"商用车"],["600007","中国国贸",21.52,-3.15,-3.11,7.93,7501,"房地产开发"],["600008","首创环保",2.76,0,0,3.36,15867,"环境治理"],["600009","上海机场",24.48,1.49,3.25,9.44,29690,"航空机场"],["600011","华能国际",7.4,-1.33,0.68,6.63,46237,"电力"],["600012","皖通高速",17.57,-1.68,-2.06,13.35,10561,"铁路公路"],["600015","华夏银行",6.58,2.97,4.11,6.47,94780,"银行Ⅱ"],["600016","民生银行",3.46,-2.26,-0.29,0.58,106387,"银行Ⅱ"],["600017","日照港",2.71,0.37,-2.52,-1.81,6678,"航运港口"],["600018","上港集团",5.77,-0.52,5.87,8.26,40098,"航运港口"],["600019","宝钢股份",6.12,1.49,2,5.52,44356,"普钢"],["600020","中原高速",4.31,9.67,12.21,13.68,34003,"铁路公路"],["600021","上海电力",11.12,-1.07,-6.48,-12.92,18440,"电力"],["600022","山东钢铁",1.25,0.81,-1.57,-1.57,8476,"普钢"],["600023","浙能电力",5.38,2.09,2.48,4.06,17213,"电力"],["600025","华能水电",10.74,0.47,3.97,8.81,25519,"电力"],["600026","中远海能",19.53,2.9,2.36,-6.78,71135,"航运港口"],["600027","华电国际",5.13,0.79,-1.35,4.91,28383,"电力"],["600028","中国石化",5.9,0,6.12,11.11,109125,"炼化及贸易"],["600029","南方航空",4.91,1.03,2.94,1.87,21591,"航空机场"],["600030","中信证券",25.44,4.69,-0.97,-1.93,401267,"证券Ⅱ"],["600031","三一重工",17.93,0.96,-1.86,4.3,64214,"工程机械"],["600032","浙江新能",6.72,0.9,-4,-9.56,10138,"电力"],["600033","福建高速",3.67,0.82,2.23,2.23,5571,"铁路公路"],["600035","楚天高速",3.8,-0.78,4.11,4.11,8125,""],["600036","招商银行",43.18,-0.85,1.58,6.23,331220,"银行Ⅱ"],["600037","歌华有线",6.51,4.83,-7.67,-6.34,16924,"电视广播Ⅱ"],["600038","中直股份",25.68,0.12,-5.97,-4.11,13872,"航空装备Ⅱ"],["600039","四川路桥",8.42,-0.47,-0.47,-1.86,14297,"基础建设"],["600048","保利发展",5.4,0,-4.09,-3.74,57839,"房地产开发"],["600050","中国联通",4.41,0.46,0,7.02,46221,"通信服务"],["600051","宁波联合",5.55,0.54,-6.39,-10.88,3055,"综合Ⅱ"],["600052","东望时代",3.61,1.69,-3.73,-2.7,3321,"电力"],["600054","黄山旅游",10.31,1.28,-0.1,-1.9,2976,""],["600055","万东医疗",10.37,2.67,-6.74,-0.77,5406,""],["600056","中国医药",8.8,-0.56,-2.44,-0.57,7008,"医药商业"],["600057","厦门象屿",6.15,2.67,1.82,1.99,14954,"物流"],["600058","五矿发展",8.22,2.11,-5.08,-5.08,4906,"贸易Ⅱ"],["600059","古越龙山",8.25,1.48,-1.08,-29.58,22809,""],["600060","海信视像",26.6,0.64,3.1,-2.35,26176,"黑色家电"],["600061","国投资本",6.18,5.46,0.98,1.31,37882,"证券Ⅱ"],["600062","华润双鹤",15.63,1.56,-4.98,-2.19,10593,"化学制药"],["600063","皖维高新",4.66,0.87,-8.61,-12.71,7382,"化学纤维"],["600064","南京高科",7.8,0.65,-1.01,2.36,8919,"房地产开发"],["600066","宇通客车",28.94,-0.62,1.15,10.37,26414,"商用车"],["600067","冠城新材",2.33,3.1,-4.9,-9.69,5356,""],["600071","凤凰光学",14.02,-0.99,-9.22,-13.49,4507,"光学光电子"],["600072","中船科技",8.35,1.09,-6.18,-4.46,13283,"风电设备"],["600073","光明肉业",4.89,-2.4,-7.4,-10.62,5563,""],["600075","新疆天业",3.91,0.51,-9.7,-13.69,4765,""],["600076","康欣新材",1.92,0,-4.95,-8.57,2437,"包装印刷"],["600078","澄星股份",9.09,2.02,4.12,-5.9,13154,""],["600081","东风科技",9.42,-0.11,-4.95,-11.64,3083,"汽车零部件"],["600085","同仁堂",24.88,-0.76,-1,6.6,18963,"中药Ⅱ"],["600088","中视传媒",12.76,7.68,0.71,1.03,12941,"影视院线"],["600089","特变电工",17.38,0.06,-2.36,0.7,49010,"电网设备"],["600094","大名城",4.43,-1.56,-8.28,11.59,10633,"房地产开发"],["600095","湘财股份",7.03,4.61,-11.9,-17.49,26300,"证券Ⅱ"],["600096","云天化",24.97,1.01,-6.34,-8.03,24568,"农化制品"],["600097","开创国际",8.31,-2.12,-6.95,-10.08,3374,"渔业"],["600098","广州发展",6.8,1.49,7.26,8.8,16901,"电力"],["600099","林海股份",7.94,-0.5,-9.36,-15.17,3422,"摩托车及其他"],["600100","同方股份",6.2,4.2,-4.02,-4.32,16330,"计算机设备"],["600101","明星电力",7.3,0.83,1.11,-6.05,3771,"电力"],["600103","青山纸业",2.82,1.08,-6.62,-17.54,17721,"造纸"],["600104","上汽集团",10.57,3.42,-2.76,-1.86,43741,"乘用车"],["600105","永鼎股份",22.36,2.8,-14.42,-41.52,173032,"通信设备"],["600106","重庆路桥",4,0,-4.77,-7.42,3314,"铁路公路"],["600108","亚盛集团",3.09,0.65,-7.21,-20.97,17066,"种植业"],["600109","国金证券",8.45,10.03,5.62,5.62,48916,"证券Ⅱ"],["600110","诺德股份",8.25,0.73,-13.9,-24.26,30373,"电池"],["600111","北方稀土",35.24,3.01,-2.92,-0.96,116497,"小金属"],["600113","浙江东日",24.1,-2.11,-7.38,-14.5,26541,"一般零售"],["600114","东睦股份",20.36,-4.59,-8.49,-19.17,37175,"通用设备"],["600115","中国东航",3.3,1.54,2.48,0,33631,"航空机场"],["600116","三峡水利",5.77,0.7,-2.04,-5.73,8482,"电力"],["600117","西宁特钢",1.95,0.52,-4.41,-8.45,1829,"特钢Ⅱ"],["600118","中国卫星",55.08,-1.48,8.62,-1.84,216875,"航天装备Ⅱ"],["600120","浙江东方",4.16,-2.8,-9.19,-9.39,16531,"多元金融"],["600121","郑州煤电",4.13,1.98,-1.2,-19.02,22868,""],["600123","兰花科创",6.23,-2.5,-2.96,-10.76,12498,"煤炭开采"],["600125","铁龙物流",5.32,3.7,2.1,3.69,8820,"铁路公路"],["600126","杭钢股份",5.15,1.78,-7.54,-13.01,10121,"普钢"],["600127","金健米业",9.74,2.1,-12.81,-34.43,88208,"农产品加工"],["600128","苏豪弘业",7.67,1.05,-5.66,-10.92,2278,""],["600129","太极集团",12.3,1.32,-4.43,-7.8,5860,"中药Ⅱ"],["600130","波导股份",3.87,-1.02,-7.64,-14.57,4438,""],["600131","国网信通",13.76,1.55,-8.38,-1.99,9014,"IT服务Ⅱ"],["600132","重庆啤酒",38.96,1.86,2.72,3.62,15506,"非白酒"],["600133","东湖高新",7.08,0.57,-4.07,-8.42,7785,""],["600135","乐凯胶片",6.62,0.3,-6.36,-10.66,3763,"塑料"],["600137","浪莎股份",16.44,4.71,-2.26,-8.11,5109,"服装家纺"],["600138","中青旅",6.64,2.15,-3.36,-4.47,3317,"旅游及景区"],["600141","兴发集团",22.3,0.95,-5.95,-17.62,31369,"农化制品"],["600143","金发科技",11.95,-0.08,-6.79,-7.22,22809,"塑料"],["600148","长春一东",13.34,-1.04,-10.28,-15.18,5812,""],["600149","廊坊发展",4.3,-0.92,-9.13,-15.08,3304,"电力"],["600150","中国船舶",34.2,2.43,-2.76,-9.09,228442,"航海装备Ⅱ"],["600151","航天机电",8.11,1.38,-4.36,-11.66,18618,"汽车零部件"],["600152","维科技术",6.32,0.96,-4.68,-16.4,6905,"电池"],["600153","建发股份",8.64,2.01,-0.23,2.01,20720,"物流"],["600155","华创云信",5.36,2.68,-5.47,-7.75,16340,"证券Ⅱ"],["600156","华升股份",6.17,1.48,-5.95,-25.3,3875,"纺织制造"],["600157","永泰能源",1.36,-1.45,-1.44,-4.2,37444,"电力"],["600158","中体产业",6.74,2.9,-1.75,-2.89,14269,"体育Ⅱ"],["600159","大龙地产",2.26,-0.44,-7.76,-16.91,3058,""],["600160","巨化股份",29.37,2.12,-3.01,-12.43,41012,"化学制品"],["600161","天坛生物",12.43,0.97,-1.43,1.8,12509,"生物制品"],["600162","香江控股",3,-0.66,-9.09,-31.66,12414,"房地产开发"],["600163","中闽能源",4.92,0.82,-3.71,-8.36,6319,"电力"],["600165","宁科生物",2.73,0.37,-5.54,-18.99,1626,"化学制品"],["600166","福田汽车",2.44,0.41,-2.78,-10.91,15454,"商用车"],["600167","联美控股",5,4.38,-4.21,-8.76,4968,"电力"],["600168","武汉控股",4.26,0.71,-0.23,-2.07,1653,"环境治理"],["600170","上海建工",2.13,2.4,-1.39,-1.84,19437,"房屋建设Ⅱ"],["600171","上海贝岭",19.46,2.1,-7.11,-12.26,12600,"半导体"],["600172","黄河旋风",11.16,5.18,-1.67,-32.36,112915,"通用设备"],["600173","卧龙新能",4.81,-1.43,-6.24,-16.06,4198,"房地产开发"],["600176","中国巨石",27.97,1.05,-9.37,-28.2,236605,"玻璃玻纤"],["600177","雅戈尔",8.52,4.41,3.77,3.02,35040,"服装家纺"],["600178","东安动力",8.33,0.12,-19.83,-17.36,13895,""],["600179","安通控股",3.89,2.1,-2.01,-11.16,9988,"航运港口"],["600182","S佳通",11.47,-2.63,-5.84,-6.76,2518,"汽车零部件"],["600183","生益科技",82.42,-5.26,-17.83,-37.57,502283,"元件"],["600184","光电股份",13.82,0.66,-11.98,-23.53,12568,"地面兵装Ⅱ"],["600185","珠免集团",4.14,4.28,-4.83,-11.16,8875,""],["600186","莲花控股",8.43,2.06,-11.73,-29.87,58982,"调味发酵品Ⅱ"],["600188","兖矿能源",18.82,-2.69,2.73,-3.29,54061,"煤炭开采"],["600189","泉阳泉",9.72,9.95,14.76,18.68,89217,""],["600191","华资实业",7.73,-0.51,-5.5,-12.75,2813,"农产品加工"],["600192","长城电工",6.48,-4.71,-20.78,-9.5,11469,"电网设备"],["600195","中牧股份",6.12,1.66,-8.4,-8.4,2385,"动物保健Ⅱ"],["600196","复星医药",22.83,0.75,-2.69,-1.76,23963,"化学制药"],["600197","伊力特",9.43,3.97,2.06,2.73,8866,"白酒Ⅱ"],["600198","大唐电信",6.19,1.98,-10.29,-14.62,4825,"通信设备"],["600199","金种子酒",7.72,9.97,5.75,13.03,44971,""],["600201","生物股份",12.3,1.49,-5.53,7.8,12729,"动物保健Ⅱ"],["600202","哈空调",4.78,0,-3.82,-7.18,14530,"通用设备"],["600203","福日电子",7.92,1.15,-8.65,-18.18,5953,"消费电子"],["600206","有研新材",33.34,4.45,-13.91,-35.5,146089,"半导体"],["600207","安彩高科",4.11,0.98,-3.97,-24.73,4715,""],["600208","衢州发展",2.56,2.4,-5.51,-8.54,10908,"房地产开发"],["600210","紫江企业",6.58,1.7,1.86,5.97,9468,"包装印刷"],["600211","西藏药业",38.98,7.95,6.5,8.4,38328,"生物制品"],["600212","绿能慧充",4.51,2.5,-8.32,-20.56,4219,"其他电源设备Ⅱ"],["600215","派斯林",6.1,-4.24,0.16,-0.49,25049,"自动化设备"],["600216","浙江医药",10.71,0.75,-10.97,-13,11622,"化学制药"],["600217","中再资环",2.77,0.36,-10.06,-13.98,3312,"环境治理"],["600218","全柴动力",6.83,1.34,-7.84,-13.78,2139,""],["600219","南山铝业",4.28,0.23,-0.23,1.18,23485,"工业金属"],["600221","海航控股",1.17,1.74,-2.52,-4.13,15745,"航空机场"],["600222","太龙药业",6.63,2,1.07,-17.72,6734,"中药Ⅱ"],["600223","福瑞达",5.33,1.91,-4.84,-5.35,2704,"化妆品"],["600226","亨通股份",4,1.52,-7.19,-24.24,20131,"电力"],["600227","赤天化",3.08,0.65,-7.23,-18.09,11978,"农化制品"],["600228","返利科技",8.27,1.22,-7.41,-18.64,8132,"数字媒体"],["600229","城市传媒",5.69,10.06,-4.85,-0.52,14456,"出版"],["600230","沧州大化",11.82,4.6,-0.84,-12.91,12701,"化学制品"],["600231","凌钢股份",1.46,-2.67,-6.41,-9.32,2606,"普钢"],["600232","金鹰股份",5.62,1.44,-10.11,-18.96,2799,"专用设备"],["600233","圆通速递",17.72,1.61,1.43,-1.77,25497,"物流"],["600234","科新发展",16.12,-0.43,-6.65,-18.36,1805,"装修装饰Ⅱ"],["600235","民丰特纸",5.35,-0.19,-4.97,-9.78,3040,""],["600236","桂冠电力",8.78,-1.13,-4.46,-6.09,5278,"电力"],["600237","铜峰电子",7.46,1.22,-9.58,-15.03,9389,"元件"],["600241","时代万恒",8.27,5.35,-11.68,2.49,28025,"电池"],["600246","万通发展",8.78,-2.55,-17.42,-32.07,49292,"房地产开发"],["600248","陕建股份",2.53,-6.99,-8.99,-9.32,8303,"房屋建设Ⅱ"],["600249","两面针",4.69,-0.64,-6.76,-12.01,2163,"个护用品"],["600250","南京商旅",7.97,0.63,-5.8,-10.36,2949,"旅游及景区"],["600251","冠农股份",9.05,0.56,-1.84,-8.86,6377,"农产品加工"],["600252","中恒集团",2.17,1.4,1.4,0,12771,"中药Ⅱ"],["600255","鑫科材料",2.8,0,-8.79,-15.41,8000,"金属新材料"],["600256","广汇能源",6.81,-3.13,-1.3,0.15,76631,"煤炭开采"],["600257","大湖股份",4.72,1.29,-4.85,-13.89,5294,"渔业"],["600258","首旅酒店",12.98,4.42,13.18,18.02,75513,"酒店餐饮"],["600259","中稀有色",57.97,10,-0.51,-21.69,83853,"小金属"],["600261","阳光照明",4.5,10.02,35.95,37.2,7205,"照明设备Ⅱ"],["600262","北方股份",14.24,-1.39,-0.14,-2.33,7880,"专用设备"],["600266","城建发展",3.84,-0.78,-4.48,-9.86,6798,"房地产开发"],["600267","海正药业",12.86,-0.69,-9.7,11.35,28005,"化学制药"],["600268","国电南自",9.27,2.66,-5.5,-6.26,7497,"电网设备"],["600269","赣粤高速",3.99,0.76,0.5,7.24,5047,"铁路公路"],["600271","航天信息",7.18,1.7,-0.28,9.77,23363,"IT服务Ⅱ"],["600272","开开实业",13.31,4.47,3.5,-12.08,26514,"医药商业"],["600273","嘉化能源",6.2,-0.48,0.16,0.81,7303,""],["600276","恒瑞医药",48.84,0.78,3.87,9.78,188849,"化学制药"],["600278","东方创业",6.13,0,-2.85,-5.26,2525,"贸易Ⅱ"],["600279","重庆港",4.15,-0.95,2.21,-2.58,2309,""],["600280","中央商场",2.79,2.57,-3.13,-7,8956,"一般零售"],["600281","华阳新材",5.51,2.04,4.95,20.31,26083,"小金属"],["600282","南钢股份",4.27,-0.93,2.15,-3.39,9777,"普钢"],["600283","钱江水利",7.43,-1.33,-4.74,-6.19,1453,"环境治理"],["600284","浦东建设",5.06,4.33,-1.18,0.4,7972,"基础建设"],["600285","羚锐制药",22.7,3.18,10.24,21.83,71141,"中药Ⅱ"],["600287","苏豪时尚",4.41,-0.23,-6.36,-10.89,1937,""],["600288","大恒科技",9.85,2.28,-6.01,-5.38,14332,"软件开发"],["600292","电投水电",9.55,-1.34,-5.91,-13.5,7261,"电力"],["600293","三峡新材",3.64,9.97,-17.65,15.19,46678,""],["600295","鄂尔多斯",14.53,-3.46,2.61,13.87,11864,"冶钢原料"],["600298","安琪酵母",36.97,3.97,-2.04,-4.37,35534,"调味发酵品Ⅱ"],["600299","安迪苏",8.09,10.07,3.98,0.37,31159,"化学制品"],["600300","维维股份",3.05,6.64,4.45,0.33,15723,""],["600301","华锡有色",42.89,3.03,-5.97,-11.06,25584,"小金属"],["600303","曙光股份",2.57,-1.53,-9.19,-14.9,8665,"商用车"],["600305","恒顺醋业",6.91,1.92,1.47,3.29,7139,""],["600307","酒钢宏兴",1.32,0,-5.04,-8.33,5222,"普钢"],["600308","华泰股份",2.86,-4.98,-7.74,-11.18,3140,"造纸"],["600309","万华化学",70.17,-0.04,3.7,1.08,99064,"化学制品"],["600310","广西能源",4.14,1.22,-3.27,-8.41,8957,"电力"],["600312","平高电气",21.48,4.58,-1.92,10.66,43098,"电网设备"],["600313","农发种业",5.58,1.64,-2.28,-14.29,9852,"种植业"],["600315","上海家化",16.98,1.13,-7.16,-5.09,11981,"化妆品"],["600316","洪都航空",32.68,1.62,-12.5,-1.12,28406,"航空装备Ⅱ"],["600318","新力金融",6.11,3.38,-6.3,-10.16,8898,"多元金融"],["600319","亚星化学",5.29,-1.86,-10.49,-14.26,2621,"化学原料"],["600320","振华重工",4.22,-0.24,1.2,6.05,12114,"专用设备"],["600322","津投城开",2.39,0,-1.65,-10.15,3035,"房地产服务"],["600323","瀚蓝环境",30.82,-2.41,-2.03,6.65,12856,"环境治理"],["600325","华发股份",2,-1.48,-23.08,-25.37,14370,"房地产开发"],["600326","西藏天路",5.79,0.52,-10.51,-13.19,4951,"水泥"],["600327","大东方",3.92,1.82,3.43,3.16,8175,"一般零售"],["600328","中盐化工",5.36,2.68,-3.77,-3.94,5825,""],["600329","达仁堂",42.42,5.26,1.58,20.55,32755,"中药Ⅱ"],["600330","天通股份",17.25,-4.64,-18.55,-37.94,116876,"电子化学品Ⅱ"],["600331","宏达股份",10.3,0.68,-6.7,-12.41,28710,"农化制品"],["600332","白云山",19.89,1.43,-0.05,2.26,15216,"中药Ⅱ"],["600333","长春燃气",5.45,-0.55,-1.8,-18.66,5344,"燃气Ⅱ"],["600335","国机汽车",5.13,1.18,-0.58,0,4930,""],["600336","澳柯玛",5.52,2.03,-6.44,-11.82,3510,""],["600338","西藏珠峰",10.79,-0.46,-2.26,-6.98,17243,"工业金属"],["600339","中油工程",3.16,-0.63,-4.24,-1.56,12371,"油服工程"],["600343","航天动力",16.68,0.91,-0.66,-16.93,26761,"通用设备"],["600345","长江通信",39.33,10.01,1.71,-15.78,16666,"通信设备"],["600346","恒力石化",15.78,-0.82,2.01,-3.96,30632,"炼化及贸易"],["600348","华阳股份",8.69,-0.46,3.7,-2.25,20366,"煤炭开采"],["600350","山东高速",11.3,0.27,3.38,11.98,9469,"铁路公路"],["600351","亚宝药业",7.07,-1.26,3.21,3.51,16880,"中药Ⅱ"],["600352","浙江龙盛",11.15,1.83,-0.45,-8.98,36098,"化学制品"],["600353","旭光电子",18.84,0.75,-15.2,-35.65,51894,"其他电子Ⅱ"],["600354","敦煌种业",6.61,0.92,-9.09,-26.34,19135,"种植业"],["600356","恒丰纸业",8.54,0.47,-8.66,-22.78,5773,"造纸"],["600358","国旅联合",5.02,-4.92,-1.95,-10.68,5154,""],["600359","新农开发",5.7,-0.87,-6.1,-23.18,5152,"种植业"],["600360","华微电子",8.21,0.86,-11.43,-24.05,15358,"半导体"],["600361","创新新材",3.33,0.91,-2.35,-2.06,8152,"工业金属"],["600362","江西铜业",31.74,-1.46,-11.66,-22.43,76973,"工业金属"],["600366","宁波韵升",9.81,0.31,-6.31,-8.33,16529,"金属新材料"],["600367","红星发展",26.12,1.79,-2.65,-26.38,19356,"化学原料"],["600368","五洲交通",4.2,0.48,-0.24,2.44,2912,"铁路公路"],["600369","西南证券",3.85,4.62,-0.26,0.26,16364,"证券Ⅱ"],["600371","万向德农",9.75,0.93,-7.33,-31.74,18068,"种植业"],["600372","中航机载",11.04,1.47,-4.41,-1.69,15089,"航空装备Ⅱ"],["600373","中文传媒",7.41,1.79,-3.39,0.54,12826,"出版"],["600375","汉马科技",3.2,0.95,-7.51,-11.36,3305,"商用车"],["600376","首开股份",2.6,0.78,-8.13,-17.98,6232,"房地产开发"],["600377","宁沪高速",13.76,-0.51,1.32,7.15,12099,"铁路公路"],["600378","昊华科技",30.94,2.01,-10.76,-26.19,49498,"化学制品"],["600379","宝光股份",10.74,1.32,-8.91,-24.06,6091,"电网设备"],["600380","健康元",10.29,2.39,6.64,13.22,15037,"化学制药"],["600382","广东明珠",5.25,0.19,-2.42,-5.41,2034,"冶钢原料"],["600383","金地集团",2.11,0.96,-5.78,-11.67,7828,"房地产开发"],["600386","北巴传媒",3.32,1.84,-4.87,-5.68,3189,"汽车服务"],["600388","紫金龙净",16.69,2.96,-0.12,-2.17,12504,"环保设备Ⅱ"],["600389","江山股份",15.14,0.6,-10.15,-13.68,6866,"农化制品"],["600390","五矿资本",4.58,1.33,-3.38,-4.19,17710,"多元金融"],["600391","航发科技",37.07,0.14,-10.35,-11.04,34226,"航空装备Ⅱ"],["600392","盛和资源",15.09,3.07,-5.33,-25.04,54738,"小金属"],["600395","盘江股份",5.09,1.8,6.26,1.39,20183,"煤炭开采"],["600396","华电辽能",8.99,0.33,-13.04,-28.12,26591,"电力"],["600397","江钨装备",12.14,1.17,-10.07,-24.6,32883,"专用设备"],["600398","海澜之家",5.91,2.6,1.37,9.87,21215,"服装家纺"],["600399","抚顺特钢",4.01,0.75,-5.87,-4.98,9537,"特钢Ⅱ"],["600400","红豆股份",3.01,0,-9.61,-9.34,10598,""],["600403","大有能源",5.5,-1.26,-5.82,-24.76,17713,"煤炭开采"],["600405","动力源",3.99,1.79,-4.78,-21.5,2236,"其他电源设备Ⅱ"],["600406","国电南瑞",23.48,1.38,-2.09,4.4,70197,"电网设备"],["600408","安泰集团",3.2,-0.62,-5.6,5.96,19859,"焦炭Ⅱ"],["600409","三友化工",5.31,1.34,-5.18,-13.09,9372,"化学原料"],["600410","华胜天成",11.09,1.56,-9.17,-23.73,28079,"IT服务Ⅱ"],["600415","小商品城",11.54,1.23,-0.09,7.36,39491,"一般零售"],["600416","湘电股份",8.01,3.89,-1.11,-1.11,13653,"电机Ⅱ"],["600418","江淮汽车",18.05,-1.9,-10.51,-28.43,113436,"商用车"],["600419","天润乳业",9.21,3.14,2.11,5.38,8683,"饮料乳品"],["600420","国药现代",8.23,0.86,-0.36,0.24,3638,"化学制药"],["600422","昆药集团",8.71,0.46,-2.68,8.47,4726,"中药Ⅱ"],["600425","青松建化",3.35,-3.46,-6.96,-6.44,7998,"水泥"],["600426","华鲁恒升",19.46,2.1,1.04,1.78,46173,"农化制品"],["600428","中远海特",11.59,1.05,11.55,7.31,40964,"航运港口"],["600429","三元股份",4.38,1.62,-4.99,-7.98,2997,"饮料乳品"],["600433","冠豪高新",2.95,1.37,-5.14,-7.52,5562,"造纸"],["600435","北方导航",11.08,0.45,-12.21,1.93,20374,"地面兵装Ⅱ"],["600436","片仔癀",126.8,-1.39,0.43,9.69,51087,"中药Ⅱ"],["600438","通威股份",11.39,2.98,-1.73,2.89,60611,"光伏设备"],["600444","国机通用",12.17,0.5,-9.87,-16.45,3196,"专用设备"],["600446","金证股份",10.16,8.43,-5.32,-0.59,25918,"IT服务Ⅱ"],["600448","华纺股份",2.53,0,-8,-17.59,4941,"纺织制造"],["600449","宁夏建材",11.21,1.26,-5.88,-9.82,2426,"水泥"],["600452","涪陵电力",8.21,2.37,-2.73,-5.52,13094,"电力"],["600455","博通股份",21.65,2.12,-3.65,-11.17,4589,"教育"],["600456","宝钛股份",23.37,-0.04,-3.43,-4.1,6283,"小金属"],["600458","时代新材",9.41,-3.59,-7.65,-12.3,16270,"综合Ⅱ"],["600459","贵研铂业",16.13,2.67,-4.67,-9.94,20417,"小金属"],["600460","士兰微",23,0.52,-7.86,-26.78,71941,"半导体"],["600461","洪城环境",8.71,0.35,0.23,0.11,10800,"环境治理"],["600463","空港股份",6.77,-0.15,-9.01,-17.24,1643,"房地产开发"],["600467","好当家",2.17,0.93,-1.83,-10.79,5832,""],["600468","百利电气",5.17,0.39,-6.85,-11.32,3332,"电网设备"],["600469","风神股份",4.36,-0.91,-7.43,-10.84,4187,"汽车零部件"],["600470","六国化工",4.66,1.3,-9.16,-14.18,3886,"农化制品"],["600475","华光环能",12.16,3.05,-3.26,-15.26,5149,"电力"],["600477","杭萧钢构",2.24,0.45,-4.68,-4.68,3071,"专业工程"],["600478","科力远",4.04,1.76,-8.41,-6.93,6893,"电池"],["600479","千金药业",10.6,1.53,-0.66,-11.68,13455,"中药Ⅱ"],["600480","凌云股份",7.62,1.06,-5.11,-0.52,9162,"汽车零部件"],["600481","双良节能",3.48,-3.33,-8.64,-10.05,11082,""],["600482","中国动力",31.09,4.36,-0.48,-7.56,56704,"其他电源设备Ⅱ"],["600483","福能股份",10.49,-2.96,-0.38,-4.64,15014,"电力"],["600486","扬农化工",55.51,1.57,7.35,8.63,24481,"农化制品"],["600487","亨通光电",43.53,2.62,-9.45,-28.23,415746,"通信设备"],["600488","津药药业",4.82,1.9,-3.79,-23.13,12348,"化学制药"],["600489","中金黄金",18.42,-4.21,-10.15,-12.08,113705,"贵金属"],["600490","鹏欣资源",5.26,-1.68,-11.15,-19.2,27123,"工业金属"],["600493","凤竹纺织",5.12,0.79,-11.88,-20.5,4273,"纺织制造"],["600495","晋西车轴",3.97,1.28,-4.35,-2.22,2906,"轨交设备Ⅱ"],["600496","精工钢构",3.09,1.31,-3.43,-7.19,6151,"专业工程"],["600497","驰宏锌锗",7.31,0.55,-4.81,-17.1,34178,"工业金属"],["600498","烽火通信",26.76,2.22,-7.53,-27.62,101642,"通信设备"],["600499","科达制造",10.6,-0.75,0.57,-4.68,20148,"专用设备"],["600500","中化国际",4.08,1.24,-7.92,-18.92,12240,"化学制品"],["600501","航天晨光",16.21,-0.55,0.56,11.41,48169,"专用设备"],["600502","安徽建工",3.97,-5.7,-5.69,-3.63,20154,"基础建设"],["600503","华丽家族",2.07,-0.96,-5.48,-15.51,7090,"房地产开发"],["600505","西昌电力",9.09,1.22,-6.1,-12.34,3306,"电力"],["600506","统一股份",19,10.02,7.53,16.07,51517,"炼化及贸易"],["600507","方大特钢",3.98,1.53,-3.64,0.25,5149,"特钢Ⅱ"],["600508","上海能源",8.58,1.54,-4.03,-18.77,11912,"煤炭开采"],["600509","天富能源",6.35,1.6,-4.52,-10.07,6371,"电力"],["600510","黑牡丹",6.74,4.33,16.64,5.16,16212,""],["600511","国药股份",28.46,2.01,2.74,10.1,16612,"医药商业"],["600512","腾达建设",1.89,-0.53,-5.97,-7.8,3347,""],["600513","联环药业",12.62,1.2,-7.07,-15.08,5864,"化学制药"],["600515","海南机场",2.59,0.78,-2.26,-2.63,8932,"航空机场"],["600516","方大炭素",4.38,-1.13,-13.44,-17.2,16258,"冶钢原料"],["600517","国网英大",4.54,1.79,-7.55,-5.43,14242,"多元金融"],["600518","康美药业",1.33,3.91,3.91,0.76,22688,"中药Ⅱ"],["600519","贵州茅台",1441.38,3.54,6.77,15.88,834371,"白酒Ⅱ"],["600520","三佳科技",19.82,0.41,-0.35,-21.91,14868,""],["600521","华海药业",16.49,1.41,-1.43,3.65,34959,"化学制药"],["600522","中天科技",23.63,1.99,-11.4,-24.58,214295,"通信设备"],["600523","贵航股份",11.77,1.38,0.94,-0.08,5134,"汽车零部件"],["600525","长园集团",3.92,-0.51,-6.22,-18.16,4719,"电网设备"],["600526","菲达环保",4.32,0,-4.64,-4.64,2299,"环保设备Ⅱ"],["600527","江南高纤",2.05,3.02,0.49,-4.65,8949,"纺织制造"],["600528","中铁工业",7.01,0.57,-0.28,4.17,5771,"基础建设"],["600529","山东药玻",18.24,1.16,-0.16,0.16,9027,"医疗器械"],["600531","豫光金铅",9.61,-0.83,-2.73,-12.87,17973,"工业金属"],["600533","栖霞建设",1.87,-1.58,-8.33,-16.14,2026,"房地产开发"],["600535","天士力",14.05,1.66,0.65,3.54,19071,"中药Ⅱ"],["600536","中国软件",29.42,2.51,-8.75,-5.01,23535,"IT服务Ⅱ"],["600538","国发股份",4.2,0.24,-2.33,-10.64,3019,"医疗器械"],["600539","狮头股份",11.75,1.12,-11.85,-16.96,6789,"互联网电商"],["600540","新赛股份",3.96,-0.25,-7.91,-29.79,8844,"种植业"],["600545","卓郎智能",2.98,0,-6.6,-25.38,9532,"专用设备"],["600546","山煤国际",11.61,-5.3,-3.56,-11.95,30899,"煤炭开采"],["600547","山东黄金",22.61,-3,-11.33,-13.57,136823,"贵金属"],["600548","深高速",8.66,2.12,4.59,8.79,4485,"铁路公路"],["600549","厦门钨业",33.67,1.94,-3.47,-22.67,75385,"小金属"],["600550","保变电气",9.05,1.91,-5.33,-10.3,12172,"电网设备"],["600551","时代出版",7.4,5.71,-5.37,-2.63,8337,"出版"],["600552","凯盛科技",12.19,3.74,-6.16,-32.01,33837,"光学光电子"],["600556","天下秀",4.5,7.91,-7.42,0.67,29909,"广告营销"],["600557","康缘药业",12.47,1.46,-1.11,1.88,5597,"中药Ⅱ"],["600558","大西洋",5.64,-0.7,1.44,20,33869,"通用设备"],["600559","老白干酒",11.69,4.1,5.7,8.14,34849,"白酒Ⅱ"],["600560","金自天正",10.52,-1.59,-14.19,-9.08,3443,"专用设备"],["600561","江西长运",5.03,0.2,-10.5,-14.46,2541,"铁路公路"],["600562","国睿科技",26.75,-0.82,-10.99,0.07,13631,"军工电子Ⅱ"],["600563","法拉电子",103.23,2.3,1.55,-11.04,46874,"元件"],["600566","济川药业",27.74,0.54,4.09,12.45,22780,"中药Ⅱ"],["600567","山鹰国际",1.18,-1.67,-5.65,-10,13186,""],["600569","安阳钢铁",1.76,2.92,2.33,0.57,10423,"普钢"],["600570","恒生电子",20.76,10.02,-0.38,7.18,93842,"软件开发"],["600571","信雅达",9.75,3.94,-8.46,-3.47,13475,"IT服务Ⅱ"],["600572","康恩贝",4.24,0.71,-0.7,-0.24,11105,"中药Ⅱ"],["600573","惠泉啤酒",12.39,4.47,-2.52,21.49,18215,"非白酒"],["600575","淮河能源",3.08,0.65,-2.84,-1.28,7211,"电力"],["600576","祥源文旅",5.62,9.98,17.33,6.24,14356,"旅游及景区"],["600577","精达股份",6.98,1.6,-3.46,-15.39,24513,"电网设备"],["600578","京能电力",4.86,0.62,-3.75,-6.17,10152,"电力"],["600579","中化装备",6.5,1.88,-5.8,-5.52,2326,""],["600580","卧龙电驱",22.64,-3.45,-12.24,-13.75,83972,"电机Ⅱ"],["600582","天地科技",5.12,1.99,3.23,6.68,11917,"专用设备"],["600583","海油工程",6.56,0,-0.3,1.08,17495,"油服工程"],["600584","长电科技",49.82,1.67,-9.6,-23.87,204933,"半导体"],["600585","海螺水泥",17.84,-1.71,-3.57,7.27,40883,"水泥"],["600586","金晶科技",3.47,-5.96,-7.96,-11.25,6838,"玻璃玻纤"],["600587","新华医疗",12.64,1.61,-2.77,-1.33,7669,""],["600588","用友网络",9.02,1.92,-11.13,-0.99,41379,"软件开发"],["600589","大位科技",5.96,2.41,-9.02,-19.05,15494,"IT服务Ⅱ"],["600590","泰豪科技",6.6,-2.94,-8.33,-18.42,10422,"其他电源设备Ⅱ"],["600592","龙溪股份",15.35,-2.1,0.79,4.36,49461,"通用设备"],["600593","大连圣亚",39.47,-3.45,1.39,-20.3,24338,"旅游及景区"],["600594","益佰制药",3.14,-1.57,-6.01,-13.06,3430,"中药Ⅱ"],["600595","中孚实业",5.63,-1.05,-1.74,-1.74,20853,"工业金属"],["600596","新安股份",8.24,2.11,-17.45,-21.17,17369,"农化制品"],["600597","光明乳业",6.8,0.89,-1.59,0.59,10050,"饮料乳品"],["600598","北大荒",13.66,3.33,-1.3,10.52,23499,"种植业"],["600600","青岛啤酒",51.45,1.66,1.22,3.58,29148,"非白酒"],["600601","方正科技",9.53,-0.52,-1.65,-26.03,186090,"元件"],["600602","云赛智联",14.66,3.31,-8.55,-9.67,15576,"软件开发"],["600603","广汇物流",4.58,0,-3.78,-1.93,4914,"物流"],["600604","市北高新",4.18,1.95,-3.02,-12.37,4471,""],["600605","汇通能源",26.25,3.84,-2.56,-11.82,6448,"一般零售"],["600606","绿地控股",1.26,2.44,-3.82,-10.64,8369,"房地产开发"],["600609","金杯汽车",3.13,-1.88,-9.01,-12.32,6627,"汽车零部件"],["600610","中毅达",6.46,1.1,-6.25,-12.24,5279,"化学原料"],["600611","大众交通",3.85,-2.04,-5.87,-9.84,13540,"铁路公路"],["600612","老凤祥",31.72,-4.08,-2.7,2.26,6908,"饰品"],["600613","神奇制药",6.31,0.32,-3.07,-23.88,16775,"化学制药"],["600615","鑫源智造",8.21,0,-10.37,-12.38,1516,""],["600616","金枫酒业",4.05,1,-2.88,-21.97,5380,"非白酒"],["600617","国新能源",3.05,-0.97,-2.25,-6.75,7304,"燃气Ⅱ"],["600618","氯碱化工",8.83,0.57,-6.16,-7.83,2377,"化学原料"],["600619","海立股份",11.61,5.16,-2.19,-11.99,15769,"家电零部件Ⅱ"],["600620","天宸股份",3.61,-0.82,-12.2,-16.28,3012,"综合Ⅱ"],["600621","华鑫股份",12.4,3.16,-13.6,-11.88,25934,"证券Ⅱ"],["600622","光大嘉宝",2.03,0.5,-6.05,-15.83,3848,""],["600623","华谊集团",8.14,3.3,-2.16,-5.35,11322,"化学原料"],["600626","申达股份",3.53,2.62,-1.68,-6.38,8818,""],["600628","新世界",6.29,-0.63,-3.23,0.48,7084,"一般零售"],["600629","华建集团",13.44,-1.03,-18.59,-15.74,19749,"工程咨询服务Ⅱ"],["600630","龙头股份",6.29,-0.79,-10.01,-20.78,7559,"服装家纺"],["600633","浙数文化",10.71,9.96,-1.38,7.64,34749,"游戏Ⅱ"],["600635","大众公用",3.94,-1.01,-5.95,-10.02,10574,"燃气Ⅱ"],["600637","东方明珠",7.19,-0.55,-14.32,-17.09,36309,"电视广播Ⅱ"],["600638","新黄浦",4.45,-0.22,-6.32,-11.88,3346,""],["600639","浦东金桥",9.25,1.2,-2.73,-3.65,3550,"房地产开发"],["600640","国脉文化",10.78,6.42,-5.85,-13.54,14028,"广告营销"],["600641","先导基电",28.04,-2.4,-17.66,-43.04,144371,"半导体"],["600642","申能股份",8.75,-4.27,-1.57,-0.57,26575,"电力"],["600643","爱建集团",4.31,5.38,9.37,8,27150,"多元金融"],["600644","乐山电力",7.4,0.54,-6.68,-16.48,3575,"电力"],["600645","中源协和",17.2,-0.41,-4.44,-8.36,8963,"生物制品"],["600648","外高桥",8.95,1.02,-3.86,-3.97,2148,"房地产开发"],["600649","城投控股",3.51,-1.13,-6.13,-12,7401,"房地产开发"],["600650","锦江在线",9.75,1.35,-3.08,-4.23,2793,"铁路公路"],["600651","飞乐音响",4.64,0.43,-4.73,-8.68,5823,"汽车零部件"],["600653","申华控股",1.52,0,-5.63,-10.12,2486,"汽车服务"],["600654","中安科",2.65,2.32,-7.67,-11.37,8677,""],["600655","豫园股份",4.46,0.68,-2.61,0.22,4597,"一般零售"],["600657","信达地产",2.47,-0.8,-8.52,-19.54,4828,""],["600658","电子城",3.39,-2.59,-11.02,-16.3,3887,"房地产开发"],["600660","福耀玻璃",54.12,1.18,2.65,2.32,38611,"汽车零部件"],["600661","昂立教育",7.94,3.52,-8.85,-13.8,8322,"教育"],["600662","外服控股",4.28,2.64,1.18,2.64,4162,"专业服务"],["600663","陆家嘴",7.44,-1.98,-13.27,-14.86,14541,"房地产开发"],["600664","哈药股份",5.68,2.34,3.27,-22.51,138492,"化学制药"],["600665","天地源",2.8,-0.71,-8.77,-16.37,2052,"房地产开发"],["600666","奥瑞德",2.89,0.7,-4.95,-9.72,11053,"IT服务Ⅱ"],["600667","太极实业",12.81,0,-8.18,-28.15,104900,"工程咨询服务Ⅱ"],["600668","尖峰集团",6.4,-0.78,-17.95,-12.81,5866,""],["600671","天目药业",16.92,-1.57,-10.99,-22.53,3158,"中药Ⅱ"],["600673","东阳光",23.27,-2.43,-14.96,-23.29,57536,"综合Ⅱ"],["600674","川投能源",17.81,-0.39,1.54,7.61,32627,"电力"],["600675","中华企业",2.14,0.47,-3.6,-8.94,4130,"房地产开发"],["600676","久事动娱",5.14,-0.19,-14.05,-23.05,4958,"体育Ⅱ"],["600679","上海凤凰",10.14,1.6,-8.73,-3.89,3089,"摩托车及其他"],["600681","百川能源",3.36,-0.3,-0.88,-0.88,2953,"燃气Ⅱ"],["600682","南京新百",5.2,-1.89,-5.11,-9.25,4760,"综合Ⅱ"],["600683","京投发展",7.06,1.88,-8.07,-20.85,7558,"房地产开发"],["600684","珠江股份",3.12,0.32,-6.02,-11.36,3641,"房地产服务"],["600685","中船防务",25.76,1.82,-5.57,-8.59,26835,"航海装备Ⅱ"],["600686","金龙汽车",8.43,-1.06,-11.84,-22.84,14198,"商用车"],["600688","上海石化",3.03,-0.66,6.71,11.03,41844,"炼化及贸易"],["600689","上海三毛",10.41,0.1,-10.48,-12.29,2868,"综合Ⅱ"],["600690","海尔智家",20.7,-0.19,5.83,2.68,78541,"白色家电"],["600691","潞化科技",2.23,-0.89,-7.08,-16.79,4580,"农化制品"],["600692","亚通股份",5.48,0.55,-9.12,-15.56,2922,""],["600693","东百集团",8.83,4.87,-2.11,-4.95,67660,""],["600694","大商股份",14.44,-4.94,-3.99,1.05,13593,"一般零售"],["600697","欧亚集团",10.41,1.36,-4.94,-7.8,5072,"一般零售"],["600698","湖南天雁",6.37,-1.55,-14.05,-8.88,14334,""],["600699","均胜电子",19.51,-0.1,-10.91,-18.78,73621,"汽车零部件"],["600702","舍得酒业",34.06,3.62,8.41,6.71,35487,"白酒Ⅱ"],["600703","三安光电",9.03,-0.33,-7.77,-22.17,40094,"光学光电子"],["600704","物产中大",5.04,0.8,2.65,6.33,17485,"物流"],["600706","曲江文旅",6.83,-0.29,-6.69,-15.26,3655,"旅游及景区"],["600707","彩虹股份",6.69,2.76,-7.22,-35.65,28522,"光学光电子"],["600708","光明地产",2.48,0,-8.15,-17.33,2382,""],["600710","苏美达",11.27,5.03,8.15,0.89,18073,"贸易Ⅱ"],["600711","盛屯矿业",7.91,-1.13,-9.07,-22.05,39389,"工业金属"],["600712","南宁百货",4.81,2.12,-6.78,-10.43,6696,"一般零售"],["600713","南京医药",5.23,2.55,3.56,6.09,6393,"医药商业"],["600714","金瑞矿业",13.53,0.15,-6.56,-23.9,8228,"化学原料"],["600715","文投控股",1.93,-5.39,13.53,19.14,54887,""],["600716","凤凰股份",3.2,1.91,-4.48,-13.98,3797,"房地产开发"],["600717","天津港",4.31,0.47,0.7,2.38,9069,"航运港口"],["600718","东软集团",8.2,2.12,-3.76,4.59,8834,"IT服务Ⅱ"],["600719","大连热电",6.19,2.15,-6.5,-21.05,4307,"电力"],["600720","中交设计",4.96,1.43,-2.17,-1.39,2566,"工程咨询服务Ⅱ"],["600721","百花医药",10,1.73,5.94,-17.98,80852,"医疗服务"],["600722","金牛化工",11.35,1.52,-9.35,-24.68,27421,"化学原料"],["600724","宁波富达",4.36,1.16,-5.63,-10.29,1972,"房地产服务"],["600725","云维股份",2.89,-0.34,-4.93,-11.62,1953,"贸易Ⅱ"],["600726","华电能源",4.14,-0.48,-9.01,-16.53,11147,"电力"],["600727","鲁北化工",6.81,1.04,0.29,-8.71,7701,"化学原料"],["600728","佳都科技",4.9,1.87,6.06,12.13,28296,"IT服务Ⅱ"],["600729","重百集团",18.72,1.63,1.96,2.69,6560,""],["600731","湖南海利",5.39,2.08,-5.77,-6.91,2082,""],["600732","爱旭股份",11.82,-0.08,-6.04,7.36,26435,"光伏设备"],["600733","北汽蓝谷",4.21,4.73,-1.64,-14.95,28371,"乘用车"],["600736","苏州高新",5.25,-0.57,-11.17,-17.45,6766,"房地产开发"],["600737","中粮糖业",11.76,-0.17,-7.55,-16,26823,"农产品加工"],["600738","丽尚国潮",3.79,-1.04,-6.88,-9.98,4884,"一般零售"],["600739","辽宁成大",9.93,2.58,-0.2,-1.39,14629,"生物制品"],["600740","山西焦化",3.49,-0.57,1.45,-6.43,8577,"焦炭Ⅱ"],["600741","华域汽车",16.24,1,5.6,8.34,19859,"汽车零部件"],["600742","富维股份",7.54,0.27,-0.92,-1.57,6166,"汽车零部件"],["600743","华远控股",1.96,-0.51,-5.77,-14.78,3440,""],["600744","华银电力",5.34,0.38,-6.32,-11.44,8425,"电力"],["600746","江苏索普",6.25,1.46,-3.26,-8.37,6437,"化学原料"],["600748","上实发展",3.4,-0.58,-8.36,-13.04,2413,"房地产开发"],["600749","西藏旅游",11.33,2.81,-2.66,-11.35,3941,"旅游及景区"],["600750","华润江中",22.76,1.2,5.56,1.56,9101,"中药Ⅱ"],["600751","海航科技",2.74,1.86,1.11,-2.84,7502,""],["600754","锦江酒店",20.57,10,12.34,14.98,59587,"酒店餐饮"],["600755","厦门国贸",5.53,2.41,0.55,-3.99,5545,"物流"],["600756","浪潮软件",12.57,3.54,-7.44,-7.37,7059,""],["600757","长江传媒",8.86,3.38,8.71,20.87,17333,"出版"],["600758","辽宁能源",3.01,-0.33,-6.52,-15.45,4941,"煤炭开采"],["600760","中航沈飞",47.95,0.63,-1.62,10.59,41182,"航空装备Ⅱ"],["600761","安徽合力",14.81,-0.07,-3.58,-0.07,10373,"工程机械"],["600763","通策医疗",36.54,2.67,5.58,9.74,47308,"医疗服务"],["600764","中国海防",16.4,-7.24,-14.78,-9.65,21286,"航海装备Ⅱ"],["600765","中航重机",11.76,0.77,-10.17,-10.1,12218,"航空装备Ⅱ"],["600768","富邦新材",11.31,-0.79,-8.65,-23.13,2705,"工业金属"],["600769","祥龙电业",11.43,0,-6.08,-21.23,5921,"环境治理"],["600770","综艺股份",4.68,2.18,-9.14,-20.85,5409,"综合Ⅱ"],["600771","广誉远",12.4,2.06,-11.68,-11.68,7816,"中药Ⅱ"],["600773","西藏城投",8.4,-1.29,-6.77,-9.58,8878,"房地产开发"],["600774","汉商集团",6.37,-1.39,-13.45,-18.02,3609,""],["600775","南京熊猫",8.88,0.45,-5.63,-4.21,9225,"通信设备"],["600776","东方通信",10.36,2.78,-10.61,-15.57,10688,"通信设备"],["600777","新潮能源",4.09,1.49,-5.1,2,5488,"油气开采Ⅱ"],["600778","友好集团",4.9,0.2,-9.28,-14.66,3950,"一般零售"],["600779","水井坊",28.12,10.02,10.36,8.24,20127,"白酒Ⅱ"],["600780","通宝能源",5.78,1.4,-2.86,-5.41,4824,"电力"],["600782","新钢股份",2.53,0.4,-4.55,-3.82,5718,"普钢"],["600783","鲁信创投",12.59,-0.47,-5.06,-14.71,13314,"通用设备"],["600784","鲁银投资",6.03,3.08,-7.94,-13.61,4408,"化学原料"],["600785","新华百货",11.48,1.32,-9.18,9.65,35750,"一般零售"],["600787","中储股份",4.59,1.77,-1.29,1.55,7032,"物流"],["600789","鲁抗医药",6.9,1.32,-6.62,-10.61,8237,""],["600790","轻纺城",3.25,2.2,-2.98,-11.89,2287,"一般零售"],["600791","京能置业",5.1,-0.2,-12.35,-24.63,6215,"房地产开发"],["600792","云煤能源",3.75,0.81,-5.78,-31.82,8350,"焦炭Ⅱ"],["600793","宜宾纸业",13.85,5.4,-3.89,-16.98,10250,"造纸"],["600794","保税科技",2.94,1.73,-6.07,-6.96,2342,"物流"],["600795","国电电力",5.32,-0.56,3.3,-1.48,39872,"电力"],["600796","钱江生化",4.61,0.66,-4.55,-9.43,1182,"环境治理"],["600797","浙大网新",6.14,3.72,-6.97,-4.36,9048,"IT服务Ⅱ"],["600798","宁波海运",3.19,0.95,-1.55,-6.47,2474,"航运港口"],["600800","渤海化学",2.88,4.35,-4.95,-8.86,6202,"炼化及贸易"],["600801","华新建材",23.54,10,5.7,-1.3,24275,"水泥"],["600802","福建水泥",6.77,-0.59,-0.44,-7.01,24141,"水泥"],["600803","新奥股份",20.35,-1.79,1.55,8.59,17887,"燃气Ⅱ"],["600805","悦达投资",4.21,0.72,-7.27,-7.47,2939,"综合Ⅱ"],["600807","济高发展",2.3,0.44,-6.88,-12.21,3064,"医疗器械"],["600808","马钢股份",2.24,1.82,-3.88,-6.69,9374,"普钢"],["600809","山西汾酒",131.15,3.86,14.05,18.93,194377,"白酒Ⅱ"],["600810","神马股份",5.02,-2.71,-15.49,-20.44,6159,"化学纤维"],["600812","华北制药",4.58,0.66,-4.38,-6.53,13128,""],["600814","杭州解百",7.11,3.8,0.85,4.56,11356,"一般零售"],["600815","厦工股份",2.76,1.1,-9.51,-34.13,9707,"工程机械"],["600816","建元信托",2.39,4.37,0.84,2.58,14765,"多元金融"],["600817","宇通重工",8.62,0,-0.35,-10.29,1658,"环保设备Ⅱ"],["600819","耀皮玻璃",4.97,-0.2,-5.69,-10.93,2003,"玻璃玻纤"],["600820","隧道股份",5.48,3.98,3.2,5.58,17914,"基础建设"],["600821","金开新能",5.11,1.39,-2.67,-10.66,11015,"电力"],["600822","上海物贸",8.49,0,-9.39,-6.6,5454,"汽车服务"],["600824","益民集团",3.62,1.4,-1.09,-0.55,4067,"一般零售"],["600825","新华传媒",13.1,-1.95,-15.47,104.21,155783,"出版"],["600826","兰生股份",8.42,3.69,2.43,5.38,15066,"专业服务"],["600827","百联股份",7.93,1.67,2.19,3.39,9545,"一般零售"],["600828","茂业商业",4.39,2.57,8.13,2.81,25144,""],["600829","人民同泰",8.54,1.43,-4.9,-9.15,4472,"医药商业"],["600830","香溢融通",7.7,4.05,-4.47,-7.56,5153,"多元金融"],["600831","广电网络",3.1,4.73,-9.91,-7.21,7553,"电视广播Ⅱ"],["600833","第一医药",9.26,-3.24,-8.88,-12.75,4188,"医药商业"],["600834","申通地铁",7.11,-0.28,-3.92,-6.45,1506,"铁路公路"],["600835","上海机电",17.46,1.04,-1.85,-4.69,11858,"专用设备"],["600838","上海九百",11.31,-7.82,-6.36,39.19,99755,"一般零售"],["600839","四川长虹",4.91,0.82,-20.29,-23.52,27822,"黑色家电"],["600841","动力新科",5.05,0,-4.17,-7.68,3260,"汽车零部件"],["600843","上工申贝",7.06,0.28,-9.37,-9.95,10868,"专用设备"],["600844","金煤科技",2.72,-1.45,-5.23,-15.79,5602,"化学原料"],["600845","宝信软件",16.81,5,-7.84,-6.66,24904,"IT服务Ⅱ"],["600846","同济科技",9.72,1.99,-8.3,-8.3,1975,"工程咨询服务Ⅱ"],["600847","万里股份",10.2,0.99,-6.85,-18.6,3298,"电池"],["600848","上海临港",7.91,0.64,-6.39,-6.72,5452,"房地产开发"],["600850","电科数字",12.97,4.77,-7.88,-3.93,12035,"IT服务Ⅱ"],["600851","海欣股份",8.68,4.45,-4.3,9.75,10492,"化学制药"],["600853","龙建股份",3.44,-1.99,-1.99,6.17,13180,"基础建设"],["600854","春兰股份",4.18,0,-6.9,-11.81,3282,"白色家电"],["600855","航天长峰",11.87,0.76,-3.89,-4.89,6767,""],["600857","宁波中百",13.64,2.17,-7.46,-26.82,4410,"一般零售"],["600858","银座股份",4.71,1.07,-1.67,-3.48,3993,"一般零售"],["600859","王府井",9.59,1.59,-0.52,0,12910,"一般零售"],["600860","京城股份",7.96,6.85,1.66,7.3,17263,"通用设备"],["600861","北京人力",12.94,2.54,1.49,3.11,3572,"专业服务"],["600862","中航高科",18.31,2.75,2.12,3.56,25775,"航空装备Ⅱ"],["600863","华能蒙电",5.32,-0.19,5.77,12.24,31395,"电力"],["600864","哈投股份",4.93,3.14,-4.27,-12.43,12212,"证券Ⅱ"],["600865","百大集团",11.78,9.99,2.7,11.24,43446,"一般零售"],["600866","星湖科技",4.07,0,-3.1,-0.49,5880,"化学制品"],["600867","通化东宝",7.88,-0.13,0.13,1.81,9743,"生物制品"],["600868","梅雁吉祥",2.61,1.95,-1.14,-4.4,8591,"电力"],["600869","远东股份",13.48,-0.66,-7.74,-25.54,82093,"电网设备"],["600871","石化油服",2.11,0.48,0.96,0.48,17076,"油服工程"],["600872","中炬高新",19.87,2.05,8.22,16.11,24149,"调味发酵品Ⅱ"],["600873","梅花生物",6.9,-5.87,-7.26,-5.35,25193,"化学制品"],["600874","创业环保",5.6,0.18,0.36,2.95,3621,"环境治理"],["600875","东方电气",21.99,1.99,0.14,-3.17,50070,"其他电源设备Ⅱ"],["600876","凯盛新能",6.61,1.38,-5.44,-11.04,2221,"玻璃玻纤"],["600877","电科芯片",10.22,1.59,-3.49,-10.59,8692,"半导体"],["600879","航天电子",12.69,0.4,-1.86,-8.38,88008,"航天装备Ⅱ"],["600880","博瑞传播",3.79,4.12,-4.29,-7.11,8936,"教育"],["600881","亚泰集团",1.56,0.65,-7.19,-16.67,4572,"综合Ⅱ"],["600882","妙可蓝多",19.27,4.84,-3.31,0.94,13240,"饮料乳品"],["600883","博闻科技",6.97,4.65,-2.52,-13.52,6681,"种植业"],["600884","杉杉股份",10.58,1.34,0.19,-5.54,23174,"电池"],["600885","宏发股份",31.68,1.57,6.38,-5.71,67448,"电网设备"],["600886","国投电力",15.97,-0.99,0.5,4.11,27503,"电力"],["600887","伊利股份",30.77,2.06,7.59,13.84,238957,"饮料乳品"],["600888","新疆众和",8.84,2.2,-2.1,-2.75,21634,"工业金属"],["600892","大晟文化",4.37,10.08,-2.46,8.17,24248,"游戏Ⅱ"],["600893","航发动力",37.1,0.13,-9.95,-4.08,52060,"航空装备Ⅱ"],["600894","广日股份",7.5,3.02,0.81,-1.45,3542,""],["600895","张江高科",23.72,1.19,-8.45,-13.05,16400,"房地产开发"],["600897","厦门空港",14.15,4.27,1.65,-7.64,4825,""],["600900","长江电力",29.61,-0.44,-0.84,3.71,266789,"电力"],["600901","江苏金租",7.46,-0.4,5.51,9.21,26133,"多元金融"],["600903","贵州燃气",5.65,-0.35,-7.84,-12.15,5748,"燃气Ⅱ"],["600905","三峡能源",3.41,1.79,0.88,-3.12,32987,"电力"],["600906","财达证券",5.71,4.58,-6.71,-7.92,27385,"证券Ⅱ"],["600908","无锡银行",5.89,-1.67,1.2,1.72,20377,"银行Ⅱ"],["600909","华安证券",7.22,4.94,4.64,-4.87,98937,"证券Ⅱ"],["600916","中国黄金",6.9,0.15,-3.09,-2.82,8161,"饰品"],["600917","重庆燃气",4.56,0.88,-3.18,-5,1461,""],["600918","中泰证券",5.28,2.33,-3.3,-1.31,20078,"证券Ⅱ"],["600919","江苏银行",12.8,-1.23,4.49,4.75,124481,"银行Ⅱ"],["600925","苏能股份",4.26,0.47,2.4,4.16,2333,"煤炭开采"],["600926","杭州银行",16.86,-1.58,0.6,0.24,62186,"银行Ⅱ"],["600927","永安期货",12.89,6,8.87,7.51,14565,"多元金融"],["600928","西安银行",3.84,-1.54,10.66,11.3,21400,"银行Ⅱ"],["600929","雪天盐业",4.65,1.75,-4.33,-21.89,5708,""],["600930","华电新能",3.9,1.56,-2.01,2.36,33686,"电力"],["600933","爱柯迪",13.39,-1.11,-3.39,-0.96,22835,"汽车零部件"],["600935","华塑股份",2.05,0.49,-5.09,-10.48,1114,""],["600936","北投科技",3.56,1.71,-8.95,-16.63,6419,"IT服务Ⅱ"],["600938","中国海油",35.48,-1.36,0.91,8.53,150650,"油气开采Ⅱ"],["600939","重庆建工",2.69,3.46,-0.74,4.26,2267,"房屋建设Ⅱ"],["600941","中国移动",103.4,1.24,2.05,8.59,99392,"通信服务"],["600955","维远股份",11.35,-0.09,-8.39,-7.2,1929,"化学原料"],["600956","新天绿能",6.53,-1.51,-4.11,-7.1,5036,"电力"],["600958","东方证券",8.29,2.47,-3.38,-3.61,39097,"证券Ⅱ"],["600959","江苏有线",3.07,2.33,-3.46,1.32,7972,"电视广播Ⅱ"],["600960","渤海汽车",4.1,9.92,5.4,5.67,7027,"汽车零部件"],["600961","株冶集团",16.6,-1.19,-11.32,-25.59,28295,"工业金属"],["600962","国投中鲁",21.69,-0.5,-3.98,-13.59,5200,""],["600963","岳阳林纸",3.95,4.77,8.22,19.7,19392,"造纸"],["600966","博汇纸业",4.19,1.21,-2.8,-12.03,1862,""],["600967","内蒙一机",12.07,-0.74,-9.12,-4.89,43118,"地面兵装Ⅱ"],["600968","海油发展",4.22,-1.86,3.43,9.33,18887,"油服工程"],["600969","郴电国际",7.84,0.64,-3.45,-18.76,2746,"电力"],["600970","中材国际",7.51,2.6,3.3,-1.96,11263,"专业工程"],["600971","恒源煤电",7.54,0.27,-1.18,-9.9,10913,"煤炭开采"],["600973","宝胜股份",5.21,2.76,-4.04,-8.42,6238,""],["600975","新五丰",4.58,-1.93,-6.73,-10.39,5099,"养殖业"],["600976","健民集团",27.38,2.59,2.43,1.56,4266,"中药Ⅱ"],["600977","中国电影",15.03,2.31,2.18,16.52,36982,"影视院线"],["600979","广安爱众",3.47,0.29,-3.07,-10.1,3179,"电力"],["600980","北矿科技",16.96,-1.62,-10.61,-8.97,5438,"专用设备"],["600981","苏豪汇鸿",2.25,1.35,-3.43,-5.46,2918,"贸易Ⅱ"],["600982","宁波能源",4.45,0.45,-3.05,-10.82,3162,"电力"],["600983","惠而浦",7.93,3.93,7.16,6.87,2615,"白色家电"],["600984","建设机械",3.17,0,-2.16,-8.12,4545,"工程机械"],["600985","淮北矿业",14.26,-4.68,0.42,-12.49,39301,"煤炭开采"],["600986","浙文互联",6.76,5.79,-2.87,0.75,31949,"广告营销"],["600987","航民股份",6.61,2.01,3.77,5.76,4207,"纺织制造"],["600988","赤峰黄金",30.92,-6.22,-15.31,-18.75,183855,"贵金属"],["600989","宝丰能源",22.41,0.45,2,-0.13,76609,"化学原料"],["600990","四创电子",15.86,1.02,-8.11,-9.11,3270,"军工电子Ⅱ"],["600992","贵绳股份",8.68,-1.81,-9.21,-14.99,4088,"通用设备"],["600993","马应龙",24.53,1.11,0.86,9.6,12869,"中药Ⅱ"],["600995","南网储能",11.12,1.55,-2.2,-4.79,8353,"电力"],["600996","贵广网络",5.98,2.22,-4.93,-11.01,11026,""],["600997","开滦股份",5.45,0.37,10.77,4.41,16269,""],["600998","九州通",5.31,1.72,3.7,7.91,24173,"医药商业"],["600999","招商证券",16.33,5.29,0.43,-3.49,117820,"证券Ⅱ"],["601000","唐山港",4.83,-2.42,-0.21,6.86,18350,"航运港口"],["601001","晋控煤业",16.11,-2.07,5.02,-9.03,22768,"煤炭开采"],["601002","晋亿实业",4.51,-1.31,-6.64,-12.45,6364,"通用设备"],["601003","柳钢股份",3.16,0.32,-5.39,-8.67,2038,"普钢"],["601005","重庆钢铁",1.15,0.88,-0.86,-3.36,4879,"普钢"],["601006","大秦铁路",4.84,-0.41,-1.43,5.69,41847,"铁路公路"],["601007","金陵饭店",6.47,0.94,-0.77,-4.58,3424,"酒店餐饮"],["601008","连云港",4.09,0.49,-2.39,-7.27,2063,"航运港口"],["601009","南京银行",12.34,-0.24,5.02,3.7,67272,"银行Ⅱ"],["601011","宝泰隆",2.49,-0.4,-4.6,-12.94,3417,"焦炭Ⅱ"],["601012","隆基绿能",11.44,4,-0.87,5.74,114335,"光伏设备"],["601015","陕西黑猫",3.09,0.32,-2.22,-12.25,5166,"焦炭Ⅱ"],["601016","节能风电",2.94,0.68,-3.3,-9.85,10576,"电力"],["601018","宁波港",3.55,0,0,3.5,13471,"航运港口"],["601019","山东出版",7.61,9.97,9.34,15.13,25128,"出版"],["601020","华钰矿业",13.29,-1.56,-14.03,-31.86,30077,"工业金属"],["601021","春秋航空",41.44,2.22,8.76,2.52,25120,"航空机场"],["601022","宁波远洋",8.39,1.33,4.61,0.84,14575,"航运港口"],["601026","道生天合",10.99,0.37,-5.26,-25.59,3450,""],["601033","永兴股份",15.19,0.86,5.42,7.51,6589,"环境治理"],["601038","一拖股份",13.45,1.59,7.43,-1.32,10510,"专用设备"],["601058","赛轮轮胎",11.44,-1.89,-2.39,-13.4,68559,"汽车零部件"],["601061","中信金属",9.27,0.22,-5.21,-11.04,6645,"贸易Ⅱ"],["601065","江盐集团",6.27,1.13,-3.83,-5.29,1328,"化学原料"],["601066","中信建投",22.29,3.34,-2.88,-3.21,34102,"证券Ⅱ"],["601068","中铝国际",4.04,2.54,-1.94,-3.81,3514,"专业工程"],["601069","西部黄金",20.77,-2.26,-9.95,-13,24181,"贵金属"],["601077","渝农商行",7.18,-1.24,-1.1,7.81,35856,"银行Ⅱ"],["601083","锦江航运",14.05,0.86,14.59,10.1,40203,"航运港口"],["601086","国芳集团",13.46,9.97,17.35,-15.08,120812,""],["601088","中国神华",51.15,-1.62,2.03,7.93,120912,"煤炭开采"],["601089","福元医药",15.26,0.26,-1.99,-5.16,2764,""],["601091","沈鼓集团",17.11,-0.98,-9.78,-38.11,43107,"专用设备"],["601096","宏盛华源",3.6,0.28,-9.07,-7.44,6313,"专业工程"],["601098","中南传媒",11.5,2.77,5.7,15.69,17896,"出版"],["601099","太平洋",3.54,9.94,5.67,3.21,116789,"证券Ⅱ"],["601100","恒立液压",85.46,2.98,-1.49,-4.89,53109,"工程机械"],["601101","昊华能源",11.45,-3.05,1.33,-10.33,16911,"煤炭开采"],["601106","中国一重",2.8,0.72,-3.77,-2.09,9104,"专用设备"],["601107","四川成渝",6.85,5.87,10.65,14.33,11385,"铁路公路"],["601108","财通证券",7.39,3.65,-4.28,-9.11,26219,"证券Ⅱ"],["601111","中国国航",5.9,2.25,3.87,2.43,27679,"航空机场"],["601112","振石股份",14.44,3.59,-1.3,-11.85,6430,"玻璃玻纤"],["601113","华鼎股份",3.21,-0.31,-4.75,-8.81,1964,"化学纤维"],["601116","三江购物",9.82,1.03,-4.29,-0.2,12881,""],["601117","中国化学",7.16,0.7,3.02,0.42,24842,"专业工程"],["601118","海南橡胶",5.14,1.18,-12.59,-14.19,25987,"种植业"],["601121","宝地矿业",5.82,1.04,-7.32,-15.04,6018,"冶钢原料"],["601123","马矿股份",13.61,0.67,-5.68,-22.76,5189,"冶钢原料"],["601126","四方股份",27.95,3.83,-5.57,-22.12,42659,"电网设备"],["601127","赛力斯",42.45,4.43,-0.4,-5.85,73936,"乘用车"],["601128","常熟银行",6.26,-0.48,1.46,1.79,50653,"银行Ⅱ"],["601133","柏诚股份",16.17,1.95,-8.33,-31.42,10428,"专业工程"],["601136","首创证券",12.97,3.76,-6.69,-6.35,12337,"证券Ⅱ"],["601137","博威合金",15.81,2,-7.54,-17.57,12293,"金属新材料"],["601138","工业富联",44.29,-1.58,-5.11,-24.75,362300,"消费电子"],["601139","深圳燃气",6.22,-0.96,-0.8,-0.32,10225,"燃气Ⅱ"],["601155","新城控股",12.24,0.41,-3.4,-3.48,13150,"房地产开发"],["601156","东航物流",18.08,-2.8,-2.11,-1.84,19362,"物流"],["601158","重庆水务",4.1,0.24,-0.97,3.27,2322,"环境治理"],["601162","天风证券",3.28,3.47,-3.24,-6.02,50168,"证券Ⅱ"],["601163","三角轮胎",11.46,0.79,-6.06,-5.67,2468,"汽车零部件"],["601166","兴业银行",19.63,-0.1,5.09,10.47,164033,"银行Ⅱ"],["601168","西部矿业",29.03,-1.53,-3.78,-14.04,93338,"工业金属"],["601169","北京银行",5.92,4.59,8.03,8.62,207940,"银行Ⅱ"],["601177","杭齿前进",12.75,-1.39,-9.79,-6.61,13015,"通用设备"],["601179","中国西电",10.59,2.52,-4.51,-7.84,52007,"电网设备"],["601186","中国铁建",5.87,-3.45,-3.93,-1.01,55113,"基础建设"],["601187","厦门银行",6.92,-1.56,2.67,1.32,11950,"银行Ⅱ"],["601188","龙江交通",3.29,0.92,9.3,15.85,30203,"铁路公路"],["601199","江南水务",5.56,0.18,-9.3,-15.76,5751,""],["601200","上海环境",6.77,1.04,0.3,1.04,3232,"环境治理"],["601208","东材科技",33.17,0.79,-7.89,-34.6,122726,"塑料"],["601211","国泰海通",16.23,2.33,-2.35,-1.76,143914,"证券Ⅱ"],["601212","白银有色",4.52,-0.88,-6.42,-17.67,30034,"工业金属"],["601216","君正集团",4.55,-1.94,-0.44,2.02,19906,"化学原料"],["601218","吉鑫科技",4.38,0.69,-4.59,-27.77,13447,"风电设备"],["601222","林洋能源",5.21,-0.76,-7.62,-9.39,15654,"电网设备"],["601225","陕西煤业",27.31,-2.74,2.9,5.93,71041,"煤炭开采"],["601226","华电科工",5.87,1.56,-3.62,-8.72,3588,"专业工程"],["601228","广州港",3.08,0,0,1.99,5520,"航运港口"],["601229","上海银行",8.59,-7.73,-7.24,-6.84,170717,"银行Ⅱ"],["601231","环旭电子",18.11,1.51,-16.39,-23.49,47725,"消费电子"],["601233","桐昆股份",21.26,3.15,3.71,-8.68,61865,"炼化及贸易"],["601236","红塔证券",6.57,2.34,-5.33,-4.23,9412,"证券Ⅱ"],["601238","广汽集团",4.78,2.14,-3.24,-6.09,9462,"乘用车"],["601279","英利汽车",3.14,1.95,-7.62,-11.27,3233,"汽车零部件"],["601288","农业银行",7.54,0.8,3,12.18,224519,"银行Ⅱ"],["601298","青岛港",9.97,-0.4,6.98,2.47,12333,"航运港口"],["601311","骆驼股份",7.18,1.41,0,-0.83,5645,"电池"],["601318","中国平安",53,0.38,0.7,1.13,297035,"保险Ⅱ"],["601319","中国人保",7.35,-0.94,0,-8.13,59477,"保险Ⅱ"],["601328","交通银行",8.62,-0.12,4.48,13.57,176249,"银行Ⅱ"],["601330","绿色动力",7.9,-0.13,1.15,-3.3,6840,"环境治理"],["601333","广深铁路",3.07,0.66,-2.85,0.33,18519,"铁路公路"],["601336","新华保险",50.94,1.37,-0.95,-8.86,62835,"保险Ⅱ"],["601339","百隆东方",7.57,10.03,8.14,3.98,10797,"纺织制造"],["601360","三六零",7.98,2.18,-8.17,-10.84,40987,"软件开发"],["601366","利群股份",3.57,1.71,0.28,-0.28,4868,"一般零售"],["601368","绿城水务",4.4,0.46,-1.12,-4.14,969,"环境治理"],["601369","陕鼓动力",8.01,2.17,0.38,-5.99,4991,"专用设备"],["601375","中原证券",3.77,3.29,-1.05,-3.09,11976,"证券Ⅱ"],["601377","兴业证券",5.47,2.82,-2.32,-3.87,31048,"证券Ⅱ"],["601388","怡球资源",2.93,0.34,-0.68,-5.47,5490,"工业金属"],["601390","中国中铁",4.25,-0.23,-0.93,2.16,29038,"基础建设"],["601398","工商银行",8.74,-0.11,1.86,9.25,273570,"银行Ⅱ"],["601399","国机重装",2.99,1.36,-2.92,-1.97,13371,"专用设备"],["601456","国联民生",8.21,4.06,-1.2,-4.2,18687,"证券Ⅱ"],["601500","通用股份",3.36,-0.3,-8.94,-11.81,4397,""],["601512","中新集团",7.95,3.38,2.71,-4.79,3811,"房地产开发"],["601515","衢州东峰",2.78,1.09,-4.79,-11.46,3079,"包装印刷"],["601518","吉林高速",2.88,1.05,1.41,5.11,3724,"铁路公路"],["601519","大智慧",8.48,6.67,-8.92,3.42,60071,"软件开发"],["601528","瑞丰银行",5.4,-0.74,5.88,8.22,10926,"银行Ⅱ"],["601555","东吴证券",7.67,0.13,-3.04,-5.2,42552,"证券Ⅱ"],["601566","九牧王",10.35,3.4,10.13,13.14,38417,""],["601567","三星电气",12.15,5.19,-2.25,-16.95,17747,"电网设备"],["601568","北元化工",3.44,1.78,-3.64,-2.27,4668,"化学原料"],["601577","长沙银行",9.92,-0.7,3.77,5.65,27797,"银行Ⅱ"],["601579","会稽山",22.22,1.74,-7.49,-46.85,54184,"非白酒"],["601588","北辰实业",1.58,0.64,-3.68,-10.29,3074,"房地产开发"],["601595","上海电影",30.25,10,2.86,33.03,38200,"影视院线"],["601598","中国外运",7.15,-0.14,5.14,10.84,16286,"物流"],["601599","浙文影业",3.47,10.16,7.1,8.1,13326,"纺织制造"],["601600","中国铝业",8.56,0.12,-0.7,1.9,90169,"工业金属"],["601601","中国太保",30.93,0.88,3.44,2.83,80466,"保险Ⅱ"],["601606","长城军工",28.03,-1.16,-7.4,-9.58,44889,"地面兵装Ⅱ"],["601607","上海医药",16.68,0.97,-0.71,4.97,22396,"医药商业"],["601608","中信重工",4.4,0.46,-5.39,-3.3,14345,"专用设备"],["601609","金田股份",8.87,-0.56,-9.39,-20.64,17616,"工业金属"],["601611","中国核建",8.99,-0.88,-6.55,-10.1,11488,"基础建设"],["601615","明阳智能",7.67,-5.89,-11.32,-19.24,52316,"风电设备"],["601616","广电电气",3.34,1.21,-5.65,-10.93,3260,"电网设备"],["601618","中国中冶",2.56,4.07,0.39,3.66,27986,"专业工程"],["601619","嘉泽新能",3.61,1.69,-2.7,-5.25,7113,"电力"],["601628","中国人寿",34.7,0.29,-1.11,-4.67,66995,"保险Ⅱ"],["601633","长城汽车",14.09,0.5,-0.63,2.18,16840,"乘用车"],["601636","旗滨集团",4.8,1.69,-6.63,-10.3,9859,"玻璃玻纤"],["601658","邮储银行",5.74,0.17,3.05,7.89,72532,"银行Ⅱ"],["601665","齐鲁银行",6.5,-2.99,-1.36,-6.47,64614,"银行Ⅱ"],["601666","平煤股份",8,-3.03,1.78,-8.99,25514,"煤炭开采"],["601668","中国建筑",4.63,-0.43,1.09,9.72,90814,"房屋建设Ⅱ"],["601669","中国电建",4.44,0.45,-1.55,-1.77,23574,"基础建设"],["601677","明泰铝业",14.62,0.97,3.69,-8.73,19120,"工业金属"],["601678","滨化股份",4.44,1.37,-11.95,-22.46,15035,"化学原料"],["601686","友发集团",4.66,1.3,-5.09,-5.48,2953,"普钢"],["601688","华泰证券",17.49,2.94,-1.08,-1.08,119683,"证券Ⅱ"],["601689","拓普集团",44.12,2.41,0.25,-5.14,102460,"汽车零部件"],["601696","中银证券",10.45,5.66,-3.69,-4.48,33863,"证券Ⅱ"],["601698","中国卫通",21.33,-2.87,-4.61,-7.38,72757,"航天装备Ⅱ"],["601699","潞安环能",14.36,-1.44,1.63,-5.33,25017,"煤炭开采"],["601700","风范股份",5.23,1.16,-7.58,-14.24,7476,"电网设备"],["601702","华峰铝业",12.87,2.14,-4.38,-13.04,5852,"工业金属"],["601717","中创智领",14.76,1.79,8.05,12.83,45807,"专用设备"],["601727","上海电气",6.07,2.02,-2.1,-5.75,22144,"其他电源设备Ⅱ"],["601728","中国电信",6.96,-0.71,0.43,11.52,52811,"通信服务"],["601766","中国中车",6.29,-3.97,-2.18,4.66,132372,"轨交设备Ⅱ"],["601777","千里科技",7.15,-3.25,-10.3,-15.3,17915,"摩托车及其他"],["601778","晶科科技",3.06,-3.16,-13.84,-8.68,28510,"电力"],["601788","光大证券",13.63,4.2,-0.44,0.37,31125,"证券Ⅱ"],["601789","宁波建工",3.82,1.33,-4.74,-7.51,4351,"房屋建设Ⅱ"],["601798","蓝科高新",6.73,1.51,-6.78,-10.37,2747,"专用设备"],["601799","星宇股份",68.53,3.83,0.18,-0.74,30271,"汽车零部件"],["601800","中国交建",6.12,-0.81,-0.65,6.42,18595,"基础建设"],["601801","皖新传媒",5.62,7.25,-1.06,7.47,10178,"出版"],["601808","中海油服",13.39,-1.69,-0.67,10.11,16625,"油服工程"],["601811","新华文轩",16.96,4.43,-10.07,-8.37,32157,"出版"],["601816","京沪高铁",5.2,0,-0.57,8.79,57194,"铁路公路"],["601818","光大银行",3.14,1.29,3.63,5.02,89895,"银行Ⅱ"],["601825","沪农商行",9.01,0.22,2.85,4.65,21426,"银行Ⅱ"],["601827","三峰环境",7.87,1.16,1.03,1.03,2421,"环境治理"],["601828","美凯龙",1.97,1.03,-3.43,-7.08,7147,"一般零售"],["601838","成都银行",19.99,0.25,7.14,4.83,50123,"银行Ⅱ"],["601857","中国石油",13.97,0.94,4.41,24.84,156865,"炼化及贸易"],["601858","中国科传",18.94,-5.91,-17.4,-12.29,47641,"出版"],["601860","紫金银行",2.56,-0.39,1.59,1.99,14253,"银行Ⅱ"],["601865","福莱特",8.64,-1.37,-7.49,-5.05,12591,"光伏设备"],["601866","中远海发",2.43,1.25,2.11,0.83,10075,"航运港口"],["601868","中国能建",2.28,0.88,-1.3,-3.39,40062,"基础建设"],["601869","长飞光纤",271,7.17,-9.07,-31.31,325239,"通信设备"],["601872","招商轮船",18.12,2.32,6.71,-11.65,136827,"航运港口"],["601877","正泰电器",22.9,-4.18,-7.73,-6.11,60748,"电网设备"],["601878","浙商证券",8.83,3.64,-1.23,0,21113,"证券Ⅱ"],["601880","辽港股份",1.48,1.37,1.37,2.78,11058,"航运港口"],["601881","中国银河",11.74,5.67,-0.59,1.38,48939,"证券Ⅱ"],["601882","海天精工",21.16,-1.17,-0.7,-7.28,13910,"通用设备"],["601886","江河集团",11.39,0.18,-2.56,-13.37,13038,"装修装饰Ⅱ"],["601888","中国中免",52.74,4.85,3.8,3.82,164515,"旅游零售Ⅱ"],["601890","亚星锚链",8.22,1.11,-6.48,-10.65,10049,"航海装备Ⅱ"],["601898","中煤能源",13.78,-1.15,-4.36,-1.36,30806,"煤炭开采"],["601899","紫金矿业",26.47,-4.09,-3.57,-9.96,561952,"工业金属"],["601900","南方传媒",15.33,4.36,7.28,25.27,30626,"出版"],["601901","方正证券",6.71,4.03,2.13,2.29,47717,"证券Ⅱ"],["601908","京运通",2.67,1.14,-3.96,-7.29,6047,"电力"],["601916","浙商银行",2.95,0,0.68,4.26,36970,"银行Ⅱ"],["601918","新集能源",9.35,-4.3,-1.27,-18.34,21486,"煤炭开采"],["601919","中远海控",18.15,1.74,10.94,13.23,174707,"航运港口"],["601921","浙版传媒",7.77,4.72,0.13,3.47,8780,"出版"],["601928","凤凰传媒",9.22,4.65,5.26,14.27,16740,"出版"],["601929","吉视传媒",2.18,3.81,-2.24,-3.96,24705,""],["601933","永辉超市",2.89,0,-1.7,-2.36,19547,"一般零售"],["601939","建设银行",12.08,0.83,4.13,9.91,119984,"银行Ⅱ"],["601949","中国出版",5.42,4.43,-3.57,-0.92,13414,"出版"],["601952","苏垦农发",7.97,0.76,-2.21,-9.02,7337,"种植业"],["601956","东贝集团",5.51,-8.62,9.13,8.27,21964,"家电零部件Ⅱ"],["601958","金钼股份",16.04,2.04,-6.41,-16.1,30221,"小金属"],["601963","重庆银行",11.25,-1.06,4.65,2.09,16300,"银行Ⅱ"],["601965","中国汽研",14.03,1.3,-0.92,8.01,8091,"专业服务"],["601966","玲珑轮胎",10.14,2.74,-0.78,-1.27,8248,"汽车零部件"],["601968","宝钢包装",4.03,0.5,-5.84,-10.24,2680,"包装印刷"],["601969","海南矿业",8.06,2.15,-2.42,-7.67,12124,"油气开采Ⅱ"],["601975","招商南油",3.79,2.16,-0.52,-15.93,37944,"航运港口"],["601985","中国核电",9.78,-0.2,3.27,8.91,70147,"电力"],["601988","中国银行",7.07,-0.28,1,6.64,177499,"银行Ⅱ"],["601990","南京证券",6.48,3.68,-0.31,0.62,12993,"证券Ⅱ"],["601991","大唐发电",4.57,-1.08,-7.29,-12.76,35060,"电力"],["601992","金隅集团",1.31,0.77,-2.96,-5.07,4211,"水泥"],["601995","中金公司",28.02,4.75,-11.08,-8.16,155396,"证券Ⅱ"],["601996","丰林集团",2.1,0,-11.02,-27.08,3912,"家居用品"],["601997","贵阳银行",5.79,-0.17,4.14,5.85,28771,"银行Ⅱ"],["601998","中信银行",9.39,-0.74,4.68,3.53,32529,"银行Ⅱ"],["601999","出版传媒",6.64,9.75,-9.45,2.32,23324,"出版"],["603000","人民网",15.87,5.38,-6.21,-2.82,28448,"数字媒体"],["603001","奥康国际",10.89,1.3,3.82,-3.89,5759,"服装家纺"],["603002","宏昌电子",13.43,-2.4,1.67,-23.62,113609,"电子化学品Ⅱ"],["603004","鼎龙科技",16.47,1.42,-6.8,-12.92,2039,"化学制品"],["603005","晶方科技",20.67,2.23,-7.55,-25.88,39405,"半导体"],["603006","联明股份",10.8,1.6,8.22,2.37,16060,"汽车零部件"],["603007","顺景科技",4.39,0.46,-4.36,-1.35,15495,"汽车零部件"],["603009","北特科技",48.64,0.27,-0.78,5.74,40339,"汽车零部件"],["603010","万盛股份",9.13,-1.83,-12.38,-24.55,3883,"化学制品"],["603011","合锻智能",17.43,1.93,-11.53,-27.23,33145,"专用设备"],["603012","创力集团",7.29,0.28,-6.31,-13.44,9305,"专用设备"],["603013","亚普股份",14.59,5.04,-6.24,4.44,8224,""],["603014","威高血净",31.83,7.46,5.42,2.67,13282,"医疗器械"],["603015","弘讯科技",10.06,1.41,-4.38,-2.24,8770,"自动化设备"],["603016","新宏泰",28.25,10.01,2.36,-12.78,8037,"电网设备"],["603017","中衡设计",8.14,0,-11.71,-15.91,3614,"工程咨询服务Ⅱ"],["603018","华设集团",4.91,0.61,-0.2,-4.84,3133,"工程咨询服务Ⅱ"],["603019","中科曙光",73.28,2.79,-5.91,-8.46,123775,"计算机设备"],["603020","爱普股份",10.01,-0.6,-1.57,-18.87,5924,"化学制品"],["603022","新通联",7.83,0.13,-5.99,-12.29,3460,"包装印刷"],["603023","威帝股份",3.26,-2.4,-12.37,-18.3,3038,""],["603025","大豪科技",12.16,-0.65,-11.5,-5.22,15087,"自动化设备"],["603026","石大胜华",44.93,1.19,-4.51,-18.81,15511,"电池"],["603027","千禾味业",6.98,-7.43,-5.8,-2.65,33476,"调味发酵品Ⅱ"],["603028","赛福天",7.63,-9.38,-18.74,6.27,23894,"通用设备"],["603029","天鹅股份",15.88,-1.06,3.47,-4.76,16160,"专用设备"],["603030","全筑股份",1.71,1.79,-7.53,-14.85,4285,"装修装饰Ⅱ"],["603031","安孚科技",25.02,3.95,-5.59,-31.98,20851,"电池"],["603032","德新科技",15.63,-0.76,-3.94,-10.34,8101,"电池"],["603033","三维股份",6.26,0,-9.8,-16.87,2188,"橡胶"],["603035","常熟汽饰",10.17,0.49,0.5,-3.06,2097,"汽车零部件"],["603036","如通股份",12.74,2.66,-0.31,-6.19,3719,"专用设备"],["603037","凯众股份",11.2,-2.52,3.89,11.88,19871,"汽车零部件"],["603038","华立股份",12.26,-2.08,-9.93,-21.17,5171,"装修建材"],["603039","泛微网络",34.53,5.76,-3.01,0.15,65829,"软件开发"],["603040","新坐标",35.19,-1.18,-12.37,-21.61,15036,""],["603041","美思德",9.39,-4.48,-10.89,-18.6,4464,"化学制品"],["603042","华脉科技",11.93,3.2,-8.72,-29.18,17154,"通信设备"],["603043","广州酒家",14.77,1.86,7.73,13.27,11136,""],["603045","福达合金",31.34,-0.41,-16.71,-31.41,27280,"金属新材料"],["603048","浙江黎明",20.52,0.64,-6,-17.09,4436,""],["603049","中策橡胶",37.17,-0.03,-1.88,-15.95,7941,"汽车零部件"],["603050","科林电气",12.97,-0.61,-10.01,-21.56,2997,""],["603051","鹿山新材",22.95,0.17,-3.04,-4.77,20266,"化学制品"],["603052","可川科技",35.4,0.06,-10.72,-32.71,9125,""],["603053","成都燃气",7.95,0.63,-7.13,-7.67,1932,""],["603055","台华新材",8.36,-10.01,-10.4,-8.53,13181,"纺织制造"],["603057","紫燕食品",17.32,0.35,0.99,0.76,5807,"休闲食品"],["603058","永吉股份",7.36,3.95,-8.44,-13.89,7619,"包装印刷"],["603059","倍加洁",21.67,-1.54,-6.38,-15.55,2252,"个护用品"],["603060","国检集团",4.78,0.42,-9.13,-15.55,1978,"专业服务"],["603061","金海通",224.24,-1.47,-8.16,-29.16,61484,"半导体"],["603062","麦加芯彩",33.66,-2.43,-7.45,-8.68,932,"化学制品"],["603063","禾望电气",20.21,3.75,-9.7,-25.62,26568,"风电设备"],["603065","宿迁联盛",12.22,0.83,-1.45,-19.18,6806,"化学制品"],["603066","音飞储存",8.86,-1.01,-5.14,-3.59,5927,"物流"],["603067","振华股份",24.12,-0.04,-16.31,-39.25,43002,"化学原料"],["603068","博通集成",32.5,-4.41,-23.33,-29.49,33744,"半导体"],["603069","海汽集团",11.3,0.98,-8.66,-12.34,2816,"铁路公路"],["603070","万控智造",10.19,-0.29,-6,-9.58,1675,"电网设备"],["603071","物产环能",11.96,0.5,0.25,-3.55,1822,"贸易Ⅱ"],["603072","天和磁材",27.85,0.04,-1.8,-6.42,4744,""],["603073","彩蝶实业",15.2,-1.62,-13.56,-22.77,2629,""],["603075","热威股份",16.89,0.36,-3.54,-15.68,1128,"家电零部件Ⅱ"],["603076","乐惠国际",18.35,3.5,-3.92,-8.83,3310,"专用设备"],["603077","和邦生物",2.02,1,-3.37,-6.94,11227,"农化制品"],["603078","江化微",21.79,2.16,-7.82,-27.64,16412,"电子化学品Ⅱ"],["603079","圣达生物",11.02,0.09,-9.38,-15.23,2487,"化学制品"],["603080","新疆火炬",17.48,-1.3,-3.59,-10.91,2390,"燃气Ⅱ"],["603081","大丰实业",10.75,0.94,-4.87,14.61,24046,"专用设备"],["603082","北自科技",37.38,-0.45,-4.62,-12.59,8152,"自动化设备"],["603083","剑桥科技",127.15,1.56,-12.8,-35.54,255408,"通信设备"],["603085","天成自控",8.33,-1.77,-11.56,-13.93,3952,"汽车零部件"],["603086","先达股份",4.79,-0.83,-9.47,-17.3,2372,"农化制品"],["603087","甘李药业",69.42,1.64,-3.61,-6.15,38029,"生物制品"],["603088","宁波精达",9.26,3.81,2.55,-4.93,11576,"通用设备"],["603089","正裕工业",9.06,-8.94,-30.89,-4.74,20002,""],["603090","宏盛股份",29.36,2.84,-6.43,-19.11,6626,"通用设备"],["603091","众鑫股份",46.16,8.36,6.48,2.3,4476,"包装印刷"],["603092","德力佳",37.03,1.54,-3.19,-23.4,2814,"风电设备"],["603093","南华期货",13.21,6.53,2.01,-1.49,20543,"多元金融"],["603095","越剑智能",11.87,0,-8.27,-16.82,2811,"专用设备"],["603096","新经典",15.95,7.99,0.82,-0.62,17259,"出版"],["603097","江苏华辰",17.17,-3.54,-4.81,-3.21,5743,"电网设备"],["603098","森特股份",9.48,-3.36,-7.51,-9.97,2817,"专业工程"],["603099","长白山",35.15,-2.03,-3.52,-13.55,21764,"旅游及景区"],["603100","川仪股份",18.53,3.12,0.05,0.33,7836,"通用设备"],["603101","汇嘉时代",6.94,0.87,-14.85,-4.93,9438,"一般零售"],["603102","百合股份",32.81,-0.49,-5.81,-11.32,3950,"食品加工"],["603103","横店影视",15.88,1.15,2.45,0.44,30151,"影视院线"],["603105","芯能科技",7.51,1.49,-2.09,-16,6599,"电力"],["603106","恒银科技",6.67,5.37,-7.62,-7.1,6410,"计算机设备"],["603107","上海汽配",11.67,1.39,-1.77,-5.2,1160,"汽车零部件"],["603108","润达医疗",9.77,6.66,-4.5,-0.31,25122,"医疗服务"],["603109","神驰机电",14.55,-2.94,-12.02,-16.27,6177,"通用设备"],["603110","东方材料",20.21,5.04,-10.22,-15.59,17486,"化学制品"],["603111","康尼机电",5.86,-0.68,-2.66,-4.09,5446,"轨交设备Ⅱ"],["603112","华翔股份",15.05,0.74,6.6,-9.57,13960,""],["603113","金能科技",4.18,-4.57,-10.09,-13.07,4140,"化学原料"],["603115","海星股份",43.28,-2.19,-11.48,-39.34,25021,"元件"],["603116","红蜻蜓",5.71,-0.7,-7,-20.69,2166,"服装家纺"],["603117","万林物流",3.43,-0.58,-9.5,-13.82,3079,"物流"],["603118","共进股份",11.7,0.78,-7.07,-29.05,29595,"通信设备"],["603119","浙江荣泰",57.72,-1.47,3.17,6.78,85921,"汽车零部件"],["603120","肯特催化",40.45,0.32,-11.39,-29.77,4923,"化学制品"],["603121","华培动力",11.15,1.46,-5.03,-11.67,12752,"汽车零部件"],["603122","合富中国",10.63,1.05,-5,-27.24,10353,"医疗服务"],["603123","翠微股份",8.76,1.39,-4.26,-4.89,10424,"多元金融"],["603124","江南新材",84.36,1.49,-4.33,-29,23828,"金属新材料"],["603125","常青科技",16.62,0.79,-9.53,-21.23,3631,""],["603126","中材节能",5.9,1.55,-7.54,-5.31,6142,"环保设备Ⅱ"],["603127","昭衍新药",43.91,-2.53,-4.26,-3.46,109889,"医疗服务"],["603128","华贸物流",5.25,2.54,0.38,-1.13,4478,"物流"],["603129","春风动力",293.09,3.06,-1.53,5.12,30621,"摩托车及其他"],["603130","云中马",38.81,2.19,-0.41,1.25,4098,"纺织制造"],["603131","上海沪工",18.3,4.27,35.92,33.14,145879,"通用设备"],["603132","金徽股份",16.17,1.38,0.12,-6.32,9740,"工业金属"],["603135","中重科技",8.1,-1.7,1,-4.7,13375,"专用设备"],["603136","天目湖",8.06,0.62,-3.7,-11.53,2662,"旅游及景区"],["603137","恒尚节能",15.27,0.93,-5.74,-17.02,7095,"装修装饰Ⅱ"],["603138","海量数据",14.86,6.6,-12.82,-3.77,35801,"IT服务Ⅱ"],["603139","康惠股份",28.33,-0.42,-14.1,-19.1,4364,"中药Ⅱ"],["603150","万朗磁塑",42.02,-1.71,-17.21,-35.63,7739,""],["603151","邦基科技",17.85,4.2,-3.25,-4.34,5134,"饲料"],["603153","上海建科",13.21,0.69,-5.24,-0.68,1504,"工程咨询服务Ⅱ"],["603155","新亚强",11.43,2.14,-7.75,-19.85,7742,"化学制品"],["603156","养元饮品",33.37,2.02,-4.41,-22.24,19696,"饮料乳品"],["603158","腾龙股份",9.19,-1.61,-6.61,-9.56,8458,"汽车零部件"],["603159","上海亚虹",19.4,-1.42,-11.21,-12.22,3960,"专用设备"],["603160","汇顶科技",58.67,3.42,-0.54,9.25,35895,"半导体"],["603161","科华控股",13.52,-2.59,-3.01,-8.28,1941,""],["603162","海通发展",10.75,-0.09,-0.65,-17.36,17197,"航运港口"],["603163","圣晖集成",64.89,3.44,-6.4,-14.19,10744,"专业工程"],["603165","荣晟环保",11.67,-4.27,-7.17,-12.53,7659,"造纸"],["603166","福达股份",10.13,-2.41,-4.25,-5.77,11413,"汽车零部件"],["603167","渤海轮渡",8.03,0,2.82,0.75,1898,"航运港口"],["603168","莎普爱思",5.01,-2.53,-12.57,-15.23,4861,"化学制药"],["603169","兰石重装",5.28,-1.68,-8.19,-9.91,4157,""],["603170","宝立食品",12.66,2.01,-0.55,-3.28,5836,"调味发酵品Ⅱ"],["603171","税友股份",45.95,10.01,-5.98,16.89,37313,"IT服务Ⅱ"],["603172","万丰股份",16.86,0.54,-6.19,-13.62,2205,"化学制品"],["603173","福斯达",33.28,0.36,0.91,15.96,3708,"专用设备"],["603175","超颖电子",88.36,3.71,-4.52,-15.57,13226,"元件"],["603176","汇通集团",4.66,0,-2.71,-9.86,3394,"基础建设"],["603177","德创环保",8.8,-1.79,-8.9,-19.71,1673,"环境治理"],["603178","圣龙股份",13.97,-0.14,-8.94,-14.04,5604,"汽车零部件"],["603179","新泉股份",44.22,7.3,12.32,8.62,149419,"汽车零部件"],["603180","金牌家居",14.11,-0.42,-8.44,-9.44,1899,"家居用品"],["603181","皇马科技",10.22,1.19,-2.85,-15.76,1965,"化学制品"],["603182","嘉华股份",11.42,0,-7.9,-15.77,2271,""],["603183","建研院",4.45,-0.89,-6.5,-10.62,9194,""],["603185","弘元绿能",13.01,1.09,-6.94,-4.76,13809,"光伏设备"],["603186","华正新材",147.3,0.01,-19,-28.15,187521,"元件"],["603187","海容冷链",9.84,0.82,-1.4,-6.55,3540,"通用设备"],["603188","亚邦股份",4.06,1,-4.69,-8.97,6924,"化学制品"],["603190","亚通精工",13.9,-2.46,-9.92,-14.21,3620,"汽车零部件"],["603191","望变电气",11.03,1.01,-9.74,-15.09,3705,"电网设备"],["603192","汇得科技",17.79,-8.11,-5.32,-11.89,6628,"化学制品"],["603193","润本股份",17.06,1.25,-3.99,-15.5,3416,"个护用品"],["603194","中力股份",32.72,1.61,-3.62,-0.7,2382,"工程机械"],["603195","公牛集团",37.84,1.75,0.34,0.85,13893,"家居用品"],["603196","璞源材料",15.05,1.96,-4.63,-15.71,2814,"电池"],["603197","保隆科技",25.96,-0.27,-8.41,-10.84,11197,"汽车零部件"],["603198","迎驾贡酒",46.92,5.51,10.01,26.47,93148,"白酒Ⅱ"],["603199","九华旅游",34.06,2.75,7.96,6.97,12311,"旅游及景区"],["603200","上海洗霸",52.5,1.51,3.73,41.44,95486,"环境治理"],["603201","常润股份",13.78,-0.22,-5.03,-9.53,2328,"汽车零部件"],["603202","天有为",49.28,1.44,-0.18,-1.44,3167,""],["603203","快克智能",30.23,0.73,-8.51,-29.79,12294,"自动化设备"],["603205","健尔康",20.56,0.44,-3.02,-3.25,1421,"医疗器械"],["603206","嘉环科技",12.76,4.85,-5.22,-5.57,4139,"通信服务"],["603207","小方制药",22.32,1.73,-1.28,-6.93,1733,"化学制药"],["603208","江山欧派",9.56,-2.45,-6.91,-15.02,2518,"家居用品"],["603209","兴通股份",14.65,1.1,3.17,-1.01,5125,"航运港口"],["603210","泰鸿万立",12.24,1.16,-3.24,-8.38,1156,"汽车零部件"],["603211","晋拓股份",17.97,-0.99,-7.69,-5.06,15575,"汽车零部件"],["603212","赛伍技术",9.51,0.42,-7.85,-18.44,6272,"光伏设备"],["603213","镇洋发展",13.56,-0.51,-0.88,-0.15,2391,"化学原料"],["603214","爱婴室",12.8,0,-3.76,-5.11,3968,"专业连锁Ⅱ"],["603215","比依股份",15.05,4.81,0.67,-3.77,4866,""],["603216","梦天家居",17.95,1.87,-13.25,-18.01,4188,"家居用品"],["603217","元利科技",21.08,3.94,-8.59,-21.72,5942,"化学制品"],["603218","日月股份",8.7,0.12,-1.36,-7.25,4574,"风电设备"],["603219","富佳股份",12.04,0.75,-9.68,-6.74,4984,"小家电"],["603220","中贝通信",13.64,2.56,-11.66,-19.72,15455,"通信服务"],["603221","爱丽家居",17.23,2.13,-12.31,-37.81,9909,"家居用品"],["603222","济民健康",6.79,0.15,-9.47,-15.23,4008,"医疗器械"],["603223","恒通股份",8.14,-0.12,-1.57,-13.22,2796,""],["603225","新凤鸣",16.85,3.88,7.73,-1.46,27352,"化学纤维"],["603226","菲林格尔",21.9,-0.32,-8.22,-23.86,9019,"家居用品"],["603227","雪峰科技",6.91,2.52,1.32,-6.11,5014,"化学制品"],["603228","景旺电子",63.49,-2.97,-15.09,-33.17,130536,"元件"],["603229","奥翔药业",6.99,-3.85,-6.42,-14.32,4845,"化学制药"],["603230","内蒙新华",10.15,5.73,-5.67,-38.99,12829,"出版"],["603231","索宝蛋白",16.73,0.18,-2.56,-2.28,1664,""],["603232","格尔软件",13.45,2.83,-21.08,-15.79,14210,"软件开发"],["603233","大参林",20.56,1.48,8.16,18.38,53156,"医药商业"],["603235","天新药业",24.51,-0.73,-5.26,-2.82,1313,"化学制品"],["603236","移远通信",64.44,6.87,-15.3,-9.8,131469,"通信设备"],["603237","五芳斋",14.04,1.45,-4.94,-8.06,2462,"食品加工"],["603238","诺邦股份",10.69,-1.2,-7.29,-15.69,2339,""],["603239","浙江仙通",13,-1.81,-16.95,-5.6,8640,"汽车零部件"],["603248","锡华科技",16.42,1.48,-6.06,-29.22,4510,""],["603255","鼎际得",26,3.26,-13.62,-16.77,2520,"化学制品"],["603256","宏和科技",76.4,0.53,-12.88,-45.64,86183,"玻璃玻纤"],["603257","中国瑞林",46.41,-0.49,-10.79,-29.7,3972,"工程咨询服务Ⅱ"],["603258","电魂网络",15.17,10.01,-0.85,10.57,22588,"游戏Ⅱ"],["603259","药明康德",138.37,-2.56,-5.24,-14.49,417341,"医疗服务"],["603260","合盛硅业",28.74,0.67,-6.69,-6.99,14208,"化学制品"],["603261","立航科技",42.15,-0.99,-7.03,-14.57,3783,"航空装备Ⅱ"],["603262","技源集团",15.04,0.4,-5.41,-13.36,2121,"食品加工"],["603266","天龙股份",14.58,-2.8,-11.64,-20.73,6174,""],["603267","鸿远电子",35.48,-0.62,-13.59,-24.49,17139,"军工电子Ⅱ"],["603268","松发股份",155.57,1.32,-9.95,-26.48,78497,"航海装备Ⅱ"],["603269","海鸥股份",15.03,5.18,-15.23,-36.61,37898,""],["603270","金帝股份",25.44,-0.97,-5.74,-22.56,12194,""],["603271","永杰新材",33.79,-1,-4.01,-10.41,3569,"工业金属"],["603273","天元智能",15.04,-3.59,-2.02,3.09,16705,"工程机械"],["603275","众辰科技",33.64,-0.88,-7.51,-8.77,5224,"自动化设备"],["603276","恒兴新材",18.58,6.66,-1.85,6.62,12286,"化学制品"],["603277","银都股份",10.77,1.51,-2.37,-2.9,1442,"通用设备"],["603278","大业股份",17.65,-9.58,2.38,63.82,87805,""],["603279","景津装备",12.74,1.03,10.76,18.26,16945,"通用设备"],["603280","南方路机",23.89,3.24,-27.72,-12.88,9710,""],["603281","江瀚新材",16.38,-0.3,-8.13,-9.45,2892,"化学制品"],["603282","亚光股份",12.98,-5.12,-15.17,-24.28,5947,""],["603283","赛腾股份",34.07,3.65,-1.02,-20.58,39842,"自动化设备"],["603284","林平发展",33.83,-0.38,-9.91,-16.94,3376,"造纸"],["603285","键邦股份",25.9,1.93,-6.8,-27.54,6079,"化学制品"],["603286","日盈电子",52.8,-2.2,-1.14,20.36,30545,"汽车零部件"],["603288","海天味业",35.25,1.12,1.09,7.05,47207,"调味发酵品Ⅱ"],["603289","泰瑞机器",9.05,1.69,-6.33,-19.16,3052,"专用设备"],["603290","斯达半导",66.59,2.37,-6.78,-19.61,15519,"半导体"],["603291","联合水务",7.28,-0.68,-7.84,-14.54,1814,"环境治理"],["603293","埃泰克",29.7,1.85,-6.52,-16.39,2015,""],["603296","华勤技术",62.55,-0.71,-11.18,-16.48,44922,"消费电子"],["603297","永新光学",92.32,3.52,-3.89,-14.56,8594,"光学光电子"],["603298","杭叉集团",23.13,-2.61,-4.38,6.25,19337,"工程机械"],["603299","苏盐井神",8.52,0.83,-1.05,-0.93,2358,""],["603300","海南华铁",4.44,3.02,-2.84,-1.11,10628,"多元金融"],["603301","振德医疗",81.12,1.95,-0.11,8.29,5265,"医疗器械"],["603303","得邦照明",26.65,-0.93,-1.99,-4.55,5565,"照明设备Ⅱ"],["603305","旭升集团",10.72,2.78,-2.9,-3.51,25339,"汽车零部件"],["603306","华懋科技",46.04,0.74,-16.6,-37.76,37857,"汽车零部件"],["603307","扬州金泉",23.41,0.52,-1.47,-9.09,2611,"服装家纺"],["603308","应流股份",31.45,-1.56,-1.44,-13.98,46403,"通用设备"],["603309","维力医疗",10.66,-0.28,-2.83,-4.23,1709,"医疗器械"],["603310","巍华新材",13.44,2.75,-5.22,-6.73,1624,""],["603311","金海高科",23.02,3.41,0.17,-10.54,5432,"家电零部件Ⅱ"],["603312","西典新能",30.4,1.13,-8.16,-7.03,2482,"电网设备"],["603313","梦百合",5.59,3.14,-5.56,-10.4,5602,"家居用品"],["603315","福鞍股份",8.78,1.27,-7.38,-17.64,5759,"环境治理"],["603316","诚邦股份",10.93,-0.46,-10.78,-31.26,9247,"半导体"],["603317","天味食品",13.52,2.5,8.94,7.39,20124,"调味发酵品Ⅱ"],["603318","水发燃气",7.75,-0.51,-3.73,-10.09,8672,"燃气Ⅱ"],["603319","美湖股份",22.4,2.66,-6.97,-22.06,21399,"汽车零部件"],["603320","迪贝电气",15.34,-0.71,-7.71,-13.93,1617,"电机Ⅱ"],["603321","梅轮电梯",5.91,-0.17,-9.08,-18.71,2100,"专用设备"],["603322","超讯科技",22.28,6.1,-8.81,-15.88,9253,"通信服务"],["603323","苏农银行",4.42,-0.23,1.61,2.08,19562,"银行Ⅱ"],["603324","盛剑科技",19.19,1.97,-5.98,-24,3059,"环保设备Ⅱ"],["603325","博隆技术",55.02,0.71,3.48,5.47,2351,"专用设备"],["603326","我乐家居",6.27,-0.79,-11.46,-17.52,2348,"家居用品"],["603327","福蓉科技",7.75,2.24,-3.13,-3.61,6078,"消费电子"],["603328","依顿电子",9.99,3.2,-2.73,-23.99,30408,"元件"],["603329","上海雅仕",8.96,-0.22,-8.38,-12.5,3768,"物流"],["603330","天洋新材",10.32,0.68,7.4,9.56,85369,"塑料"],["603331","百达精工",9.49,-2.87,-26.41,-22.76,10507,"通用设备"],["603332","苏州龙杰",12.41,0.81,-0.16,3.85,7840,"化学纤维"],["603333","福华尚纬",8.14,1.75,-5.02,-8.33,4476,"电网设备"],["603334","丰倍生物",25.39,-0.47,-10.29,-20.45,1838,"化学制品"],["603335","迪生力",4.81,-2.83,-11.76,-20.53,4044,"汽车零部件"],["603336","宏辉果蔬",7.47,1.22,-11.28,-25.15,7636,"种植业"],["603337","杰克科技",44.05,-6.48,1.9,23.94,104331,"专用设备"],["603338","浙江鼎力",56.99,4.38,10.06,9.3,28845,"工程机械"],["603339","四方科技",10.46,1.26,-7.6,-14.05,3322,"通用设备"],["603341","龙旗科技",37,3.06,-12.96,3.56,32145,"消费电子"],["603344","星德胜",19.34,0.57,-4.92,-12.82,3548,"电机Ⅱ"],["603345","安井食品",86.01,5.38,4.53,11.38,70708,"食品加工"],["603348","文灿股份",14.42,1.48,-3.87,-0.89,6184,""],["603350","安乃达",27.2,-6.43,-4.43,-4.36,7159,"电机Ⅱ"],["603351","威尔药业",27.48,3.15,2.38,1.78,3767,"化学制药"],["603352","至信股份",22.34,0.4,-5.18,-11.12,1143,"汽车零部件"],["603353","和顺石油",26.46,-2.93,-12.88,-36.46,10507,"炼化及贸易"],["603355","莱克电气",32.48,-0.98,-4.39,7.23,7190,"小家电"],["603356","华菱精工",13.3,0.61,-8.21,-19.69,3179,"专用设备"],["603357","设计总院",5.23,0.58,-10.46,-11.82,2026,""],["603358","华达科技",33.63,0,-10.57,-21.93,16829,"汽车零部件"],["603360","百傲化学",10.08,-0.1,-1.56,-16.21,6760,"农化制品"],["603363","傲农生物",2.59,1.17,-4.78,-7.17,3687,""],["603365","水星家纺",15.71,1.95,1.42,-0.51,3160,"服装家纺"],["603366","日出东方",7.93,0.76,12.64,8.78,31423,""],["603367","辰欣药业",12.89,-0.08,-5.99,-9.55,5106,"化学制药"],["603368","柳药集团",17.57,5.34,2.63,16.14,31613,"医药商业"],["603369","今世缘",34.72,3.33,10.61,30.33,92987,"白酒Ⅱ"],["603370","华新精科",25.38,-8.61,-9.43,-7.24,13258,""],["603373","安邦护卫",36.95,2.41,-9.08,-29.75,4659,"专业服务"],["603375","盛景微",38.81,2.89,-5.13,-20.11,9310,"半导体"],["603376","大明电子",23.41,-0.43,-2.17,-11.54,2348,"汽车零部件"],["603379","三美股份",45.94,-0.02,4.34,-7.61,18741,"化学制品"],["603380","易德龙",24.32,-2.41,-13.74,-24.65,6579,"消费电子"],["603381","永臻股份",14.05,1.08,-1.88,-3.83,5152,"光伏设备"],["603382","海阳科技",19.45,-4.8,11.37,1.84,17072,""],["603383","顶点软件",27.39,10,-3.56,2.93,15912,""],["603385","惠达卫浴",4.72,0.21,-9.75,-16.16,1825,""],["603386","骏亚科技",14.36,-0.83,-15.68,-17.38,22391,"元件"],["603387","基蛋生物",8.4,-0.59,-8,-15.34,6259,"医疗器械"],["603389","亚振家居",44.09,-0.63,4.65,3.42,5727,"家居用品"],["603390","通达电气",9.41,-0.21,-6.65,-12.22,4819,"汽车零部件"],["603391","力聚热能",70.17,-0.31,-0.74,1.73,7794,"专用设备"],["603392","万泰生物",24.12,4.64,-6.48,-9.63,13205,"医疗器械"],["603393","新天然气",24.37,-0.53,1.25,-2.09,13614,"燃气Ⅱ"],["603395","红四方",20.48,4.49,-6.86,-18.37,7797,"农化制品"],["603396","金辰股份",24.43,1.88,-4.57,-37.68,8233,"光伏设备"],["603399","永杉锂业",10.05,-1.47,-8.73,-20.82,21346,"能源金属"],["603400","华之杰",33.84,-0.97,-13.42,-31.99,4587,"通用设备"],["603402","陕西旅游",50.81,1.86,-2.12,-14.61,2847,"旅游及景区"],["603406","天富龙",24.77,0.94,-3.39,-10.51,1051,"化学纤维"],["603407","长裕集团",41.56,0.43,-12.71,-30.57,7783,"化学原料"],["603408","建霖家居",11.62,2.11,7.39,0.17,6052,""],["603409","汇通控股",15.31,0.46,-4.84,-12.81,2240,"汽车零部件"],["603416","信捷电气",41.51,-2.51,-12.44,-8.75,13469,""],["603418","友升股份",40.08,-0.12,-6.49,-17.83,6236,""],["603421","鼎信通讯",5.22,2.15,-7.1,-15.37,4585,"通信设备"],["603435","嘉德利",34.57,1.74,-8.18,-22.22,3577,"电子化学品Ⅱ"],["603439","三力制药",10.9,2.73,-3.11,-18.9,8109,"中药Ⅱ"],["603444","吉比特",344.16,3.04,3.65,2.37,49341,"游戏Ⅱ"],["603448","天博智能",50.1,0.85,-8.81,-19.43,7342,"汽车零部件"],["603456","九洲药业",15.27,-1.29,-5.04,-7.13,21020,"医疗服务"],["603458","勘设股份",9.57,0.74,-0.73,-9.22,5587,"工程咨询服务Ⅱ"],["603459","红板科技",60.27,0.02,-4,-28.29,22316,"元件"],["603466","风语筑",12.97,7.9,-11.95,12.59,108978,"数字媒体"],["603468","津富士达",18.52,0.93,-6.51,-16.39,1591,""],["603477","巨星农牧",13.62,1.57,-2.01,-2.3,11270,"养殖业"],["603486","科沃斯",43.91,-2.42,-7.25,-12.9,29477,"小家电"],["603488","展鹏科技",6.3,1.45,-10.38,-17.97,3791,""],["603489","八方股份",25.27,-1.52,-7.68,-13.94,7278,"电机Ⅱ"],["603496","恒为科技",18.19,0.83,-19.02,-17.29,9616,"计算机设备"],["603499","翔港科技",10.8,-2.53,-5.09,-15.41,3742,"包装印刷"],["603500","祥和实业",9.02,-7.01,-11.03,-9.61,11220,"轨交设备Ⅱ"],["603501","豪威集团",82.79,0.41,-2.19,2.54,61264,"半导体"],["603505","金石资源",11.76,2.08,-4.62,-18.04,7250,"化学制品"],["603506","南都物业",10.17,-0.49,-5.84,-16.79,4652,""],["603507","振江股份",20.19,1.97,-7.72,-25.55,12313,"风电设备"],["603508","思维列控",20.52,-1.11,-1.11,0.2,6458,""],["603511","爱慕股份",10.95,4.58,-10.16,-14.58,3096,"服装家纺"],["603515","欧普照明",15.13,3.56,-0.53,5.44,1686,"照明设备Ⅱ"],["603516","淳中科技",54.71,0.46,-14.24,-30.43,28066,"计算机设备"],["603517","绝味食品",10.76,0.09,5.49,-3.76,9250,"休闲食品"],["603518","锦泓集团",6.81,-0.15,-5.8,-13.12,3641,"服装家纺"],["603519","立霸股份",13.98,0.07,-8.33,-17.28,3766,"家电零部件Ⅱ"],["603520","司太立",7.96,0.25,-1.36,-5.46,3292,"化学制药"],["603527","众源新材",7.93,0.89,-10.51,-16.19,3234,"工业金属"],["603528","多伦科技",6.72,-6.41,-25.03,4.35,40543,"软件开发"],["603529","爱玛科技",20.09,2.6,1.98,-4.73,9587,"摩托车及其他"],["603530","神马电力",31.54,0.77,-3.04,-25.96,8745,"电网设备"],["603533","掌阅科技",26.72,10,2.18,24.28,131116,"数字媒体"],["603535","嘉诚国际",5.41,-2.7,-8.45,-11.29,3363,"物流"],["603536","惠发食品",9.38,-0.85,-2.4,-7.04,23384,"食品加工"],["603538","美诺华",20.3,-2.87,-3.93,-22.31,37589,"化学制药"],["603551","奥普科技",8.55,-2.84,-5.42,-5,2316,"厨卫电器"],["603556","海兴电力",20.2,2.38,-4.76,-10.03,14605,"电网设备"],["603558","健盛集团",11.4,-2.65,-8.43,-12.24,3923,"纺织制造"],["603559","中通国脉",7.27,2.68,-13.52,-18.58,3567,"通信服务"],["603565","中谷物流",12.92,2.95,12.94,12.54,36737,"航运港口"],["603566","普莱柯",9.25,0.98,-9.93,-8.78,2511,"动物保健Ⅱ"],["603567","珍宝岛",4.57,-0.22,-6.35,-11.43,4943,"中药Ⅱ"],["603568","伟明环保",12.7,-0.08,-0.31,-4.87,5286,"环境治理"],["603569","长久物流",5.42,-1.09,-5.24,-5.73,2240,"物流"],["603577","汇金通",8.17,-2.39,-8,-15.77,2983,"电网设备"],["603578","三星新材",13.1,-3.46,-4.45,-5.07,2418,""],["603579","荣泰健康",14.11,-4.34,-16.32,-21.67,6577,"其他家电Ⅱ"],["603580","艾艾精工",56.82,-2.02,-13.07,-28.33,11720,"塑料"],["603583","捷昌驱动",26.78,2.21,-3.73,-4.49,14803,"自动化设备"],["603585","苏利股份",9.03,-1.2,-11.31,-13.02,2187,"农化制品"],["603586","金麒麟",13.12,1.23,-5.56,-6.16,2198,"汽车零部件"],["603587","地素时尚",14.19,10,15.55,14.9,24012,""],["603588","高能时代",10.39,-1.8,-12.54,-36.92,32170,"环境治理"],["603589","口子窖",18.68,3.09,3.77,7.35,24825,"白酒Ⅱ"],["603590","康辰药业",24.46,-1.41,-11.74,-16.19,4615,"生物制品"],["603596","伯特利",25.61,1.99,-3.54,-8.57,26004,"汽车零部件"],["603598","引力传媒",16.96,7.89,-5.68,-2.65,32172,"广告营销"],["603599","广信股份",10.35,4.02,5.4,1.77,11560,"农化制品"],["603600","永艺股份",11.19,0.9,0,9.17,6071,"家居用品"],["603601","再升科技",7.78,0,2.24,-23.52,43182,"专业工程"],["603602","纵横通信",10.77,3.76,-14.95,-6.93,4426,"广告营销"],["603605","珀莱雅",48.53,-1.58,-15.55,-9.29,25598,"化妆品"],["603606","东方电缆",37.86,2.49,5.08,6.92,49387,"电网设备"],["603607","京华激光",17.98,-0.22,-9.42,-21.38,2388,"包装印刷"],["603608","天创股份",16.04,2.82,-13.34,-16.71,17224,""],["603609","禾丰股份",6.1,-1.29,-2.56,-1.93,2278,"饲料"],["603610","麒盛科技",10.02,-0.79,-12.17,-23.32,4494,"家居用品"],["603611","诺力股份",14.84,-1.72,-6.08,-3.7,3531,"工程机械"],["603612","索通发展",16.44,1.61,12.19,5.51,21915,"非金属材料Ⅱ"],["603613","国联股份",18.48,2.27,-0.27,-3.5,15951,"互联网电商"],["603615","茶花股份",14.13,0,-10.4,-23.5,2312,"家居用品"],["603616","韩建河山",4.43,-2.42,-10.51,-20.47,4336,"水泥"],["603617","君禾股份",5.84,1.04,-9.18,-13.74,9306,"通用设备"],["603618","杭电股份",22.59,1.57,-15.02,-32.2,74405,"电网设备"],["603619","中曼石油",20.47,-1.49,-2.15,-2.98,21773,"油服工程"],["603626","科森科技",26.64,3.1,3.16,18.84,103398,"消费电子"],["603628","清源股份",9.9,10,2.06,-5.35,8591,"光伏设备"],["603629","利通电子",63.45,-1.7,-18.17,-35.6,114848,"消费电子"],["603630","拉芳家化",13.58,-0.07,-5.83,-3.55,5469,""],["603633","徕木股份",5.89,10.09,-0.84,-4.38,12875,"消费电子"],["603636","南威软件",8.01,5.67,-10.01,11.89,31693,"IT服务Ⅱ"],["603637","镇海股份",9.78,0.41,-12.06,-27.84,4357,"专业工程"],["603638","艾迪精密",17.39,-0.23,-3.76,-9.32,10077,"工程机械"],["603639","海利尔",8.96,0.9,-13.16,-14.16,1396,"农化制品"],["603648","畅联股份",8.58,1.06,-5.09,-10.73,1661,"物流"],["603650","彤程新材",43.24,1.96,-9.22,-33.98,30729,"橡胶"],["603655","朗博科技",24.64,0.16,-7.65,-22.3,2681,"汽车零部件"],["603656","泰禾智能",18.99,0,-1.25,9.45,5675,"专用设备"],["603657","春光科技",27.01,-1.06,-20.28,-25.43,11260,"家电零部件Ⅱ"],["603658","安图生物",38.95,2.02,7.69,14.06,24392,"医疗器械"],["603659","璞泰来",20.14,0.45,-0.4,-3.22,31970,"电池"],["603660","苏州科达",8.3,3.23,-9.68,-10.46,13655,"计算机设备"],["603661","恒林股份",25.6,0.51,-8.57,-23.28,3035,"家居用品"],["603662","柯力传感",50.33,1.82,-0.42,4.38,44320,"通用设备"],["603663","三祥新材",28.6,-0.24,-12.73,-34.09,25793,"化学原料"],["603665","康隆达",20.16,3.17,-5.89,-11.78,3313,"服装家纺"],["603666","亿嘉和",25.66,5.64,0.47,-2.13,20978,"自动化设备"],["603667","五洲新春",50.02,1.42,7.8,0.97,130816,"通用设备"],["603668","天马科技",6.34,-3.5,-8.79,-47.34,9896,"饲料"],["603669","灵康药业",5.3,-1.12,-24.75,-10.34,7179,"化学制药"],["603676","卫信康",8.19,-2.15,-6.5,-7.66,1606,"化学制药"],["603677","奇精机械",13.33,2.62,-20.19,-8.45,5673,"家电零部件Ⅱ"],["603678","火炬电子",29.68,0.3,-10.12,-31.53,28512,"军工电子Ⅱ"],["603679","华体科技",16.53,-1.08,-15.37,-26.74,7340,"光学光电子"],["603680","今创集团",11.38,-0.96,9.21,14.95,11509,""],["603681","永冠新材",14.56,1.68,-9.69,-22.12,6015,"化学制品"],["603682","锦和商管",7.39,-0.81,-10.41,-20.52,3668,"一般零售"],["603683","晶华新材",16.4,-0.3,-4.37,7.47,37209,"化学制品"],["603685","晨丰科技",24.96,0.2,-17.64,-2.02,9734,""],["603686","福龙马",11.9,2.59,-1,-17.14,13131,"环境治理"],["603687","大胜达",11.79,4.34,-0.84,-16.49,17563,"包装印刷"],["603688","石英股份",32.4,1.31,-7.64,-26.97,18350,"非金属材料Ⅱ"],["603689","皖天然气",7.59,1.74,3.13,0.93,3480,"燃气Ⅱ"],["603690","至纯科技",17.4,1.58,-11.17,-24.43,19509,""],["603693","江苏新能",11.04,0,-4.08,-8.3,7255,"电力"],["603696","安记食品",12.82,0.47,-17.15,-4.76,22891,"调味发酵品Ⅱ"],["603697","有友食品",9.86,0.92,3.36,3.9,11708,"休闲食品"],["603698","航天工程",18.34,2.17,-1.24,-9.6,22899,"专用设备"],["603699","纽威股份",33.23,-0.54,-5.19,-21.47,18825,"通用设备"],["603700","宁水集团",10.93,-0.82,-5.54,-5.13,4619,"通用设备"],["603701","德宏股份",17.83,-1.22,-2.03,-1.71,2376,""],["603703","盛洋科技",12.14,1.59,26.3,24.62,124021,"光学光电子"],["603706","东方环宇",17.31,0.99,1.47,1.58,1769,""],["603707","健友股份",8.19,1.36,-1.44,3.54,7102,"化学制药"],["603708","家家悦",9.32,0,2.76,6.77,4631,""],["603709","中源家居",10.33,-0.58,-9.07,-19.61,3234,""],["603711","香飘飘",10.77,0.75,-7.16,-8.11,3809,""],["603712","七一二",11.33,2.53,-8.35,0.89,14891,"军工电子Ⅱ"],["603713","密尔克卫",69.2,4.72,1.05,3.77,12637,"物流"],["603716","塞力医疗",15.57,-6.15,-3.11,-7.16,22269,"医药商业"],["603717","天域生物",4.99,-0.2,-8.94,-14.85,3112,"基础建设"],["603719","良品铺子",9.68,2.11,2.88,6.5,12613,"休闲食品"],["603721","中广天择",19.57,7,-9.4,6.88,21829,"影视院线"],["603722","阿科力",23.35,-3.75,-9.01,-18.08,3173,"化学制品"],["603725","天安新材",10.19,2.1,-13.56,-9.97,4873,"家居用品"],["603726","朗迪集团",22.2,4.96,6.79,-5.77,12216,"家电零部件Ⅱ"],["603727","博迈科",21.79,4.01,8.25,13.61,13131,""],["603728","鸣志电器",58.31,0.8,4.31,11.62,61486,"电机Ⅱ"],["603730","岱美股份",9.83,-4.1,-10.22,5.47,32768,"汽车零部件"],["603733","仙鹤股份",15.64,3.71,-1.7,-14.59,11900,"造纸"],["603737","三棵树",21.01,6.38,-4.29,1.25,17849,"装修建材"],["603738","泰晶科技",24.86,3.8,-4.13,-27.01,43589,"元件"],["603739","蔚蓝生物",11.35,-1.13,-5.66,-11.06,3064,"化学制品"],["603755","日辰股份",27.16,7.56,-7.38,5.54,6967,"调味发酵品Ⅱ"],["603757","大元泵业",44.34,-0.58,-16.4,-32.91,17336,"通用设备"],["603758","秦安股份",9.01,-1.53,-7.59,-16.11,11772,"汽车零部件"],["603759","海天股份",6.65,0.61,-4.59,-14.85,1864,""],["603766","隆鑫通用",15.13,1,-4.24,4.13,16147,"摩托车及其他"],["603767","中马传动",14.7,-4.67,-5.59,-2.2,19209,""],["603768","常青股份",10.14,-3.06,-9.14,-12.59,2403,"汽车零部件"],["603773","沃格光电",55.02,0.71,-12.02,-44.96,47361,"光学光电子"],["603776","永安行",20.19,2.23,-5.08,-2.61,3111,""],["603777","来伊份",12.76,-0.23,-5.48,-6.03,7218,"休闲食品"],["603778","国晟科技",6.72,-0.74,-7.82,-17.04,16851,""],["603779","威龙股份",6.79,0.59,-6.97,-16.13,5788,"非白酒"],["603786","科博达",34.75,0.2,-6.69,-5.63,5563,"汽车零部件"],["603787","新日股份",9,0.33,-7.98,-13.46,2055,"摩托车及其他"],["603788","宁波高发",12.44,0.48,-3.57,-8.8,915,"汽车零部件"],["603790","雅运股份",22.9,2.32,-4.47,-8,4556,"化学制品"],["603797","联泰环保",3.96,-0.25,-7.49,-24.04,2132,"环境治理"],["603798","康普顿",11.82,1.03,-10.99,-17.4,3298,"炼化及贸易"],["603799","华友钴业",30.11,0.07,-4.35,-11.78,70308,"能源金属"],["603800","洪田股份",35.18,-0.14,-10.29,-34.8,8805,""],["603801","志邦家居",5.5,0.36,-7.87,-9.98,2274,"家居用品"],["603803","瑞斯康达",8.1,1.5,-12.62,-27.09,6751,"通信设备"],["603806","福斯特",11.8,0.17,-9.37,-13.11,21307,"光伏设备"],["603808","歌力思",7.16,-5.17,-10.06,-19.39,6069,"服装家纺"],["603809","豪能股份",8.39,-1.87,-3.34,-1.29,12219,""],["603810","丰山集团",10.24,-1.35,-10.35,-14.55,2032,"农化制品"],["603811","诚意药业",6.78,1.35,1.8,-1.74,3887,"化学制药"],["603813","原尚股份",20.28,0.1,-7.45,-21.36,1912,"物流"],["603815","交建股份",4.19,-1.18,-6.7,-17.06,2047,"基础建设"],["603816","顾家家居",25.33,1.81,7.39,13.71,14632,"家居用品"],["603817","海峡环保",5.51,1.29,0.73,-4.51,2568,""],["603818","曲美家居",3.4,-2.02,-18.27,-13.92,7713,"家居用品"],["603819","神力股份",12.71,-2.23,-11.23,-24.09,7798,"电机Ⅱ"],["603823","百合花",30.5,0.73,-8.68,-35.69,21875,"化学制品"],["603826","坤彩科技",12.42,0.32,-5.26,-19.4,6099,"非金属材料Ⅱ"],["603829","洛凯股份",12.72,-0.7,-12.03,-16.86,3304,"电网设备"],["603833","欧派家居",31.28,-0.26,-0.32,5.32,6607,"家居用品"],["603836","海程邦达",8.57,1.42,-2.61,-9.6,2766,"物流"],["603838","四通股份",12.8,-9.16,-12.23,-3.47,9962,"家居用品"],["603839","安正时尚",5.69,3.64,-8.08,-16.69,4620,"服装家纺"],["603848","好太太",11.96,1.36,-5.3,-9.53,1534,"家居用品"],["603855","华荣股份",18.69,3.03,11.84,9.61,10358,"专用设备"],["603856","东宏股份",10.06,-4.91,-12.29,-13.43,3359,""],["603858","步长制药",15.24,0.59,2.01,5.32,8230,"中药Ⅱ"],["603859","能科科技",36.37,-2.28,-19.44,-5.42,59715,"IT服务Ⅱ"],["603860","中公高科",25.15,5.81,-1.41,-4.34,13002,"工程咨询服务Ⅱ"],["603861","白云电器",9.72,1.78,-7.52,-9.17,6048,"电网设备"],["603863","松炀资源",12.11,9.99,-1.94,2.71,9048,"造纸"],["603866","桃李面包",4.23,2.92,1.2,0.95,6106,"休闲食品"],["603867","新化股份",25.07,-0.04,-6.73,-24.66,13494,""],["603868","飞科电器",36.73,3.29,16.35,18.69,17779,"小家电"],["603871","嘉友国际",11.53,-0.95,2.31,-1.28,8597,"物流"],["603876","鼎胜新材",13.17,-3.73,-10.83,-22.12,35567,"工业金属"],["603877","太平鸟",11.83,0.85,-0.59,0.85,1067,"服装家纺"],["603878","武进不锈",4.12,0.49,-8.63,-14.49,3196,"普钢"],["603879","永悦科技",4.18,0.97,-7.32,-14.52,3863,"塑料"],["603880","南卫股份",8.15,5.84,6.67,-6.42,5955,"医疗器械"],["603881","数据港",19.84,4.7,-6.24,-14.27,34957,"通信服务"],["603882","金域医学",28.38,3.24,-11.18,-2.28,24880,"医疗服务"],["603883","老百姓",14.91,-0.27,2.26,14.6,16687,"医药商业"],["603885","吉祥航空",9.99,2.36,5.38,2.25,14745,"航空机场"],["603886","元祖股份",13.82,1.32,6.81,10.75,10450,""],["603887","城地香江",7.57,10.03,-1.82,-9.34,25284,"IT服务Ⅱ"],["603888","新华网",16.54,6.37,-4.83,-2.47,24260,"数字媒体"],["603889","新澳股份",6.41,0.63,2.56,7.73,8654,""],["603890","春秋电子",11.25,0,-15.74,-24.66,17883,"消费电子"],["603893","瑞芯微",180.05,0.69,-14.38,-14.81,143166,"半导体"],["603895","天永智能",24.07,-1.63,-3.02,-6.91,1906,"专用设备"],["603896","寿仙谷",13.4,-1.33,-7.33,-9.33,1426,"中药Ⅱ"],["603897","长城科技",26.3,5.66,5.75,-7.36,23836,"电网设备"],["603898","好莱客",11.87,0.08,-2.22,3.67,1789,"家居用品"],["603899","晨光股份",22.66,-0.4,3.61,4.04,10195,"文娱用品"],["603900","莱绅通灵",5.11,-2.85,-10.51,-17.71,4082,"饰品"],["603901","永创智能",10.25,-0.77,-3.48,9.97,25412,""],["603903","中持股份",11.52,6.27,-3.44,-17.18,8633,"环境治理"],["603906","龙蟠科技",14.06,0.86,-6.83,-16.62,18399,"电池"],["603908","牧高笛",16.43,-0.18,-10.8,-16.22,2544,"服装家纺"],["603909","建发合诚",8.81,0.34,-5.78,-14.71,1782,"工程咨询服务Ⅱ"],["603912","佳力图",6.38,1.43,-9.12,-29.42,5661,"通用设备"],["603915","国茂股份",13.63,1.49,1.04,6.48,14911,"通用设备"],["603916","苏博特",8.86,0.34,-6.43,-14.29,5315,"水泥"],["603917","合力科技",11.77,1.2,-4.85,-16.11,3738,"汽车零部件"],["603918","金桥信息",9.54,4.61,-11.5,-7.02,9744,"IT服务Ⅱ"],["603919","金徽酒",16.92,3.61,-0.12,8.73,25772,"白酒Ⅱ"],["603920","世运电路",32.6,1.97,-8.64,-24.32,60745,"元件"],["603926","铁流股份",14.88,-1.26,-7.92,-12.52,7937,"汽车零部件"],["603927","中科软",13.82,7.21,-6.24,2.98,24888,"软件开发"],["603928","兴业股份",10.36,0,-3.81,-13.24,6999,"塑料"],["603929","亚翔集成",95,0.96,-9.26,-33.87,24201,"专业工程"],["603931","格林达",24.84,0.98,-8.97,-26.78,5550,"电子化学品Ⅱ"],["603933","睿能科技",16.72,-1.76,-17.87,-11.39,14438,"其他电子Ⅱ"],["603936","博敏电子",12.55,1.78,-15.66,-35.67,37695,"元件"],["603937","丽岛新材",9.82,0.61,-10.56,-26.11,3802,"工业金属"],["603938","三孚股份",28.74,0.6,-10.97,-34.77,16441,"化学原料"],["603939","益丰药房",26.87,1.55,5.25,21.2,35311,"医药商业"],["603948","建业股份",17.36,-0.74,-7.36,-8.58,2063,"化学制品"],["603949","雪龙集团",12.99,1.25,-6.88,-29.36,4406,"汽车零部件"],["603950","长源东谷",36.43,2.85,-11.78,-30.67,18907,"汽车零部件"],["603955","大千生态",27.72,10,2.48,12.64,21244,"基础建设"],["603956","威派格",5.96,0.51,-14.9,-12.39,6165,"专用设备"],["603958","哈森股份",15.41,3.63,-7.97,-14.67,7559,"服装家纺"],["603960","克来机电",13.81,0.95,-8.05,-19.78,6479,"汽车零部件"],["603966","法兰泰克",7.2,6.19,2.27,-1.91,7883,"专用设备"],["603967","中创物流",12.36,0.24,0.82,6.83,3011,"物流"],["603968","醋化股份",9.5,3.6,-9.87,-18.31,7210,"化学制品"],["603969","银龙股份",5.64,1.26,-13.87,-21.31,4380,"通用设备"],["603970","中农立华",9.67,0.42,-6.3,-18.47,1630,"农化制品"],["603976","正川股份",29.75,1.81,-1.33,0.54,7714,"医疗器械"],["603977","国泰集团",9.46,0.53,-5.68,-12.41,3426,"化学制品"],["603978","深圳新星",18.82,0.37,-11.6,-29.66,12541,"金属新材料"],["603979","金诚信",56.88,-2.18,-0.42,-20,32509,"工业金属"],["603980","吉华集团",7.8,0.78,-3.95,-3.23,16289,"化学制品"],["603982","泉峰汽车",5.61,1.26,-10.95,-11.37,3075,"汽车零部件"],["603983","丸美生物",23.02,-2.7,-8.87,-23.52,5208,"化妆品"],["603985","恒润股份",13.94,1.6,-5.68,-12.7,9118,"风电设备"],["603986","兆易创新",265,2.79,-4.21,-26.13,638314,"半导体"],["603987","康德莱",7.1,-0.14,-3.14,-4.95,1767,""],["603988","中电电机",15.38,0.85,-6.33,-9.21,6372,"电机Ⅱ"],["603989","艾华集团",21.92,9.98,0.05,-21.83,18543,"元件"],["603990","麦迪科技",19.74,4.61,4,4,34209,""],["603991","领先股份",114.64,1.45,-13.47,-33.43,21247,"半导体"],["603992","松霖科技",20.64,-1.62,-4.32,6.45,12449,"家居用品"],["603993","洛阳钼业",13.3,-2.56,-3.34,-20.92,151226,"工业金属"],["603995","甬金股份",21.4,-1.47,-10.2,-13.58,5065,"特钢Ⅱ"],["603997","继峰股份",11.16,0.18,-5.25,-18.02,17932,"汽车零部件"],["603998","方盛制药",9.95,-0.6,-6.13,-3.96,7682,"中药Ⅱ"],["603999","读者传媒",6.37,6.17,-0.62,0.47,10823,"出版"],["605001","威奥股份",5.09,-2.68,-6.09,-11.94,2059,"轨交设备Ⅱ"],["605003","众望布艺",23.14,-2.07,-3.9,-6.92,3778,"服装家纺"],["605005","合兴股份",14.99,0.81,-3.85,-6.37,1201,"汽车零部件"],["605006","山东玻纤",13.22,-1.27,7.69,-8.92,40067,""],["605007","五洲特纸",12.09,-0.66,-9.03,-16.74,4988,"造纸"],["605008","长鸿高科",10.05,-0.5,-11.39,-26.98,2088,"塑料"],["605009","豪悦护理",23,0.7,-8.77,-8.26,1742,"个护用品"],["605011","杭州热电",15.11,0.87,-8.42,-12.9,4583,"电力"],["605016","百龙创园",18.77,8.81,1.46,-10.54,9139,""],["605018","长华集团",10.16,-1.26,-9.21,-15.98,3037,"汽车零部件"],["605020","永和股份",27.39,0.62,-3.04,-9.15,12838,"化学制品"],["605028","世茂能源",21.07,-1.17,-1.4,-11.51,1985,"电力"],["605033","美邦股份",16.46,0,-6.64,-15.37,2080,"农化制品"],["605050","福然德",9.44,0.32,-4.26,-5.42,1733,""],["605055","迎丰股份",7.5,3.45,-5.18,-13.58,4523,"纺织制造"],["605056","咸亨国际",12.21,0.58,1.08,-9.41,9274,"通用设备"],["605058","澳弘电子",51.71,2.88,-4.24,-4.63,89093,"元件"],["605060","联德股份",28.75,-0.28,-10.02,-24.24,7042,"通用设备"],["605066","天正电气",6.36,5.12,-1.4,-3.49,5580,""],["605068","明新旭腾",16.98,-1.85,-10.55,-16.71,7598,""],["605069","正和生态",9.6,3.11,-6.52,-17.37,6148,"环境治理"],["605077","华康股份",10.01,1.62,-7.07,-12.83,3133,""],["605080","浙江自然",22.68,-0.7,-1.05,-4.22,3566,"文娱用品"],["605086","龙高股份",19.37,2.49,-5.05,-15.53,2578,"非金属材料Ⅱ"],["605088","冠盛股份",18.73,1.24,-6.4,-23.36,6268,"汽车零部件"],["605089","味知香",20.15,5.28,-8.49,-7.18,5220,"食品加工"],["605090","九丰能源",27.81,-2.11,-3.17,-9.59,19672,"燃气Ⅱ"],["605098","行动教育",53.13,1.01,-0.28,0.02,3973,"教育"],["605099","共创草坪",26.27,2.46,-2.12,-6.08,1541,"家居用品"],["605100","华丰股份",32.33,-3.98,-12.69,-3.58,13008,"通用设备"],["605108","同庆楼",12.13,5.11,3.41,0.66,6056,"酒店餐饮"],["605111","新洁能",36.84,1.85,-5.46,-35.11,38188,"半导体"],["605116","奥锐特",17.48,-4.27,-6.98,-10.64,4669,""],["605117","德业股份",71.86,6.32,3.17,-5.61,100277,"光伏设备"],["605118","力鼎光电",35.9,3.25,24.09,13.07,42096,"计算机设备"],["605122","四方新材",10.35,-1.15,-8.74,-15.66,2037,"水泥"],["605123","派克新材",71.63,0.31,-4.48,-8.4,10304,"航空装备Ⅱ"],["605128","上海沿浦",20.21,-1.03,-7.38,-11.55,3997,"汽车零部件"],["605133","嵘泰股份",25.26,-3.84,-8.18,4.16,27201,""],["605136","丽人丽妆",8.55,4.65,-2.29,-2.17,12566,"互联网电商"],["605138","盛泰集团",5.28,-0.19,-6.88,-13.44,1342,"服装家纺"],["605151","西上海",15.88,0.44,-7.29,-15.03,3592,"汽车零部件"],["605155","西大门",12.27,-1.21,-8.45,-14.76,1620,"家居用品"],["605158","华达新材",6.6,2.8,-5.72,-15.62,3141,"金属新材料"],["605162","新中港",7.9,1.94,-5.39,-34.49,5892,"电力"],["605166","聚合顺",7.25,-0.96,-9.95,-14.32,1888,"化学纤维"],["605167","利柏特",13.21,0.08,-7.17,-15.86,2703,"专业工程"],["605168","三人行",38.24,1.46,-8.89,-23.87,13263,"广告营销"],["605169","洪通燃气",12.51,-2.11,6.92,-5.44,11569,"燃气Ⅱ"],["605177","东亚药业",19.46,-7.77,-10.94,-24.78,12120,"化学制药"],["605178","时空科技",53.69,-0.02,-15.57,-16.95,9344,"专业工程"],["605179","一鸣食品",23.13,3.44,11.13,-1.54,72584,"饮料乳品"],["605180","华生科技",11.41,-0.7,-10.51,-19.19,1534,"纺织制造"],["605183","确成股份",14.37,0.7,-8.3,-11.24,1019,"橡胶"],["605186","健麾信息",20.36,-3.74,-16.76,-18,6087,"自动化设备"],["605188","国光连锁",11.38,3.27,-6.64,-9.24,10592,"一般零售"],["605189","富春染织",15.7,10.02,-3.21,13.36,24350,"纺织制造"],["605196","华通线缆",26.54,3.11,-12.02,-21.67,26154,"电网设备"],["605198","安德利",52.74,4.66,-3.81,-11.67,9951,"农产品加工"],["605208","永茂泰",10.34,-0.19,-15.33,-27.66,5772,"工业金属"],["605218","伟时电子",11.56,0.96,-12.24,-17.22,3303,""],["605222","起帆电缆",17.64,-1.45,-9.44,-17.98,4639,""],["605228","神通科技",9.9,0.41,-6.69,-10.97,2781,"汽车零部件"],["605255","天普股份",47.62,-2.06,-8.37,-13.61,2560,"汽车零部件"],["605258","协和电子",37.07,-10,-13.59,-1.01,4662,"元件"],["605259","绿田机械",17.04,0.41,-2.29,-1.22,1523,"专用设备"],["605266","健之佳",13.96,-9.99,-12.09,-11.65,2332,"医药商业"],["605268","王力安防",8.59,0.23,-7.23,-15.44,1250,"家居用品"],["605277","新亚电子",13.21,-1.05,-13.55,-20.76,6159,""],["605286","同力天启",21.57,2.42,-6.46,-10.98,3848,"专用设备"],["605287","德才股份",47.05,10.01,9.29,43.1,47194,"装修装饰Ⅱ"],["605288","凯迪股份",64.57,10,7.58,-4.75,17163,""],["605289","罗曼股份",58.51,1.02,-15.39,-38.41,15682,"专业工程"],["605296","神农集团",29.73,3.09,-0.44,-5.47,7580,"养殖业"],["605298","必得科技",40.68,0.97,-4.62,-3.49,1542,""],["605299","舒华体育",10.52,3.04,-5.9,-14.47,8016,"文娱用品"],["605300","佳禾食品",9.39,2.85,-3.1,-7.96,2709,"饮料乳品"],["605303","园林股份",21.31,10.02,-3.71,-10.01,3487,"基础建设"],["605305","中际联合",28.08,3.43,3.58,-6.02,7775,""],["605318","法狮龙",63.58,-1.56,-11.09,-10.93,6056,"装修建材"],["605319","无锡振华",20.32,1.3,-0.78,-7.09,3922,"汽车零部件"],["605333","沪光股份",20.43,10.02,12.87,24.57,27457,"汽车零部件"],["605337","李子园",9.05,1,0.67,1.46,3283,"饮料乳品"],["605338","巴比食品",21.02,0.67,17.37,19.1,34034,"食品加工"],["605339","南侨食品",13.3,-1.92,0.6,0.23,4917,"休闲食品"],["605358","立昂微",29.51,1.76,-10.32,-35.34,70742,"半导体"],["605365","立达信",13.26,6.25,-1.56,-9.48,6245,"照明设备Ⅱ"],["605366","宏柏新材",6.8,0,-7.98,-32.94,9787,"化学制品"],["605368","蓝天燃气",6.34,-1.25,-3.21,-4.67,2876,"燃气Ⅱ"],["605369","拱东医疗",17.4,0.75,-1.25,-3.65,2436,"医疗器械"],["605376","博迁新材",70.54,-0.4,-11.9,-41.18,50535,"金属新材料"],["605377","华旺科技",7.58,0.66,-2.32,-3.57,3651,"造纸"],["605378","野马电池",12.9,1.42,-6.52,-15.96,3291,"电池"],["605388","均瑶健康",5.82,3.01,-10.74,-4.75,7355,"饮料乳品"],["605389","长龄液压",57.7,-1.38,-5.86,-5.42,7952,"工程机械"],["605398","新炬网络",21.42,5.47,-4.84,-3.38,6436,"IT服务Ⅱ"],["605399","晨光新材",9.95,-1.49,-11.08,-15.68,3278,"化学制品"],["605488","福莱新材",44.98,-3.89,7.22,51.62,141136,"塑料"],["605499","东鹏饮料",111.42,3.17,6.71,0.22,66812,"饮料乳品"],["605500","森林包装",6.64,1.07,-4.88,-10.04,2279,"造纸"],["605507","国邦医药",15.3,1.73,0.72,-16.54,5080,"化学制药"],["605555","德昌股份",10.45,2.96,-9.13,-18.04,5987,"小家电"],["605566","福莱蒽特",24.2,-2.02,-8.09,-24.4,7961,"化学制品"],["605567","春雪食品",8.05,0.63,-9.56,-15.01,6101,"食品加工"],["605577","龙版传媒",13,9.98,2.85,-12.58,27827,""],["605580","恒盛能源",15.23,0.66,-11.2,-28.65,4935,""],["605588","冠石科技",34.87,-0.94,-8.02,-22.37,3520,"光学光电子"],["605589","圣泉集团",26.43,-0.64,-10.2,-26.75,35414,"塑料"],["605598","上海港湾",25.48,-2.52,13.12,8.09,40208,"专业工程"],["605599","菜百股份",13.1,-0.76,0.85,-1.58,4467,"饰品"],["688001","华兴源创",37.03,3.44,-12.55,-40.15,24524,"通用设备"],["688002","睿创微纳",147.45,6.46,-0.23,-16.08,127282,"军工电子Ⅱ"],["688003","天准科技",56.78,1.72,-16.12,-24.07,20561,"自动化设备"],["688004","博汇科技",44.4,20,22.11,44.81,37434,"IT服务Ⅱ"],["688005","容百科技",17.89,-3.92,-12.69,-20.28,25067,"电池"],["688006","杭可科技",16.94,2.29,-8.29,-14.84,11432,"电池"],["688007","光峰科技",9.4,3.75,-16.3,-11.49,7063,"消费电子"],["688008","澜起科技",163.82,3.49,-2.19,-21.39,373585,"半导体"],["688009","中国通号",4.9,-0.2,-2.78,5.15,13794,"轨交设备Ⅱ"],["688010","福光股份",21.67,2.22,-14.39,-21.12,4633,"光学光电子"],["688011","新光光电",70.03,4.15,6.29,15.95,16950,"军工电子Ⅱ"],["688012","中微公司",209.99,-1.73,-16.49,-35.26,343449,"半导体"],["688013","天臣医疗",20.06,-2.29,-7.65,-19.4,2804,"医疗器械"],["688015","交控科技",13.06,-13.05,-19.44,-21.76,6765,"轨交设备Ⅱ"],["688016","心脉医疗",86.13,0.3,-1,3.68,8527,"医疗器械"],["688017","绿的谐波",266.52,4.93,-8.94,-2.85,185972,"自动化设备"],["688018","乐鑫科技",132.24,0.49,-7.79,14.23,70889,"半导体"],["688019","安集科技",182.89,15.75,2.27,-15.05,164970,"电子化学品Ⅱ"],["688020","方邦股份",72,2.48,-17.48,-47.17,20274,"元件"],["688021","奥福科技",16.08,2.03,-7.06,-19.33,2623,"汽车零部件"],["688023","安恒信息",41.76,3.88,-19.63,-13.1,10629,"软件开发"],["688025","杰普特",329.08,0.13,2.83,-17.12,98467,"自动化设备"],["688026","洁特生物",22.47,-0.75,-3.73,-11.05,11731,""],["688027","国盾量子",292.77,6.46,-7.47,-14.34,35586,"通信设备"],["688028","沃尔德",82.82,1.42,-1.21,-30.79,72540,"通用设备"],["688029","南微医学",83.81,3.98,-3.85,2.49,16828,"医疗器械"],["688030","山石网科",14.11,1.88,-22.26,-25.66,7470,"软件开发"],["688031","星环科技",72.29,5.58,-12.09,-19.15,30116,"软件开发"],["688032","禾迈股份",64.07,2.38,-3.13,-3.54,5177,""],["688035","德邦科技",50.8,0.99,-8.8,-33.07,15990,""],["688036","传音控股",56.22,1.92,-0.67,4.64,92288,"消费电子"],["688037","芯源微",188.87,1,-22.42,-44.59,70755,"半导体"],["688038","中科通达",14.97,-0.13,-16.33,-21.88,2572,""],["688039","当虹科技",36.09,4.01,-7.71,12.56,15799,"IT服务Ⅱ"],["688041","海光信息",173.14,1.73,-12.41,-27.89,249092,"半导体"],["688045","必易微",59.35,-4.07,25.6,4.23,40865,"半导体"],["688046","药康生物",29.5,0.75,8.07,-15.69,19434,"医疗服务"],["688047","龙芯中科",86.34,5.2,-9.39,-13.47,26463,"半导体"],["688048","长光华芯",130.18,-0.09,-18.78,-55.06,92010,"半导体"],["688049","炬芯科技",40.6,2.78,-5.41,-10.67,19386,""],["688050","爱博医疗",42.68,0.95,-5.11,11.46,11426,"医疗器械"],["688051","佳华科技",20.68,3.4,-9.26,-15.32,3363,"IT服务Ⅱ"],["688052","纳芯微",162.12,-3.95,-16.84,-34.07,30285,"半导体"],["688055","龙腾光电",3,1.69,-8.56,-16.94,1390,"光学光电子"],["688056","莱伯泰科",38.89,0.75,-6.33,-25.26,2639,"通用设备"],["688057","金达莱",15.46,-1.15,-6.31,-16.62,3730,"环境治理"],["688058","宝兰德",21.25,5.51,-12.26,-16.7,3627,"软件开发"],["688059","华锐精密",66,-1.02,-7.63,-20.94,19798,"通用设备"],["688060","云涌科技",35.3,15.7,3.25,-3.63,6350,""],["688061","灿瑞科技",39.44,0.18,-0.78,-11.39,7273,"半导体"],["688062","迈威生物",20.51,2.4,-8.97,-21.12,12700,"化学制药"],["688063","派能科技",34.75,1.64,-3.95,-11.45,12707,"电池"],["688065","凯赛生物",36.83,3.02,-4.31,-3.46,14284,"化学制品"],["688067","爱威科技",19.93,0.35,-6.75,-17.22,2478,"医疗器械"],["688068","热景生物",65,-2.88,-10.63,-27.5,13057,"医疗器械"],["688069","德林海",25.98,6.91,-6.51,-25.62,6824,"环境治理"],["688070","纵横股份",28.44,0.28,-12.83,-19.68,4957,"航空装备Ⅱ"],["688071","华依科技",48.36,-1.71,-9.3,36.7,47608,"专用设备"],["688072","拓荆科技",415.74,1.96,-15.36,-36.48,199141,"半导体"],["688073","毕得医药",66.05,-1.42,12.81,-10.61,39579,"医疗服务"],["688075","安旭生物",27.7,-0.54,-5.91,-7.39,1177,"医疗器械"],["688077","大地熊",21.63,-0.18,-13.58,-18.52,3157,"金属新材料"],["688078","龙软科技",25.89,-0.12,-7.21,-14.8,2167,""],["688079","美迪凯",10.45,1.95,-10.21,-38.58,8271,""],["688080","映翰通",30.23,3.81,-14.95,-17.51,3492,"通信设备"],["688081","兴图新科",20.74,2.47,-7.11,-17.98,3908,"军工电子Ⅱ"],["688082","盛美上海",163.22,-1.46,-27.35,-42.93,62303,"半导体"],["688083","中望软件",48.1,8.33,-11.71,-5.68,20357,"软件开发"],["688084","晶品特装",37.66,0.11,-15.82,-8.81,8736,"军工电子Ⅱ"],["688085","三友医疗",11.98,-2.36,-9.46,-9.05,4235,""],["688087","英科再生",29.01,-0.99,7.86,-10.09,7058,"家居用品"],["688088","虹软科技",30.45,6.25,-2.81,5.92,21237,"IT服务Ⅱ"],["688090","瑞松科技",47.17,2.08,-15.25,-39.67,27405,"自动化设备"],["688091","上海谊众",34.5,-0.58,-6.83,-12.19,4957,""],["688092","爱科科技",20.48,6.39,-1.92,-7.97,3262,"专用设备"],["688093","世华科技",17.88,3.35,-6.93,-18.79,2898,"其他电子Ⅱ"],["688095","福昕软件",59.35,13.81,1.02,6.99,34507,"软件开发"],["688096","京源环保",6.21,-4.31,-15.99,-13.89,6262,"环境治理"],["688097","博众精工",44.29,-0.05,-10.38,5.86,28433,"自动化设备"],["688098","申联生物",7.05,0.71,-6.52,-15.71,1117,"动物保健Ⅱ"],["688099","晶晨股份",87.02,3.47,-10.78,-1.51,79327,"半导体"],["688100","威胜信息",25.1,5.33,2.24,3.04,8821,"通信设备"],["688101","三达膜",13.12,1.55,-2.24,-6.88,1341,"环境治理"],["688102","斯瑞新材",26.14,-0.49,4.27,-11.11,38880,"金属新材料"],["688103","国力电子",60,0,-8.07,-24.53,10227,"其他电子Ⅱ"],["688105","诺唯赞",22.78,0.89,3.56,-12.17,19194,"生物制品"],["688106","金宏气体",18.39,2.28,-7.87,-27.63,14549,"电子化学品Ⅱ"],["688107","安路科技",23.86,0.63,-6.91,-18.65,10881,"半导体"],["688108","赛诺医疗",13.03,-0.31,-6.34,-11.98,7353,""],["688109","品茗科技",55.49,-2.44,-13.69,-19.04,3646,"软件开发"],["688110","东芯股份",51.71,2.76,-11.83,-33.67,89819,"半导体"],["688111","金山办公",221.65,5.97,-12.44,-0.38,104435,"软件开发"],["688112","鼎阳科技",62.34,3.99,-11.73,-39.31,19680,"通用设备"],["688113","联测科技",33.79,2.42,0.9,-10.51,5420,"专用设备"],["688114","华大智造",53.13,0.09,-10.32,-27.02,26518,"医疗器械"],["688115","思林杰",49.65,-4.98,5.11,-19.52,6852,""],["688116","天奈科技",32.69,1.87,0.25,1.3,14926,"电池"],["688117","圣诺生物",14.35,0,-6.64,-19.98,5893,"生物制品"],["688118","普元信息",17.07,4.21,-12.98,-13.82,3340,"软件开发"],["688119","中钢洛耐",3.43,2.69,-3.93,-9.28,3591,"装修建材"],["688120","华海清科",167.5,2.48,-14.85,-28.4,123784,"半导体"],["688122","西部超导",41.51,0.02,-25.36,-15.72,43059,"航空装备Ⅱ"],["688123","聚辰股份",98.58,-0.97,-14.1,-35.96,53493,"半导体"],["688125","安达智能",98.22,4.05,7.04,-13.39,13663,""],["688126","沪硅产业",17.61,8.44,-7.41,-26.06,90667,"半导体"],["688127","蓝特光学",39.64,3.5,-16.52,-35.05,28172,"光学光电子"],["688128","中国电研",23.5,6.05,11,8.54,14828,"专用设备"],["688129","东来技术",20.49,4.01,-1.06,-9.58,1082,"化学制品"],["688130","晶华微",18.99,-0.05,-9.17,-27.69,3858,"半导体"],["688131","皓元医药",94.4,2.51,14.5,-5.67,41884,"医疗服务"],["688132","邦彦技术",12.88,1.9,-11.72,-20.35,1886,"军工电子Ⅱ"],["688133","泰坦科技",17.08,0.47,-8.53,-21.17,8556,"化学制品"],["688135","利扬芯片",25.52,2.49,-10.28,-32.36,20464,"半导体"],["688136","科兴制药",15.6,-1.52,-22.77,-32.1,9390,"生物制品"],["688137","近岸蛋白",149.39,-0.94,23.52,16.69,92841,""],["688138","清溢光电",28.35,9.04,5.89,-24.41,17450,"半导体"],["688139","海尔生物",31,1.04,-6.82,-10.86,7720,"医疗器械"],["688141","杰华特",62.7,-2.78,-11.59,-37.67,64714,"半导体"],["688143","长盈通",116.18,-1.76,-12.47,-29.78,100173,"通信设备"],["688146","中船特气",132.51,3.93,-7.84,-34.04,118689,"半导体"],["688147","微导纳米",54,2.96,-18.52,-49.03,45723,"半导体"],["688148","芳源股份",4.2,-1.41,-20.19,-26.36,4857,"电池"],["688150","莱特光电",28.48,3.68,-14.26,-28.22,17428,"电子化学品Ⅱ"],["688151","华强科技",14.95,0.2,-11.81,-10.06,2043,""],["688152","麒麟信安",30.64,3.69,-19.72,-22.41,8663,"软件开发"],["688153","唯捷创芯",20.61,0.29,-11.07,-20.39,6220,"半导体"],["688155","先惠技术",46.7,2.19,-1.08,-8.38,6386,""],["688156","路德科技",18.7,-0.32,-10.87,-16.28,4948,"环境治理"],["688157","松井股份",16.44,3.85,-1.8,-10.93,5109,""],["688158","优刻得",25.8,3.91,-10.35,-8.93,25322,"IT服务Ⅱ"],["688159","有方科技",25.81,1.85,-20.06,-25.85,5838,"通信设备"],["688160","步科股份",108.41,0.67,9.32,15.11,25993,"自动化设备"],["688161","威高骨科",20.11,-4.42,-10.01,-6.37,4350,"医疗器械"],["688162","巨一科技",23.17,0.65,-6.29,-9.53,2964,"专用设备"],["688163","赛伦生物",30.04,-1.18,-6.39,-26.12,1748,"生物制品"],["688165","埃夫特",14.52,3.42,-7.81,-0.21,12173,""],["688166","博瑞医药",29.39,-2,-7.2,-13.84,20972,"化学制药"],["688167","炬光科技",150.3,-0.6,-22.12,-45.51,77315,"半导体"],["688168","安博通",28.59,-2.19,-23.87,-34.2,10031,"软件开发"],["688169","石头科技",125.18,14.76,10.41,7.66,111735,"小家电"],["688170","德龙激光",46.24,5.62,0.35,-30.02,26737,""],["688171","纬德信息",19.5,3.45,-10.16,-25.05,4066,"软件开发"],["688172","燕东微",28.93,1.76,-9.43,-33.88,21363,"半导体"],["688173","希荻微",9.44,-4.45,-13.25,-27.24,8808,"半导体"],["688175","高凌信息",25.42,20.02,-4.36,1.36,15012,"军工电子Ⅱ"],["688176","亚虹医药",11.11,1.55,-6.24,-18.96,7317,"化学制药"],["688177","百奥泰",16.51,0.92,-8.38,-20.1,3832,"生物制品"],["688178","万德斯",24.02,5.21,-2.32,-18.84,2926,""],["688179","阿拉丁",14.31,1.2,-8.22,-37.69,13725,"化学制品"],["688180","君实生物",29.84,3.04,-4.91,-14.32,19057,"生物制品"],["688181","八亿时空",29.95,1.08,-10.96,-32.87,10272,"光学光电子"],["688182","灿勤科技",18.23,1.22,-19.79,-31.06,11483,"通信设备"],["688183","生益电子",65.09,-0.37,-19.81,-38.63,71524,"元件"],["688185","康希诺",71.9,-1.17,-6.01,-16.76,39278,"生物制品"],["688186","广大特材",11.7,-1.68,-10.76,-17.72,3254,"特钢Ⅱ"],["688187","时代电气",47.2,7.15,0.83,8.94,25670,"轨交设备Ⅱ"],["688188","柏楚电子",96.42,-2.99,-6.01,3.48,25340,"计算机设备"],["688190","云路股份",64.53,7.17,-0.6,-3.43,6659,""],["688191","智洋创新",14.81,-0.6,-10.09,-25.89,6344,"电网设备"],["688192","迪哲医药",59.15,6.06,-3.1,6.63,46856,"化学制药"],["688193","仁度生物",41.55,0.56,-6.25,-15.16,2487,"医疗器械"],["688195","腾景科技",96.67,-0.93,-21.01,-44.54,55969,"光学光电子"],["688196","卓越新能",31.9,0.69,-0.63,2.39,5013,"化学制品"],["688197","首药控股",34.21,5.59,-2.79,-7.17,5623,"化学制药"],["688198","佰仁医疗",71.8,-0.86,-1.73,2.37,1798,"医疗器械"],["688199","久日新材",22.29,11.9,-2.97,-12,16843,"化学制品"],["688200","华峰测控",203.61,0.85,-20.17,-47.58,95508,"半导体"],["688202","美迪西",75.8,-0.81,-3.22,-28.03,31854,"医疗服务"],["688203","海正生材",13.03,4.49,-18.87,-34.88,12838,"塑料"],["688205","德科立",99.05,-3.38,-26.38,-48.14,72474,"通信设备"],["688206","概伦电子",31.79,7.76,-10.21,-10.29,20141,"软件开发"],["688207","格灵深瞳",16.89,3.05,-15.16,-11.24,16397,"IT服务Ⅱ"],["688208","道通科技",20.04,0.15,-21.91,-17.23,20891,"计算机设备"],["688209","英集芯",23.23,3.57,-15.06,-29.37,20739,"半导体"],["688210","统联精密",23.12,-1.41,-8.17,-15.08,9100,"消费电子"],["688211","中科微至",28.28,-2.85,-6.51,-12.85,3250,"专用设备"],["688212","澳华内镜",27.75,4.72,-4.83,-0.96,4522,"医疗器械"],["688213","思特威",101.02,5.54,-7.17,9.5,70682,"半导体"],["688215","瑞晟智能",31.92,-1.42,-12.43,-27.82,2502,""],["688216","气派科技",25.74,2.84,-9.21,-33.16,6886,"半导体"],["688217","睿昂基因",20.3,0.64,-10.1,-19.7,1858,"医疗器械"],["688218","江苏北人",33.3,1.68,-17.19,-13.22,9534,"自动化设备"],["688219","会通股份",8.4,-5.51,-11.11,-17.16,7620,"塑料"],["688220","翱捷科技",91.87,9.89,3.49,-0.55,82463,"半导体"],["688221","前沿生物",12.69,-0.24,-8.65,-22.32,9298,"化学制药"],["688222","成都先导",36.27,-1.31,3.03,-16.78,68545,"医疗服务"],["688223","晶科能源",3.91,2.89,-1.76,6.25,24768,"光伏设备"],["688225","亚信安全",13.89,6.68,-14.38,-11.32,7468,"软件开发"],["688226","威腾电气",23.62,0.34,-2.44,-16.01,8444,""],["688227","品高股份",59.02,-1.89,-19.19,-17.35,11137,"IT服务Ⅱ"],["688228","开普云",65.54,0.14,-20.66,-21.52,11392,"IT服务Ⅱ"],["688229","博睿数据",56.11,0.2,-10.25,-3.66,2276,"IT服务Ⅱ"],["688230","芯导科技",51.34,7.86,0.27,-11.64,7530,"半导体"],["688231","隆达股份",19.2,0.95,-12.25,-41.36,11894,"金属新材料"],["688232","新点软件",19.23,7.85,6.36,9.95,10057,"软件开发"],["688233","神工股份",57.51,4.96,-12.7,-38.29,39884,"半导体"],["688234","天岳先进",70.63,0.3,-15.31,-32.9,50355,"半导体"],["688235","百济神州",249.73,0.2,-7.4,-3.17,37225,"化学制药"],["688236","春立医疗",12.71,0.32,-7.97,-9.99,2429,"医疗器械"],["688237","超卓航科",56.05,0.09,-0.23,-3.3,3052,"航空装备Ⅱ"],["688238","和元生物",6.35,1.6,-1.55,-25.82,14802,"医疗服务"],["688239","航宇科技",39.92,-0.2,-13.89,-27.38,26436,"航空装备Ⅱ"],["688244","永信至诚",14.88,5.23,-16.83,-25.1,6933,"软件开发"],["688246","嘉和美康",15.38,2.47,-8.72,-9.31,5105,"软件开发"],["688247","宣泰医药",7.85,-0.13,-8.74,-21.23,2446,"化学制药"],["688248","南网科技",40.19,12.01,2.17,-13.63,27692,"电网设备"],["688249","晶合集成",25.39,4.27,-5.01,-23.52,34693,"半导体"],["688251","井松智能",15.85,-1.86,-9.89,-14.32,3831,"IT服务Ⅱ"],["688252","天德钰",19.37,1.36,5.9,-6.83,12184,"半导体"],["688253","英诺特",46.24,-0.88,-7.02,-15.73,5091,"医疗器械"],["688255","凯尔达",21.85,-1.09,-15.15,-16.13,8764,"自动化设备"],["688256","寒武纪",850.29,-3.38,-12.16,-16.64,699678,"半导体"],["688257","新锐股份",29.26,0.72,-13.05,-46.35,36015,"通用设备"],["688258","卓易信息",73.42,0.58,-1.7,-10.72,28467,"IT服务Ⅱ"],["688259","创耀科技",26.48,1.53,-11.85,-19.54,2480,"半导体"],["688260","昀冢科技",62.04,2.16,-10.1,-38.09,23224,"消费电子"],["688261","东微半导",52.12,1.18,-9.59,-29.54,11864,"半导体"],["688262","国芯科技",21.68,1.93,-9.97,-22.6,11613,""],["688265","南模生物",46.83,1.28,-2.69,-14.48,8341,"医疗服务"],["688266","泽璟制药",82.5,1.12,-20.47,-22.96,31498,"化学制药"],["688267","中触媒",17.12,-2,-11.69,-21.51,3089,"化学制品"],["688268","华特气体",96.35,1.38,-4.88,-22.39,25366,"电子化学品Ⅱ"],["688269","凯立新材",21.49,1.85,-10.08,-17.66,3248,"化学制品"],["688271","联影医疗",115,0,-1.28,8.61,69462,"医疗器械"],["688272","富吉瑞",22.24,0,-12.16,-22.94,2395,"军工电子Ⅱ"],["688273","麦澜德",25.43,0.95,-6.34,-13.74,2830,"医疗器械"],["688275","万润新能",46.04,-8.83,-16.82,-28.61,23413,"电池"],["688276","百克生物",15.48,0.32,-5.61,-12.84,2479,"生物制品"],["688277","天智航",14.96,-0.33,-13.97,-1.77,8969,""],["688278","特宝生物",43.91,-0.05,-2.31,-14.81,6854,"生物制品"],["688279","峰岹科技",176.01,1.31,-10.16,-15.11,54893,"半导体"],["688280","精进电动",4.09,-1.21,-11.09,-16.02,4205,"汽车零部件"],["688281","华秦科技",40.9,-0.87,-3.08,-16.79,10441,"航空装备Ⅱ"],["688282","理工导航",45.16,-1.35,-15.75,-11.41,2047,"航天装备Ⅱ"],["688283","坤恒顺维",22.04,3.23,-10.58,-26.34,2526,"通信设备"],["688285","高铁电气",6.9,0.88,-3.64,-9.22,1029,"轨交设备Ⅱ"],["688286","敏芯股份",59.67,2.88,-0.86,18.79,55371,""],["688288","鸿泉技术",18.35,0.38,-4.83,-6.68,6597,"计算机设备"],["688289","圣湘生物",15.3,1.86,-4.2,-6.36,3486,"医疗器械"],["688290","景业智能",50.78,0.89,-13.11,-9.72,3778,"自动化设备"],["688291","金橙子",29.16,2.1,-11.8,-28.53,3113,"软件开发"],["688292","浩瀚深度",17.62,1.67,-9.41,-19.51,5490,"计算机设备"],["688293","奥浦迈",61.28,0.46,7.09,-17.79,31372,""],["688295","中复神鹰",30.08,2.35,-5.4,-14.53,11395,"化学纤维"],["688296","和达科技",15.98,0,-12.2,-34.93,6886,"软件开发"],["688297","中无人机",35.82,1.27,-12.99,-14.85,20546,"航空装备Ⅱ"],["688298","东方生物",17.14,0.35,-6.8,-9.6,1936,"医疗器械"],["688299","长阳科技",11.4,1.79,0.62,-11.97,14151,""],["688300","联瑞新材",79.41,1.78,-9.48,-29.08,52739,"非金属材料Ⅱ"],["688301","奕瑞科技",76.53,6.59,-5.46,-9.96,33770,"医疗器械"],["688302","海创药业",30.33,-0.43,6.78,-5.18,8363,"化学制药"],["688303","大全能源",16.65,3.35,-2.46,7.35,14215,"光伏设备"],["688305","科德数控",42.83,1.25,-5.29,-21.74,6184,""],["688306","均普智能",9.41,2.28,-8.28,-4.46,36326,"自动化设备"],["688307","中润光学",30.53,0.73,-12.26,-29.98,8823,"光学光电子"],["688308","欧科亿",49.11,-1.27,-22.44,-38.6,27117,"通用设备"],["688309","恒誉科技",53.61,1.15,-7.43,-28.19,6022,"环保设备Ⅱ"],["688310","迈得医疗",11.53,-1.2,-12.32,-25.37,1310,"自动化设备"],["688311","盟升电子",22.56,4.64,-7.92,-4.29,11248,"军工电子Ⅱ"],["688312","燕麦科技",30.71,5.97,-9.2,-37.54,12612,"专用设备"],["688313","仕佳光子",90.87,-1.79,-18.92,-37.54,132971,"通信设备"],["688314","康拓医疗",25.11,-0.75,-10.42,-17.09,2164,"医疗器械"],["688315","诺禾致源",18.5,1.04,2.27,-7.98,26252,"医疗服务"],["688316","青云科技",39.62,4.1,-10.81,-11.36,5287,"IT服务Ⅱ"],["688317","之江生物",16.09,0,-7.26,-11.79,2463,""],["688318","财富趋势",64,12.2,-14.07,-15.62,41917,"软件开发"],["688319","欧林生物",26.55,1.03,0.95,-13.8,11943,"生物制品"],["688320","禾川科技",28.88,-0.76,-9.9,-17.9,12496,""],["688321","微芯生物",19.72,-0.7,-12.47,-21.74,11357,"化学制药"],["688322","奥比中光",103.71,4.46,-3.86,20.94,157791,"光学光电子"],["688323","瑞华泰",17.46,-1.13,-11.36,-28.04,11165,"塑料"],["688325","赛微微电",96.8,-3.22,-7.32,-12.76,7184,"半导体"],["688326","经纬恒润",51.7,0.39,-5.24,-8.15,6066,"软件开发"],["688327","云从科技",9.34,3.66,-11.8,-3.51,20466,"IT服务Ⅱ"],["688328","深科达",49,2.32,-16.37,-34.1,20637,"半导体"],["688329","艾隆科技",16.62,3.17,-15.64,-28.93,2931,"自动化设备"],["688330","宏力达",27.49,2.57,-17.58,-25.41,5137,"电网设备"],["688331","荣昌生物",92.52,0.5,-8.31,-19.77,49079,"生物制品"],["688332","中科蓝讯",60.89,-1.57,-16.7,-30.7,20354,"半导体"],["688333","铂力特",74.3,-1.17,-8.27,-25.7,42986,"通用设备"],["688334","西高院",18.47,0.71,-0.32,4.06,3077,""],["688335","复洁科技",13.84,-1.14,-11.57,-18.73,3346,"环境治理"],["688336","三生国健",31.99,1.56,-5.78,-18.49,10051,"生物制品"],["688337","普源精电",33.22,3.17,-8.21,-35.68,9092,""],["688338","赛科希德",25.85,-0.04,-5.62,-19.17,1716,"医疗器械"],["688339","亿华通",15.64,0.9,-13.31,-15.47,6249,"电池"],["688343","云天励飞",43.6,1.16,-16.36,-29.5,31492,"IT服务Ⅱ"],["688345","博力威",39.15,2.46,-7.38,-13.25,6448,"电池"],["688347","华虹宏力",139.2,5.45,-12.01,-34.88,215433,"半导体"],["688348","昱能科技",27.31,2.28,-4.31,-8.36,3330,"光伏设备"],["688349","三一重能",13.85,3.51,-2.47,7.63,9928,"风电设备"],["688350","富淼科技",26.3,1.51,-5.02,-7.94,1851,"化学制品"],["688351","微电生理",17.62,4.38,-6.67,3.46,6306,"医疗器械"],["688352","颀中科技",12.47,1.46,-2.96,-29.43,15506,"半导体"],["688353","华盛锂电",65.33,2.08,-10.56,-16.89,15505,"电池"],["688355","明志科技",15.27,1.19,-1.61,-8.73,4873,"通用设备"],["688356","键凯科技",77.14,0.44,-2.49,-22.35,15931,"化学制药"],["688357","建龙微纳",25.12,-1.88,4.1,-5.85,2204,"化学制品"],["688358","祥生医疗",26.28,1.55,-2.34,-7.63,1902,"医疗器械"],["688359","三孚新科",59.89,-1.5,-22.08,-41.74,16593,""],["688360","德马科技",20.94,-1.83,0.14,29.15,25824,"通用设备"],["688361","中科飞测",216.42,1.47,-12.15,-40.11,151473,"半导体"],["688362","甬矽电子",36.51,4.88,-14.98,-35.83,37526,"半导体"],["688363","华熙生物",33.2,0.39,-6.8,-3.27,4906,"医疗美容"],["688365","光云科技",13.64,10.8,-10.62,-10.45,22000,"IT服务Ⅱ"],["688366","昊海生科",28.94,0.63,-6.83,-2.95,1306,"医疗器械"],["688367","工大高科",25.56,2.2,-9.84,-13.41,2504,"轨交设备Ⅱ"],["688368","晶丰明源",90.66,4.45,-0.54,-30.03,48620,"半导体"],["688369","致远互联",16.46,4.38,-17.71,-15.03,6398,"软件开发"],["688370","丛麟科技",23.78,1.32,-6.3,-16.82,977,"环境治理"],["688371","菲沃泰",14.94,1.29,-10.71,-34.57,7741,"电子化学品Ⅱ"],["688372","伟测科技",68.29,3.47,-12.16,-34.91,45335,"半导体"],["688373","盟科药业",4.91,1.45,-2,-13.25,3779,""],["688375","国博电子",62.03,3.92,-0.72,-5.6,29733,"军工电子Ⅱ"],["688376","美埃科技",50.76,20,9.02,-11.61,10600,"环保设备Ⅱ"],["688377","迪威尔",14.7,1.52,-4.98,-13.07,2977,"专用设备"],["688378","奥来德",36.78,3.96,-1.05,-22.58,17779,"光学光电子"],["688379","华光新材",43.64,-4.3,-4.65,-20,11377,"通用设备"],["688380","中微半导",27.42,1.48,-16.24,-32.02,14804,"半导体"],["688381","帝奥微",26.38,-0.26,-19.67,-36.66,17037,""],["688382","益方生物",12.54,1.21,-13.26,-28.84,45729,""],["688383","新益昌",77.63,1.72,-9.43,-39.75,14305,"专用设备"],["688385","复旦微电",45.83,0.15,-11.32,-19.53,49014,"半导体"],["688386","泛亚微透",51.81,-0.56,11.45,13.1,38486,"塑料"],["688387","信科移动",10.61,2.02,1.82,-7.98,50051,"通信设备"],["688388","嘉元科技",20.86,1.21,-6.91,-23.44,34453,"电池"],["688389","普门科技",11.59,1.58,-4.69,3.76,2786,"医疗器械"],["688390","固德威",47.38,7.93,-1.66,-13.33,35483,"光伏设备"],["688391","钜泉科技",23.64,8.14,-0.34,-10.52,4429,"半导体"],["688392","骄成超声",103.01,4.57,-8.68,-35.36,27905,"电池"],["688393","安必平",17.38,-1.08,-10.56,-21.62,3955,"医疗器械"],["688395","正弦电气",20.36,0.2,-7.89,-21.03,1740,"自动化设备"],["688396","华润微",47.15,4.5,-6.69,-16.23,55731,"半导体"],["688398","赛特新材",15.59,-0.83,-10.3,-31.26,1934,"化学制品"],["688399","硕世生物",22.19,1.79,-7.39,-17.75,3248,"医疗器械"],["688400","凌云光",36.57,-0.84,-20.31,-11.76,65843,"专用设备"],["688401","路维光电",44.63,-0.82,-11.32,-31.39,23309,"半导体"],["688403","汇成股份",14.27,2.07,-12.45,-36.25,39549,"半导体"],["688408","中信博",21.88,1.44,-4.33,-2.1,7316,"光伏设备"],["688409","富创精密",105.14,4.4,-15.87,-40.49,72974,"半导体"],["688410","山外山",10.3,-0.96,-11.36,10.28,9113,"医疗器械"],["688411","海博思创",144.51,5.81,4.39,-6.9,65355,"其他电源设备Ⅱ"],["688416","恒烁股份",50.55,5.03,-7.27,-31.03,22803,""],["688418","震有科技",22.94,-1.04,-7.31,-24.01,9153,""],["688419","耐科装备",35.21,3.56,-6.85,-28,6902,"半导体"],["688420","美腾科技",19.81,3.72,-5.71,-13.3,1434,"专用设备"],["688425","铁建重工",4.07,1.5,-0.25,4.09,6806,"工程机械"],["688426","康为世纪",17.38,-1.08,-9.34,-18.21,2028,""],["688428","诺诚健华",24.37,0.29,-5.24,-14.81,13547,"化学制药"],["688429","时创能源",8.53,3.02,-4.26,-12.96,1342,"光伏设备"],["688432","有研硅",30.08,4.3,-10.36,-43.37,85461,"半导体"],["688433","华曙高科",52.96,0.97,-7.71,-34.8,27792,"通用设备"],["688435","英方软件",24.97,2.42,-13.29,-16.12,5439,"软件开发"],["688439","振华风光",34.43,2.93,-2.47,-6.62,8209,"军工电子Ⅱ"],["688443","智翔金泰",25.39,9.77,4.88,4.7,21861,"生物制品"],["688448","磁谷科技",41.51,2.42,-20.33,-33.46,6785,"通用设备"],["688449","联芸科技",38.26,-1.29,-15.24,-33.15,23179,"半导体"],["688450","光格科技",24.84,0.28,-9.77,-22.23,2041,"电网设备"],["688455","科捷智能",13.6,-1.95,0,0,4156,"自动化设备"],["688456","有研粉材",47.82,2.07,-9.04,-31.87,14409,"金属新材料"],["688458","美芯晟",30.98,0.75,-7.8,-17.82,3583,"半导体"],["688459","哈铁科技",7.68,1.05,0,0,371,"轨交设备Ⅱ"],["688466","金科环境",14.48,10.62,11.45,3.15,7220,"环境治理"],["688468","科美诊断",5.71,0.35,-6.69,-12.54,1979,"医疗器械"],["688469","芯联集成",7.38,4.24,-8.77,-14.07,61100,"半导体"],["688472","阿特斯",7.84,2.35,-3.33,-4.16,17494,"光伏设备"],["688475","萤石网络",29.64,4.15,-1.76,8.93,13131,"计算机设备"],["688478","晶升股份",28.51,1.06,-17.41,-41.52,15037,"半导体"],["688479","友车科技",28.55,2.59,5.08,-17.87,8569,"软件开发"],["688480","赛恩斯",47.85,0.89,-10.95,-26.22,4841,"环境治理"],["688484","南芯科技",29.16,-1.09,-5.27,-10.94,11634,"半导体"],["688485","九州一轨",82.54,7.08,4.57,-21.82,45100,"轨交设备Ⅱ"],["688486","龙迅股份",36.51,-2.72,-20.78,-22.63,10809,"半导体"],["688488","艾迪药业",11.65,-2.35,-18.23,-25.94,6595,""],["688489","三未信安",23.7,5.24,-9.82,-13.09,5767,""],["688498","源杰科技",677.26,-1.7,-22.53,-57.41,274194,"半导体"],["688499","利元亨",41,4.89,-11.49,10.57,29681,""],["688500","慧辰股份",33.05,10.09,-9.96,9.54,12377,"IT服务Ⅱ"],["688501","青达环保",12.65,3.52,-3.8,-16.83,3584,"环保设备Ⅱ"],["688502","茂莱光学",328.8,7.8,-5.79,-19.47,31626,"光学光电子"],["688503","聚和材料",42.53,1.77,-12.29,-40.51,25639,"光伏设备"],["688505","复旦张江",6.86,-1.15,-7.92,-17.15,5456,""],["688506","百利天恒",253.16,3.72,-0.27,5.54,32321,"生物制品"],["688507","索辰科技",149.9,0.84,-14.76,13.07,101937,"软件开发"],["688508","芯朋微",51.57,0.82,-13.44,-34.38,15501,""],["688509","正元地信",3.79,0.53,-6.42,-8.67,1414,"IT服务Ⅱ"],["688510","航亚科技",18.52,-0.16,-7.22,-22.06,8086,"航空装备Ⅱ"],["688511","天微电子",16.51,-1.73,-9.02,-26.11,5062,"军工电子Ⅱ"],["688512","慧智微",10.47,-1.23,-13.66,-36.77,9614,""],["688513","苑东生物",41.4,0.85,-9.15,-16.2,4415,""],["688515","裕太微",96.11,0.96,-9.63,-33.13,15721,"半导体"],["688516","奥特维",38.41,5.12,1.11,-9.46,23439,"光伏设备"],["688517","金冠电气",16.39,2.82,-22.94,-3.02,8112,"电网设备"],["688518","联赢激光",20.14,20.02,14.95,-0.54,32167,""],["688519","南亚新材",184.21,-3.43,-13.62,-33.01,111426,"元件"],["688520","神州细胞",29.48,-5.15,-11.78,-16.14,8659,"生物制品"],["688521","芯原股份",98.88,0.7,-17.51,-48.8,157552,"半导体"],["688522","纳睿雷达",17,1.37,-5.81,-4.86,7039,""],["688523","航天环宇",34.71,2.09,-0.46,-8.83,19122,"航天装备Ⅱ"],["688525","佰维存储",132.33,1.19,-15.76,-33.25,189608,"半导体"],["688526","科前生物",11.54,3.59,-3.76,-5.11,2200,"动物保健Ⅱ"],["688528","秦川物联",8.21,-0.85,-13.07,-20.43,2269,"通用设备"],["688529","豪森智能",12.98,1.17,-8.15,-14.17,3289,"专用设备"],["688530","欧莱新材",39.81,5.26,-7.37,-30.65,19303,"半导体"],["688531","日联科技",78.49,2.6,-16.05,-38.19,31431,"专用设备"],["688533","上声电子",19.12,-0.42,-7.18,-3.87,3272,"汽车零部件"],["688535","华海诚科",68.85,3.07,-3.7,-32.09,36927,"半导体"],["688536","思瑞浦",257,-4.81,-5.24,-24.9,64852,"半导体"],["688538","和辉光电",2,1.01,-3.85,-1.96,6720,"光学光电子"],["688539","高华科技",20.76,0,-4.62,-13.67,5618,"元件"],["688543","国科军工",43.04,1.63,-15.56,2.55,21216,"地面兵装Ⅱ"],["688545","兴福电子",52.93,0.7,-8.75,-26.54,25114,"电子化学品Ⅱ"],["688548","XD广钢气",23.36,1.57,-4.69,-25.95,35030,"电子化学品Ⅱ"],["688549","中巨芯",15.64,4.41,-8.12,-28.97,40020,"电子化学品Ⅱ"],["688550","瑞联新材",30.47,2.21,-4.31,-16.12,5794,"电子化学品Ⅱ"],["688551","科威尔",27.22,1.87,-8.53,-28.81,6619,"其他电源设备Ⅱ"],["688552","航天南湖",29.18,4.07,-16.37,0.34,12232,"军工电子Ⅱ"],["688553","汇宇制药",10.85,3.43,-1.81,-10.26,9503,"化学制药"],["688556","高测股份",6.42,-3.02,-7.64,-15.32,13265,""],["688557","兰剑智能",17.05,-1.27,-12.61,-17.67,3099,"通用设备"],["688558","国盛智科",28.55,3.89,0.85,-15.27,6171,"通用设备"],["688559","海目星",36.27,9.64,-2.45,-34.26,43884,"自动化设备"],["688560","明冠新材",10.45,-0.29,-9.84,-17.27,3260,"光伏设备"],["688561","奇安信",24.52,0.99,-17.58,-17.64,18944,"软件开发"],["688562","航天软件",14.32,0.56,-4.54,0.92,5835,""],["688563","航材股份",48.46,1.61,-6.53,-6.78,5128,"航空装备Ⅱ"],["688565","力源科技",8.92,0.56,-10.62,-21.75,2119,"环境治理"],["688566","吉贝尔",25.51,-2.71,-4.6,-6.32,4717,"化学制药"],["688567","孚能科技",9.28,2.77,-3.73,5.57,11452,"电池"],["688568","中科星图",28.49,4.05,-8.22,-1.15,30919,"IT服务Ⅱ"],["688569","铁科轨道",18.62,3.62,-7.5,-0.11,7350,"轨交设备Ⅱ"],["688570","天玛智控",13.47,1.28,0,0,489,"自动化设备"],["688571","杭华股份",6.85,0.74,-5.65,-15.12,2520,"化学制品"],["688573","信宇人",13.99,-0.36,-13.7,-8.15,4626,"电池"],["688575","亚辉龙",10.96,1.86,-0.81,6.61,8722,"医疗器械"],["688576","西山科技",34.22,-3.55,-9.42,-14.15,1612,"医疗器械"],["688577","浙海德曼",37.79,5.12,-0.26,-6.15,6490,""],["688578","艾力斯",82.37,1.69,-4.81,-22.25,43772,"化学制药"],["688579","地纬智能",7.42,3.78,-10.49,-5.36,3710,"软件开发"],["688580","伟思医疗",37.5,-2.09,-9.32,-12.04,4163,"医疗器械"],["688581","安杰思",48.9,-1.21,-12.29,-15.25,2903,"医疗器械"],["688582","芯动联科",32.39,1.22,-10.29,-11.85,20225,"半导体"],["688583","思看科技",69.53,0.75,-14.72,-12.57,12811,"通用设备"],["688584","上海合晶",17.98,4.78,-8.07,-34.7,11866,"半导体"],["688585","上纬新材",173.29,7.63,13.93,29.64,184675,"塑料"],["688586","江航装备",10.75,3.76,-4.36,-2.27,6704,"航空装备Ⅱ"],["688588","凌志软件",9.07,8.1,0,2.37,7475,"软件开发"],["688589","力合微",16.01,-0.06,-9.55,-21.14,4888,"半导体"],["688590","新致软件",10.73,7.3,-13.14,-10.75,9689,"软件开发"],["688591","泰凌微",25.76,1.42,-14.58,-16.9,12129,"半导体"],["688592","司南导航",18.93,1.56,-13.17,-15.98,1893,"通信设备"],["688593","新相微",23.7,3.99,-12.86,-18.38,25646,"半导体"],["688595","芯海科技",23.53,-5.5,-19.43,-22.62,11299,"半导体"],["688596","正帆科技",41.53,16.92,-2.34,-31.01,111840,"专用设备"],["688597","煜邦电力",5.22,-0.19,-11.53,-15.53,2197,"电网设备"],["688598","金博股份",24.99,2.8,-6.86,-24.33,12805,"非金属材料Ⅱ"],["688599","天合光能",10.15,0.69,-7.38,-4.87,34425,"光伏设备"],["688600","皖仪科技",27.7,3.44,-1.85,-20.6,5359,"通用设备"],["688601","力芯微",37.82,-0.16,-15.43,-34.11,10277,"半导体"],["688602","康鹏科技",6.02,0.67,-8.51,-10.81,2600,"化学制药"],["688603","天承科技",66.17,-0.14,-19.21,-41.22,19963,"电子化学品Ⅱ"],["688605","先锋精科",56.06,1.37,-4.98,-32.66,15837,"半导体"],["688606","奥泰生物",45.36,5.49,-1.4,-3.85,1810,"医疗器械"],["688607","康众科技",32.6,-0.18,-0.28,-7.94,3967,"医疗器械"],["688608","恒玄科技",100.37,-1.14,-15.3,-9.29,48137,"半导体"],["688609","九联科技",7.52,2.04,-8.4,-14.64,6972,"黑色家电"],["688610","埃科光电",69.25,5.82,-7.52,-36.05,13203,"通用设备"],["688611","杭州柯林",62.21,0.21,-6.49,-3.53,7480,"电网设备"],["688612","威迈斯",24.89,5.91,-9.01,-23.72,12611,"汽车零部件"],["688613","奥精医疗",13.62,-19.98,-23.48,-30.58,651,"医疗器械"],["688615","合合信息",97,6.37,0.44,16.17,40955,"软件开发"],["688616","西力科技",9.59,-0.1,-7.08,-12.91,1971,"电网设备"],["688617","惠泰医疗",275.56,1.31,-1.44,13.61,37302,"医疗器械"],["688618","三旺通信",20.15,-3.63,-15.61,-28.37,3570,"通信设备"],["688619","罗普特",10.52,1.74,-11.83,-23.62,2525,"计算机设备"],["688620","安凯微",11.48,1.23,-10.67,-31.81,12783,"半导体"],["688621","阳光诺和",54.16,-0.57,-0.95,-24.41,10419,"医疗服务"],["688623","双元科技",55.5,-2.77,-3.33,-12.49,4247,"自动化设备"],["688625","呈和科技",36.04,2.97,-15.36,-48.34,14547,"化学制品"],["688626","翔宇医疗",39.05,-2.55,-9.93,-8.08,15057,"医疗器械"],["688627","精智达",217.01,0.64,-23.49,-49.77,90495,"通用设备"],["688628","优利德",68.13,9.57,-1.28,-25.94,33126,""],["688629","华丰科技",64.3,1.61,-14.45,-39.45,49590,""],["688630","芯碁微装",219.89,3.03,-16.94,-44.68,82475,"专用设备"],["688631","莱斯信息",33.81,3.36,-12.84,-4.44,4618,"软件开发"],["688633","星球石墨",18.03,-6,-10.79,-16.8,9584,"专用设备"],["688635","长进光子",172.26,1.21,-16.57,-30.2,11869,"通信设备"],["688636","智明达",18.74,-0.16,-1.94,-3.6,14543,"军工电子Ⅱ"],["688638","誉辰智能",29.41,4.25,-4.73,-15,1960,"电池"],["688639","华恒生物",14.75,0.68,-15.53,-16.68,5725,"化学制品"],["688646","逸飞激光",56.3,3.53,-18.76,-23.66,14465,"自动化设备"],["688648","中邮科技",28.71,1.09,-17.08,2.94,10475,""],["688651","盛邦安全",20.13,1.46,-15.07,-20.71,4404,"软件开发"],["688652","京仪装备",85.77,0.87,-19.48,-36.14,24994,"半导体"],["688653","康希通信",12.23,2.26,2.34,-17.08,14368,"半导体"],["688655","迅捷兴",44.18,-0.16,-10.14,-29.91,41990,"元件"],["688656","浩欧博",99.21,5.82,-1.38,-27.93,3877,"医疗器械"],["688657","浩辰软件",29.4,0.68,-10.37,-11.76,2533,"软件开发"],["688658","悦康药业",10.76,1.13,-14.32,-17.34,8594,"化学制药"],["688659","元琛科技",7.33,-0.81,-9.62,-19.89,2040,"化学制品"],["688660","电气风电",7.01,1.3,-5.91,-18.49,7057,"风电设备"],["688661","和林微纳",71.21,-2.05,-13.61,-23.99,23731,"半导体"],["688662","富信科技",66.86,1.81,-13.41,-41.47,36636,"其他电子Ⅱ"],["688663","新风光",41.31,2.56,-12.71,-24.54,10662,"电网设备"],["688665","四方光电",38.01,2.2,-7.13,-12.44,2205,"通用设备"],["688667","菱电电控",102.8,0.75,0.42,4.09,5129,"汽车零部件"],["688668","鼎通科技",102.15,1.52,-27.76,-51.95,61542,"通信设备"],["688669","聚石化学",50.11,-6.7,-12.77,-19.64,11350,"塑料"],["688670","金迪克",12.47,5.23,-7.58,-31.48,3048,"生物制品"],["688671","碧兴物联",18.85,1.13,-9.46,-25.67,1857,"环保设备Ⅱ"],["688676","金盘科技",48.1,4.04,-4.11,-19.69,36490,"电网设备"],["688677","海泰新光",48.84,0.08,-13.21,-34.65,16487,"医疗器械"],["688678","福立旺",18.65,3.15,-19.99,-40.34,34781,"消费电子"],["688679","通源环境",28.31,4.66,-7.85,-25.38,5951,"环境治理"],["688680","海优新材",32.06,2.79,-7.47,-17.31,3460,"光伏设备"],["688681","科汇股份",12.52,0.08,-9.99,-18.65,2341,"电网设备"],["688682","霍莱沃",28.03,0.83,-10.13,-19.11,5882,"军工电子Ⅱ"],["688683","莱尔科技",22.7,0.58,-8.47,-25.7,3861,"电子化学品Ⅱ"],["688685","迈信林",28.06,-3.84,-21.43,-15.11,8909,"航空装备Ⅱ"],["688686","奥普特",158.03,6.67,7.08,22.29,50258,"自动化设备"],["688687","凯因科技",15.47,-0.39,-7.04,-16.94,6236,"生物制品"],["688689","银河微电",33.37,2.74,-5.01,-15.06,14888,"半导体"],["688690","纳微科技",38.19,-0.93,1.08,-17.24,34066,"化学制药"],["688691","灿芯股份",50.01,3.35,0.14,-17.2,27271,"半导体"],["688692","达梦数据",179.34,7.4,-3.8,-7.03,24456,"软件开发"],["688693","锴威特",49.27,1.42,-11.81,-30.94,4859,"半导体"],["688695","中创股份",18.12,2.9,-6.1,-8.89,1834,"软件开发"],["688696","极米科技",97.83,15.01,3.15,20.69,24030,"黑色家电"],["688697","纽威数控",11.74,-0.25,-4.24,-20.69,11364,""],["688698","伟创电气",42.62,0.76,8.74,0.73,38772,"自动化设备"],["688699","明微电子",43.28,-10.65,-13.74,-32.63,31500,"半导体"],["688700","东威科技",36.39,2.25,-11,-41.21,26501,"专用设备"],["688701","卓锦股份",6.74,1.35,-10.03,-22.02,2362,""],["688702","盛科通信",165.2,0.93,-19.82,-46.32,66367,"半导体"],["688707","振华新材",9.23,1.32,-7.42,-6.29,3528,"电池"],["688708","佳驰科技",33.42,4.83,-10.94,-12.37,4326,"航空装备Ⅱ"],["688709","成都华微",18.77,-3.5,-10.62,-26.04,10746,"半导体"],["688710","益诺思",94.96,1.87,15.6,-0.88,28067,"医疗服务"],["688711","宏微科技",18.96,1.39,-14.34,-28.33,9426,""],["688712","北芯生命",27.79,0.98,-6.34,-9.12,2457,"医疗器械"],["688716","中研股份",23.26,-0.21,-6.25,-9.71,5262,"塑料"],["688717","艾罗能源",35.17,4.89,-4.33,-13.1,19310,""],["688718","唯赛勃",12.4,4.73,0.98,-15.64,3678,"塑料"],["688719","爱科赛博",40.81,2.67,-9.63,-28.18,5639,"其他电源设备Ⅱ"],["688720","艾森股份",42.33,3.24,-8.57,-33.52,11808,"半导体"],["688721","龙图光罩",28.55,1.86,-7.21,-27.65,3495,"半导体"],["688722","同益中",14.09,0.07,-2.15,-1.54,5532,""],["688726","拉普拉斯",33.94,0.18,-9.11,-26.39,12284,"光伏设备"],["688727","恒坤新材",30.35,1.57,-12.5,-33.51,4868,"半导体"],["688728","格科微",13.41,12.5,3.4,-2.97,44155,"半导体"],["688729","屹唐股份",18.33,5.41,3.44,-18.37,54226,"半导体"],["688733","壹石通",21.66,0.74,-4.5,-20.32,5858,"电池"],["688737","中自科技",13.18,-2.01,-10.64,-22.38,2533,"汽车零部件"],["688739","成大生物",20.35,1.09,-0.93,-1.55,2406,"生物制品"],["688750","金天钛业",13.2,5.35,-0.53,-3.3,4983,"小金属"],["688755","汉邦科技",24.15,-1.02,-6.18,-18.85,3282,"专用设备"],["688757","胜科纳米",22.41,2.24,-5.68,-22.13,13500,"专业服务"],["688758","赛分科技",22.83,1.29,2.28,-26.87,17178,"化学制药"],["688759","必贝特",15.09,-0.4,-10.5,-30.43,6938,""],["688765","禾元生物",30.31,-0.13,-2.48,-24.81,13368,"生物制品"],["688766","普冉股份",268.21,6.86,-2.14,-29.33,216644,"半导体"],["688767","博拓生物",36.98,-2.27,-3.05,-10.61,7113,"医疗器械"],["688768","容知日新",43.29,3.37,-17.68,-8.38,4170,"通用设备"],["688772","珠海冠宇",14.8,1.23,-4.29,6.13,23669,"电池"],["688775","影石创新",90.76,4.69,-12.65,0.96,42345,"消费电子"],["688776","国光电气",41.91,7.74,0.17,-15.63,13901,"军工电子Ⅱ"],["688777","中控技术",70.65,-1.74,-13.17,-8.34,144091,"自动化设备"],["688778","厦钨新能",36.2,0.28,-2.37,-10.16,18255,"电池"],["688779","五矿新能",6.47,1.09,-4.71,-9.62,9747,"电池"],["688781","视涯科技",45.3,12.69,-0.09,7.89,17572,"光学光电子"],["688783","西安奕材",15.07,4.07,-24.85,-45.74,86811,"半导体"],["688785","恒运昌",252.52,3.49,-4,-27.58,10924,"其他电源设备Ⅱ"],["688786","悦安新材",21.57,3.4,-4.18,-19.24,4561,"金属新材料"],["688787","海天瑞声",136.5,11.11,-6.7,55.77,89212,"IT服务Ⅱ"],["688788","科思科技",21.96,2.62,-15.7,-18.85,6215,"军工电子Ⅱ"],["688789","宏华数科",44.7,2.69,-7.34,-9.44,5356,"专用设备"],["688790","昂瑞微",69.21,-6.91,-15.28,-32.02,11594,""],["688793","倍轻松",14.3,0.63,-11.09,-20.5,2173,"小家电"],["688795","摩尔线程",323.23,0.18,-14.46,-20.92,110130,"半导体"],["688796","百奥赛图",77.55,0.26,-2.54,-39.07,11064,"医疗服务"],["688797","臻宝科技",179.04,3.56,-5.63,-30.24,30558,"半导体"],["688798","艾为电子",50.71,0.02,-3.71,-5.89,10104,"半导体"],["688799","华纳药厂",45.83,-0.8,-7.58,-16.67,4374,"化学制药"],["688800","瑞可达",33.59,-0.33,-20.09,-40.25,30092,"其他电子Ⅱ"],["688801","燧原科技",351.01,3.07,-19.71,-20.92,70352,"半导体"],["688802","沐曦股份",457.25,1.61,-8.68,-12.19,99484,"半导体"],["688805","健信超导",35.5,-1.85,0,-8.01,3089,""],["688806","泰诺麦博",21.25,-0.98,-3.98,-20.96,6758,"生物制品"],["688807","优迅股份",187.51,-0.15,-15.6,-37.12,16157,"半导体"],["688808","联讯仪器",905.08,3.1,-13.9,-38.49,172151,"通用设备"],["688809","强一股份",203,-0.5,-20.98,-38.69,24323,"半导体"],["688811","有研复材",16.18,-2.24,-3.57,-16.85,7571,"金属新材料"],["688813","泰金新能",79.08,6.75,-12.9,-41.41,28528,"专用设备"],["688816","易思维",47.18,4.38,5.55,2.57,3098,"自动化设备"],["688818","电科蓝天",45.78,-0.43,21.5,12.24,66218,"航天装备Ⅱ"],["688819","天能股份",18.17,-5.36,-9.74,-10.32,7434,"电池"],["688820","盛合晶微",75.29,1.2,-13.89,-37.88,46226,"半导体"],["688825","长鑫科技",41.78,-0.05,-2.06,-22.34,714680,"半导体"],["688826","频准激光",530.1,1.75,-12.8,-29.89,20937,"光学光电子"],["688828","国仪公司",65.37,3.88,-6.84,-25.37,10352,"通用设备"],["688835","高凯技术",266.01,7.02,-5.33,-26.01,30020,"专用设备"],["688836","宇树科技",670,3.55,-0.2,45.9,393926,"自动化设备"],["688837","信诺维",33.99,0.71,-9.95,-24.74,9297,"化学制药"],["688981","中芯国际",99.18,2.47,-3.43,-14.86,209275,"半导体"],["000001","平安银行",11.59,-0.43,2.57,2.57,118028,"银行Ⅱ"],["000002","万 科Ａ",3.18,-0.31,-7.29,-14.29,44811,"房地产开发"],["000006","深振业Ａ",5.83,-1.02,-10.34,-20.63,8311,"房地产开发"],["000007","全新好",8.88,4.47,-4.62,-18.7,5696,""],["000008","神州高铁",2.23,0.45,-3.46,-5.11,2957,"轨交设备Ⅱ"],["000009","中国宝安",6.51,1.09,-2.25,-3.7,7040,"综合Ⅱ"],["000011","深物业A",9.54,0.95,-6.56,-5.63,23231,"房地产开发"],["000012","南 玻Ａ",3.37,1.51,-6.16,-8.72,4203,"玻璃玻纤"],["000014","沙河股份",8.66,1.29,-10.63,-22.68,4358,"房地产开发"],["000017","深中华A",5.58,1.45,-8.94,-23.91,9713,"饰品"],["000019","深粮控股",5.96,1.36,-6.15,-10.66,3598,"农产品加工"],["000020","深华发Ａ",11.56,3.03,6.16,-21.17,22664,"光学光电子"],["000021","深科技",25.89,0.82,-9.32,-23.16,80199,"消费电子"],["000025","特 力Ａ",13.9,0.58,-0.22,-7.15,4721,""],["000026","飞亚达",17.15,5.09,-2.66,-8.42,13761,"饰品"],["000027","深圳能源",6.18,1.81,0.98,0.16,14983,"电力"],["000028","国药一致",21.38,1.71,1.52,9.87,10278,"医药商业"],["000029","深深房Ａ",17.48,-3.43,-14.03,-18.78,7443,"房地产开发"],["000030","富奥股份",3.6,0.28,-9.57,-6.99,3379,"汽车零部件"],["000031","大悦城",2.09,2.96,-3.24,-7.93,5755,"房地产开发"],["000032","深桑达Ａ",10.72,3.38,-6.78,-19.99,34884,"专业工程"],["000034","神州数码",20.39,2.88,-4.45,-10.18,21907,"IT服务Ⅱ"],["000035","中国天楹",4.46,1.59,-0.89,-5.11,7380,"环境治理"],["000036","华联控股",3.2,0,-8.86,-16.71,4330,""],["000037","深南电A",8.78,10.03,5.02,-2.01,8778,"电力"],["000039","中集集团",9.41,5.85,9.18,9.68,40602,"通用设备"],["000042","中洲控股",6.32,-1.71,-11.62,-22.67,3665,"房地产开发"],["000045","深纺织Ａ",8.72,0.23,-10.84,-22.49,5774,""],["000048","京基智农",13.2,3.04,-6.72,-26.56,18017,""],["000049","德赛电池",20.4,0.94,-2.81,-5.77,7653,""],["000050","深天马Ａ",5.4,1.31,-8.78,-13.74,10264,"光学光电子"],["000055","方大集团",3.35,0.9,-5.35,-12.73,2980,"装修建材"],["000058","深 赛 格",6.23,-6.03,-13.01,-12.64,17670,"一般零售"],["000059","华锦股份",4.39,1.15,-4.36,-21.89,7792,"炼化及贸易"],["000060","中金岭南",5,1.01,-4.76,-12.89,21482,"工业金属"],["000061","农 产 品",5.65,6,0.53,-3.92,12626,"一般零售"],["000062","深圳华强",18.79,1.46,-9.88,-12.77,13402,"其他电子Ⅱ"],["000063","中兴通讯",27.6,0.88,-1.61,-10.43,94022,"通信设备"],["000065","北方国际",9.6,2.35,-0.72,0.21,18949,"专业工程"],["000066","中国长城",11.15,1.46,-5.03,-21.26,44140,"计算机设备"],["000068","华控赛格",2.79,0.72,-7.62,-13.35,2720,""],["000069","华侨城Ａ",1.65,1.23,-4.07,-11.29,4866,"房地产开发"],["000070","特发信息",12.23,2.17,-5.49,-24.33,30177,"通信设备"],["000088","盐 田 港",4.57,1.33,2.01,-0.22,8016,"航运港口"],["000089","深圳机场",6.66,1.37,2.78,1.52,7768,"航空机场"],["000090","天健集团",3.1,-0.32,-8.58,-13.2,4108,"房地产开发"],["000096","广聚能源",7.52,0.53,-3.47,-4.93,4323,"炼化及贸易"],["000099","中信海直",11.8,1.99,-8.1,-6.94,7605,"航空机场"],["000100","TCL科技",4.36,-3.11,-2.24,-8.96,152263,"光学光电子"],["000151","中成股份",8.62,0.82,-6.92,-15.09,2646,""],["000153","丰原药业",5.21,-0.19,-6.96,-14.59,2690,"化学制药"],["000155","川能动力",8.69,-0.91,-5.54,-20.11,15250,"电力"],["000156","华数传媒",7.28,9.97,-9,5.81,21669,"电视广播Ⅱ"],["000157","中联重科",6.02,2.21,0.84,2.03,25799,"工程机械"],["000158","常山北明",10.64,3.6,-8.67,-12.79,15931,"IT服务Ⅱ"],["000159","国际实业",4.6,-1.08,-10.33,-16.21,3337,"炼化及贸易"],["000166","申万宏源",4.28,1.9,-2.95,-1.38,29879,"证券Ⅱ"],["000301","东方盛虹",10.37,-1.98,-13.43,-21.54,28979,"炼化及贸易"],["000333","美的集团",88.74,-0.49,3.74,8.17,178152,"白色家电"],["000338","潍柴动力",20.28,0.45,-4.02,-15.85,134624,"汽车零部件"],["000400","许继电气",23.87,8.55,3.25,15.78,75052,"电网设备"],["000401","金隅冀东",3.3,1.54,-6.78,-5.98,2566,"水泥"],["000402","金 融 街",2.17,0.93,-3.54,-16.48,4349,"房地产开发"],["000403","派林生物",9.43,0.32,-4.07,-2.28,4782,"生物制品"],["000404","长虹华意",6.28,1.62,-1.57,-6.96,3029,"家电零部件Ⅱ"],["000407","胜利股份",3.79,-0.26,-5.25,-8.89,2595,"燃气Ⅱ"],["000408","藏格矿业",66.2,-2.72,-3.62,-5.28,70746,"农化制品"],["000409","云鼎科技",8.28,3.24,-7.17,-5.04,3901,"IT服务Ⅱ"],["000410","沈阳机床",5.91,10.06,21.6,15.43,81623,"通用设备"],["000411","英特集团",9.72,-2.31,-7.98,-4.16,7135,"医药商业"],["000415","渤海租赁",4.57,0,11.22,12.32,28979,"多元金融"],["000417","合百集团",6.27,10,19.89,10,46702,"一般零售"],["000419","通程控股",4.76,1.06,-3.06,-5.19,3074,"一般零售"],["000420","吉林化纤",3.62,-0.82,-5.99,4.03,18199,"化学纤维"],["000421","南京公用",4.9,0.82,-9.43,-12.97,2590,"综合Ⅱ"],["000422","湖北宜化",9.26,3.58,-11.63,-19.32,14343,"农化制品"],["000423","东阿阿胶",49.08,2.4,1.45,8.41,25734,"中药Ⅱ"],["000425","徐工机械",6.91,3.6,-3.09,-1.71,87473,"工程机械"],["000426","兴业银锡",22.44,-2.6,-15.87,-28.04,83281,"贵金属"],["000428","华天酒店",3.39,2.42,-1.45,-12.4,5200,"酒店餐饮"],["000429","粤高速Ａ",13.5,-2.03,1.12,9.05,8340,"铁路公路"],["000430","张家界",5.96,1.53,-1.65,-11.46,3101,""],["000498","山东路桥",6.22,-0.32,-0.16,8.55,9454,"基础建设"],["000501","武商集团",6.81,1.04,-2.01,-2.3,2708,"一般零售"],["000503","国新健康",6.8,4.45,-10.42,-8.74,16106,"软件开发"],["000504","南华生物",7.79,0.26,-9.85,-37.06,8053,"医疗服务"],["000505","京粮控股",5.39,1.32,-3.74,-11.91,6601,"农产品加工"],["000506","招金黄金",12.11,-3.12,-14.65,-26.01,31061,"贵金属"],["000507","珠海港",4.63,0.65,-2.53,-5.51,2072,"电力"],["000509","华塑控股",3.09,1.64,-2.22,-11.46,3894,"光学光电子"],["000510","新金路",9.17,-1.4,-16.58,-46.46,28756,"化学原料"],["000513","丽珠集团",29.23,2.49,2.89,-0.34,32393,"化学制药"],["000514","渝 开 发",3.67,0,-5.9,-15.44,2603,"房地产开发"],["000516","国际医学",4.48,1.82,0.67,5.16,9733,"医疗服务"],["000517","荣安地产",1.84,1.1,-3.65,-7.96,2529,"房地产开发"],["000518","四环生物",3.05,-0.97,-8.96,-18.01,4023,"生物制品"],["000519","中兵红箭",13.44,0.52,-4.55,-7.05,25219,"地面兵装Ⅱ"],["000520","凤凰航运",3.55,1.43,-0.84,-12.35,8785,"航运港口"],["000521","长虹美菱",3.97,1.79,-3.63,-7.01,2491,"白色家电"],["000523","红棉股份",2.82,2.92,-2.76,-11.32,17053,"综合Ⅱ"],["000524","岭南控股",8.43,2.06,-1.98,-3.88,4082,""],["000525","红太阳",4.94,10.02,21.98,12.53,7383,"农化制品"],["000526","学大教育",29.98,3.38,-10.39,-15.38,8748,"教育"],["000528","柳 工",7.99,2.96,1.01,8.13,19471,"工程机械"],["000529","广弘控股",4.45,-0.22,-7.66,-10.98,2172,"食品加工"],["000530","冰山冷热",8.38,5.81,-2.68,61.51,154607,""],["000531","穗恒运Ａ",5.12,0.99,-1.91,-6.22,1081,"电力"],["000532","华金资本",10.33,3.61,-5.58,-17.11,7045,"多元金融"],["000533","顺钠股份",8.5,1.67,-5.03,-15.34,10062,"电网设备"],["000534","万泽股份",16.02,0.31,-15.11,-26.56,15475,"生物制品"],["000536","华映科技",2.95,0.68,-4.82,-12.68,5174,"光学光电子"],["000537","绿发电力",6.82,1.04,-3.4,-6.32,4831,"电力"],["000538","云南白药",54.27,1.04,1.16,7.79,43799,"中药Ⅱ"],["000539","粤电力Ａ",4.82,-2.63,-5.49,-2.23,16490,"电力"],["000541","佛山照明",4.91,2.08,-1.61,1.03,3199,""],["000543","皖能电力",7.25,0.42,1.54,1.26,9173,"电力"],["000544","中原环保",7.08,1,-0.84,-1.12,2281,"环境治理"],["000545","金浦钛业",1.92,-3.52,-3.03,-11.11,6906,"化学原料"],["000546","金圆股份",3.72,1.09,-6.53,-12.68,3761,"环境治理"],["000547","航天发展",12.35,0.73,-2.06,-12.16,80046,"军工电子Ⅱ"],["000548","湖南投资",4.3,1.42,-3.15,-5.9,2509,"铁路公路"],["000550","江铃汽车",16.19,5.47,1.76,0.5,10740,"商用车"],["000551","创元科技",11.33,1.89,1.62,-2.67,8121,"环保设备Ⅱ"],["000552","甘肃能化",2.33,-0.43,-1.27,-4.1,9907,"煤炭开采"],["000553","安道麦A",4.53,1.8,-9.22,-15.8,3398,"农化制品"],["000554","泰山石油",6.53,0.31,6.54,5.5,12876,"炼化及贸易"],["000555","神州信息",9.42,3.52,-9.51,-3.58,14863,"IT服务Ⅱ"],["000557","西部创业",3.62,2.26,1.97,1.4,2801,"铁路公路"],["000558","天府文旅",3.18,0.95,-5.34,-9.38,5969,"旅游及景区"],["000559","万向钱潮",12.78,1.43,0.39,16.96,145358,"汽车零部件"],["000560","我爱我家",2.78,1.09,-8.55,-25.07,32745,"房地产服务"],["000561","烽火电子",7.05,1.59,-3.69,-6.5,4205,"航空装备Ⅱ"],["000563","陕国投Ａ",2.82,2.17,0.72,-2.09,11819,"多元金融"],["000564","供销大集",1.33,0.76,-2.21,-7.64,16152,"一般零售"],["000565","渝三峡Ａ",5.52,1.47,-7.07,-13.07,2443,"化学制品"],["000566","海南海药",3.92,0.26,-6.44,-15.52,8360,"化学制药"],["000567","海德股份",4.3,2.14,-17.47,-26.12,7247,"多元金融"],["000568","泸州老窖",80.32,4.22,11.38,14.61,267311,"白酒Ⅱ"],["000570","苏常柴Ａ",4.86,1.04,-13.39,-7.09,7680,"汽车零部件"],["000571","新大洲A",4.85,-0.61,-6.19,-23.5,4022,"煤炭开采"],["000572","海马汽车",3.14,0.96,-7.89,-20.45,7310,"乘用车"],["000573","粤宏远Ａ",3.48,0.58,-13,-8.42,7542,"房地产开发"],["000576","甘化科工",7.14,-0.28,-17.84,-12.61,13683,"地面兵装Ⅱ"],["000581","威孚高科",17.03,0.29,-2.57,-3.46,11210,"汽车零部件"],["000582","北部湾港",8.12,1.37,-2.87,-13.53,12735,"航运港口"],["000586","汇源通信",9.71,0.31,-15.28,-23.74,3033,"通信设备"],["000589","贵州轮胎",4.09,0.74,-0.49,-1.68,7614,"汽车零部件"],["000590","古汉医药",7.7,-0.52,-7.79,-13.79,1550,"中药Ⅱ"],["000591","太阳能",4.14,2.22,3.5,0,25543,"电力"],["000592","平潭发展",6.42,1.1,-4.17,-29.26,69745,"林业Ⅱ"],["000593","德龙汇能",16.59,2.79,-5.51,-22.41,14972,"燃气Ⅱ"],["000595","新能股份",4.65,0.43,-8.46,-14.52,3148,""],["000596","古井贡酒",104.28,8.97,17.16,18.56,123128,"白酒Ⅱ"],["000597","东北制药",4.34,0,-3.77,-8.25,2099,"化学制药"],["000598","兴蓉环境",7.12,-1.11,1.57,1.86,15333,"环境治理"],["000599","青岛双星",4.09,9.95,-3.08,-7.26,10687,"汽车零部件"],["000600","建投能源",6.26,1.13,-4.43,-11.21,4448,"电力"],["000601","韶能股份",5.25,0.77,-7.75,-12.08,7218,"电力"],["000603","盛达资源",21.03,-1.82,-14.13,-30.04,37286,"贵金属"],["000605","渤海股份",5.2,0.19,-7.14,-12.75,1447,"环境治理"],["000607","华媒控股",3.52,5.71,-10,-6.4,8971,"广告营销"],["000608","阳光股份",5.56,2.02,-8.1,-20.57,8451,"房地产开发"],["000612","焦作万方",9.55,0.32,-1.14,-6.28,15076,"工业金属"],["000617","中油资本",6.48,4.18,-1.67,-1.07,45500,"多元金融"],["000619","海螺新材",4.41,0.68,-7.55,-15.52,2488,""],["000620","盈新发展",2.61,0.77,-6.45,-14.14,19292,"房地产开发"],["000623","吉林敖东",17.22,2.26,0.58,1.29,25234,"中药Ⅱ"],["000625","长安汽车",6.95,-0.86,-3.2,-1.42,44254,"乘用车"],["000626","远大控股",7.04,1.29,-7.38,-19.2,5694,"物流"],["000628","高新发展",38.46,1.75,-8.73,-29.77,13885,"房屋建设Ⅱ"],["000629","钒钛股份",2.64,1.93,-1.86,-4.69,15943,"冶钢原料"],["000630","铜陵有色",4.77,-1.24,-4.41,-15.28,48839,"工业金属"],["000631","顺发恒能",2.71,0,-2.52,-8.45,1517,"电力"],["000633","合金投资",4.5,-0.66,-7.79,-14.45,3337,"金属新材料"],["000635","英 力 特",7.27,1.11,-9.35,-1.09,5810,"化学原料"],["000636","风华高科",32.51,0.77,-12.94,-35.54,152778,"元件"],["000637","茂化实华",3.64,0.83,-6.2,-13.57,3356,""],["000650","仁和药业",5.06,0.6,-2.13,-1.56,6069,"中药Ⅱ"],["000651","格力电器",38.88,1.01,4.57,1.25,116746,"白色家电"],["000652","泰达股份",3.09,1.98,-3.14,-5.81,1874,"环境治理"],["000655","金岭矿业",6.27,0.8,-5,-10.68,1721,"冶钢原料"],["000656","金科股份",1.07,0.94,-0.93,-11.57,10804,"房地产开发"],["000657","中钨高新",36.33,1.45,-9.36,-31.79,120474,"小金属"],["000659","珠海中富",2.34,-0.85,-7.48,-14.23,4099,""],["000661","长春高新",72.59,4.16,-1.09,3.06,38893,"生物制品"],["000663","永安林业",4.99,0,-8.78,-17.93,2721,"林业Ⅱ"],["000665","湖北广电",3.83,4.93,-7.49,-2.79,7234,""],["000668","荣丰控股",14.43,-1.23,-10.77,-17.22,3782,"房地产开发"],["000670","盈方微",6.1,0.99,-3.94,-20.6,13564,"其他电子Ⅱ"],["000672","上峰材料",13.48,5.07,-1.1,-8.43,23799,"水泥"],["000676","智度股份",6.73,1.82,3.86,5.49,51787,""],["000678","襄阳轴承",19.89,10.01,36.7,86.76,259934,"汽车零部件"],["000679","大连友谊",5.75,0.17,-4.96,-9.16,2582,"一般零售"],["000680","山推股份",8.98,3.58,0.45,1.7,19305,"工程机械"],["000681","视觉中国",15.46,8.8,-5.67,-0.9,47832,"数字媒体"],["000682","东方电子",9.39,1.95,-4.48,-8.57,7930,"电网设备"],["000683","博源化工",5.88,3.89,10.94,7.1,40353,"化学原料"],["000685","中山公用",10.5,1.74,-0.19,-1.22,13314,"环境治理"],["000686","东北证券",7.14,3.48,-2.46,-4.8,11428,"证券Ⅱ"],["000688","国城矿业",18.58,-1.75,-8.78,-22.21,20144,"小金属"],["000690","宝新能源",5.27,-2.41,0,1.35,19928,"电力"],["000691","亚太实业",7.07,-5.1,-9.58,-21.07,4629,"化学原料"],["000692","惠天热电",3.96,-1.49,-3.41,-3.88,4391,"电力"],["000695","滨海能源",10.6,-3.02,-7.42,-15.87,3299,"电池"],["000697","炼石航空",9,6.76,3.33,0.33,11156,"航空装备Ⅱ"],["000700","模塑科技",13.84,1.99,5.97,16,80870,"汽车零部件"],["000701","厦门信达",5.89,3.7,8.49,13.73,42947,"贸易Ⅱ"],["000702","正虹科技",4.76,-1.65,-10.21,-17.82,3752,"饲料"],["000703","恒逸石化",12.86,1.42,1.5,-25.43,49183,"炼化及贸易"],["000705","浙江震元",6.05,-0.17,-10.64,-14.18,3749,"医药商业"],["000707","双环科技",4.1,0.49,-5.76,-9.31,1903,"化学原料"],["000708","中信特钢",12.13,-0.16,4.75,-5.16,12332,"特钢Ⅱ"],["000709","河钢股份",1.92,1.05,-3.03,-3.52,13169,"普钢"],["000710","贝瑞基因",9.12,-0.98,-8.97,-11.19,17020,"医疗服务"],["000711","京蓝科技",3.32,1.53,-6.48,-29.36,21872,"环境治理"],["000712","锦龙股份",7.98,4.72,-1.36,-18.26,31911,"证券Ⅱ"],["000713","国投丰乐",5.28,0.19,-5.04,-13.58,3241,"种植业"],["000715","中兴商业",5.02,1.83,-4.02,-4.74,4140,"一般零售"],["000716","黑芝麻",5.4,3.05,10.63,9.07,68145,"休闲食品"],["000717","中南股份",1.97,0.51,-6.64,-7.51,2492,"普钢"],["000718","苏宁环球",1.81,-0.55,-4.23,-11.27,2468,"房地产开发"],["000719","中原传媒",13.21,0.08,6.45,11.3,12737,"出版"],["000720","新能泰山",3.09,1.31,-7.23,-12.75,3313,"电网设备"],["000721","西安饮食",6.02,2.73,0.5,-0.66,6155,"酒店餐饮"],["000722","湖南发展",11.42,0.18,-4.75,-12.15,6254,""],["000723","美锦能源",3.17,1.6,-4.8,-7.85,8423,"焦炭Ⅱ"],["000725","京东方Ａ",4.31,-3.36,-11.5,-25.69,369612,"光学光电子"],["000726","鲁 泰Ａ",5.9,1.03,1.72,0.68,2286,""],["000727","冠捷科技",1.99,1.53,-6.57,-7.44,9900,"光学光电子"],["000728","国元证券",6.86,3.47,0.15,-3.11,22974,"证券Ⅱ"],["000729","燕京啤酒",10.86,2.84,-2.78,1.02,29672,"非白酒"],["000731","四川美丰",6.18,0.49,-13.95,-23.54,4547,"农化制品"],["000733","振华科技",34.32,0.67,-4.83,-12.29,17376,"军工电子Ⅱ"],["000735","罗 牛 山",4.9,1.66,-6.48,-13.4,8225,"养殖业"],["000736","中交发展",3.9,0.52,-8.02,-15.22,2996,""],["000737","北方铜业",10.14,-0.49,-10.35,-22.38,28859,"工业金属"],["000738","航发控制",17.45,1.28,-8.73,-7.28,15688,"航空装备Ⅱ"],["000739","普洛药业",19.98,3.15,0.81,-25.11,20279,"化学制药"],["000750","国海证券",3.44,3.93,-3.1,-3.1,19374,"证券Ⅱ"],["000751","锌业股份",3.74,0.27,-6.02,-13.79,4471,"工业金属"],["000753","漳州发展",4.44,1.37,-3.69,-19.57,6393,"综合Ⅱ"],["000755","山西高速",4.86,0.62,7.51,4.06,2435,"铁路公路"],["000756","新华制药",12.34,0.9,-3.6,-13.96,7275,"化学制药"],["000757","浩物股份",3.74,0.54,-8.33,-12.21,4152,"汽车服务"],["000758","中色股份",5.67,1.61,0.71,0.71,9924,"工业金属"],["000759","中百集团",5.42,2.65,-9.52,-12.3,24699,"一般零售"],["000761","本钢板材",2.13,0.95,-5.78,-3.64,1744,"普钢"],["000762","西藏矿业",18.14,0.33,-4.72,-9.93,13130,"能源金属"],["000766","通化金马",13.8,0.07,-8.18,-9.03,12417,"化学制药"],["000767","晋控电力",2.89,0.7,-6.45,-11.04,8178,"电力"],["000768","中航西飞",22.54,2.27,-5.13,-1.61,33988,"航空装备Ⅱ"],["000776","广发证券",19.27,6.76,1.69,-1.53,161631,"证券Ⅱ"],["000777","中核科技",14.51,1.19,-7.93,-9.54,3754,"通用设备"],["000778","新兴铸管",3.4,1.8,-2.59,-3.14,10385,"普钢"],["000779","甘咨询",7.62,1.74,-1.81,-8.75,7799,"工程咨询服务Ⅱ"],["000782","恒申新材",6.85,0.44,-7.19,-15.14,3529,"化学纤维"],["000783","长江证券",7,5.74,-6.79,-11.05,61602,"证券Ⅱ"],["000785","居然智家",2.08,2.46,-4.61,-6.76,10399,"一般零售"],["000786","北新建材",16.69,0.54,-2.85,5.3,23327,"装修建材"],["000788","北大医药",5.16,2.38,-11.51,-4.63,9760,"化学制药"],["000789","万年青",3.87,0,-3,-5.13,1093,""],["000790","华神科技",3.51,-0.57,-8.57,-20.36,4991,"中药Ⅱ"],["000791","甘肃能源",6.39,0.63,-3.33,-10.01,5398,"电力"],["000792","盐湖股份",21.97,1.01,-1.26,-5.06,69607,"农化制品"],["000795","英洛华",8.32,0.6,-1.19,1.47,6580,"金属新材料"],["000796","凯撒旅业",3.19,1.59,-2.15,-8.86,5705,"旅游及景区"],["000797","中国武夷",2.15,-1.38,-5.68,-17.24,3582,"房地产开发"],["000798","中水渔业",8.1,0.25,-6.13,-16.82,6090,""],["000799","酒鬼酒",35.47,2.6,1.26,-1.55,31689,"白酒Ⅱ"],["000800","一汽解放",5.55,0.36,-4.32,-5.14,5791,"商用车"],["000801","四川九洲",10.03,0.3,-10.69,-13.08,8453,"黑色家电"],["000802","北京文化",3.58,3.77,-1.65,-5.54,15280,"影视院线"],["000803","山高环能",6.21,2.31,-8.96,-9.88,4826,"电力"],["000807","云铝股份",25.05,-1.22,2.62,2.33,67878,"工业金属"],["000809","和展能源",2.86,0,-8.04,-16.13,2462,"风电设备"],["000810","创维数字",10.22,2.2,-7.17,13.41,31576,"黑色家电"],["000811","冰轮环境",24.26,-0.49,-9.03,-35.96,69799,"通用设备"],["000812","陕西金叶",3.39,0.59,-1.74,-7.88,3935,"包装印刷"],["000813","德展健康",2.97,5.69,-2.62,-7.19,14004,"化学制药"],["000815","美利云",13.02,4.08,-5.45,-10.7,36602,"IT服务Ⅱ"],["000816","智慧农业",2.64,2.72,0.38,-5.04,5178,"汽车零部件"],["000818","航锦科技",9.78,1.35,-6.86,-13.62,6119,"化学原料"],["000819","岳阳兴长",11.76,10.01,4.81,-0.59,8744,"炼化及贸易"],["000820","神雾节能",2.93,-1.01,-11.75,-16.52,2077,""],["000822","山东海化",3.62,-2.16,-11.46,-13.37,4174,"化学原料"],["000823","超声电子",17.27,0.41,-7.54,-22.05,163295,"元件"],["000825","太钢不锈",3.16,1.94,-5.12,-4.55,7740,"特钢Ⅱ"],["000828","东莞控股",9.89,1.75,1.23,1.12,6186,"铁路公路"],["000829","天音控股",8.4,5.4,-7.38,-2.89,16664,"专业连锁Ⅱ"],["000830","鲁西化工",10.5,1.16,-6.33,-6.42,20812,"化学原料"],["000833","粤桂股份",16.5,0.18,-4.9,-10.62,17490,"综合Ⅱ"],["000837","秦川机床",9.46,0.96,-1.15,-0.11,23834,"通用设备"],["000839","国安股份",2.41,2.12,-8.75,-15.19,7941,"通信服务"],["000848","承德露露",7.58,1.07,1.75,-5.61,14774,""],["000850","华茂股份",3.51,1.45,-4.1,-31.71,3339,"纺织制造"],["000852","石化机械",5.03,1.41,-5.45,-3.45,3749,"专用设备"],["000856","冀东装备",7.96,0.13,-7.23,-9.75,3372,"专用设备"],["000858","五 粮 液",75.09,0.52,-0.77,8.91,263763,"白酒Ⅱ"],["000859","国风新材",7.74,-1.15,-8.63,-10.94,14310,""],["000860","顺鑫农业",12.26,5.42,7.27,21.07,39975,"白酒Ⅱ"],["000862","银星能源",4.58,0.88,-6.53,-12.6,2734,"电力"],["000863","三湘印象",3.69,1.37,-3.9,-15.72,5219,"房地产开发"],["000868","安凯客车",3.24,0.31,-6.88,-22.25,3434,"商用车"],["000869","张 裕Ａ",17.14,1.36,-1.95,0.53,3514,"非白酒"],["000875","电投绿能",4.07,-0.25,-7.29,-10.75,9927,"电力"],["000876","新 希 望",6.77,3.99,-0.59,-0.88,21672,"饲料"],["000877","天山股份",3.4,2.1,-3.68,-5.56,3498,"水泥"],["000878","云南铜业",13.32,0.83,-5.06,-14.45,26036,"工业金属"],["000880","潍柴重机",20.15,1.77,-6.19,-14.65,13664,"通用设备"],["000881","中广核技",5.93,0.68,-10.15,-6.17,2464,"化学制品"],["000882","华联股份",1.4,2.19,0,-7.33,5246,"一般零售"],["000883","湖北能源",4.17,0.48,-2.11,-3.69,9388,"电力"],["000885","城发环境",11.94,1.7,1.27,3.38,2959,""],["000886","海南高速",3.9,0.26,-9.95,-14.69,5156,"铁路公路"],["000887","中鼎股份",16.71,2.52,-3.97,-10.03,45590,"汽车零部件"],["000888","峨眉山Ａ",9.98,2.89,8.71,9.19,22819,""],["000889","中嘉博创",2.92,-1.35,-10.43,-19.56,9189,"通信服务"],["000890","法尔胜",5.4,1.12,-11.18,-23.08,6909,"环保设备Ⅱ"],["000892","欢瑞世纪",4.41,9.98,2.8,1.85,49189,"影视院线"],["000893","亚钾国际",34.82,1.99,0.17,-4.08,38311,"农化制品"],["000895","双汇发展",24.5,0.33,2,3.99,21684,"食品加工"],["000897","津滨发展",1.87,1.63,6.9,-1.06,19408,"房地产开发"],["000898","鞍钢股份",1.88,0,-5.03,-4.06,6723,"普钢"],["000899","赣能股份",8.27,0.61,-4.94,-8.01,3110,"电力"],["000900","现代投资",3.6,-0.55,3.15,2.27,5226,"铁路公路"],["000901","航天科技",13.3,0,-2.13,-4.11,24133,"汽车零部件"],["000902","新洋丰",14.22,0.49,4.87,4.56,11874,"农化制品"],["000905","厦门港务",8.17,1.62,-0.85,-13.27,6906,"航运港口"],["000906","浙商中拓",5.18,1.17,-7.99,-16.32,3969,"物流"],["000908","石药景峰",5.12,2.81,-0.97,-14.41,4513,"化学制药"],["000910","大亚圣象",4.94,1.44,-5.73,-27.78,3548,"家居用品"],["000912","泸天化",3.21,0.63,-10.34,-16.41,3878,"农化制品"],["000913","钱江摩托",11.19,3.42,-0.97,6.27,4900,""],["000915","华特达因",19.3,-9.9,-20.41,-18.12,13919,"化学制药"],["000917","电广传媒",6.38,6.51,-7.94,-4.2,17541,"电视广播Ⅱ"],["000919","金陵药业",6.24,5.76,1.63,-3.41,10396,"化学制药"],["000920","沃顿科技",10.58,0,-4.59,-13.48,4790,"塑料"],["000921","海信家电",23.49,0.43,4.08,-11.47,13345,"白色家电"],["000922","佳电股份",9.3,-0.21,-13.58,-21.54,10156,"电机Ⅱ"],["000923","河钢资源",13.57,-1.02,-2.23,-9.71,14170,"冶钢原料"],["000925","众合科技",6.92,3.13,-3.49,-10.95,9259,""],["000926","福星股份",1.68,-0.59,-8.7,-20.38,2523,"房地产开发"],["000927","中国铁物",2.38,0.85,-4.05,-2.07,7167,"轨交设备Ⅱ"],["000928","中钢国际",5.57,1.46,2.21,5.9,10449,""],["000929","兰州黄河",7.36,1.52,-7.44,-20.3,3165,"非白酒"],["000930","中粮科技",4.62,1.54,-5.52,-9.23,6983,"农产品加工"],["000931","中 关 村",3.7,-0.8,-8.85,-17.92,3043,"化学制药"],["000932","华菱钢铁",3.37,0.9,-2.31,-0.59,12815,"普钢"],["000933","神火股份",25.62,-1.76,1.06,1.91,51298,"工业金属"],["000935","四川双马",17.67,-0.06,1.61,-8.31,11886,"多元金融"],["000936","华西股份",4.83,0.42,-8.35,-8.87,3111,"化学纤维"],["000937","冀中能源",4.27,-0.23,0.71,-2.51,9597,"煤炭开采"],["000938","紫光股份",23.19,0.69,-8.88,-26.26,154108,"IT服务Ⅱ"],["000948","南天信息",12.89,5.22,-10.35,-1.45,10828,"软件开发"],["000949","新乡化纤",5.28,-5.88,2.52,-19.6,29499,"化学纤维"],["000950","重药控股",5.07,0.8,-0.39,-2.5,4107,"医药商业"],["000951","中国重汽",18.72,-0.85,-8.24,-6.12,16728,"商用车"],["000952","广济药业",5.6,0.72,-7.89,-14.5,4122,""],["000953","中哲精化",4.65,-1.27,-10.94,-22.54,3895,"化学制药"],["000955","欣龙控股",3.43,-1.15,-8.78,-14.46,3363,""],["000957","中通客车",9.3,0.98,2.08,-4.22,4857,"商用车"],["000958","电投产融",5.07,1.4,4.96,3.67,9105,"电力"],["000959","首钢股份",2.95,0.68,-12.68,-12.43,8966,"普钢"],["000960","锡业股份",23.17,2.21,-7.21,-23.67,60438,"小金属"],["000962","东方钽业",36.54,0.55,-10.2,-34.17,37149,"小金属"],["000963","华东医药",26.54,-0.3,-1.01,-1.78,25908,"化学制药"],["000965","天保基建",2.8,-0.71,-7.89,-15.15,2817,"房地产开发"],["000966","长源电力",3.65,0.27,-4.69,-7.34,5585,"电力"],["000967","盈峰环境",6.33,0.8,-6.36,-16.6,20713,"环保设备Ⅱ"],["000968","蓝焰控股",6.77,-1.02,0.3,-1.6,6540,"油气开采Ⅱ"],["000969","安泰科技",14.18,0.85,-5.09,-12.03,16147,"金属新材料"],["000970","中科三环",9.89,0.92,-7.65,-9.42,11972,"金属新材料"],["000972","中基健康",3.69,2.22,-3.91,-4.16,7020,"农产品加工"],["000973","佛塑科技",10.49,1.45,-3.05,-6,15551,"塑料"],["000975","山金国际",20.15,-6.93,-9.32,-8.95,99827,"贵金属"],["000977","浪潮信息",53.97,-0.39,-5.74,-19.64,171408,"计算机设备"],["000978","桂林旅游",5.85,2.09,-2.82,-17.84,7439,"旅游及景区"],["000980","众泰汽车",1.57,1.95,-6.55,-29.91,17002,"汽车零部件"],["000981","山子高科",2.14,0.47,-8.55,-20.45,29541,"汽车零部件"],["000983","山西焦煤",6.49,0,5.01,0.31,36110,"煤炭开采"],["000985","大庆华科",15.61,0.19,-7.42,-10.14,1831,"炼化及贸易"],["000987","越秀资本",6.74,3.22,-2.46,-3.02,13919,"多元金融"],["000988","华工科技",63.1,1.53,-12.82,-31.89,153677,"自动化设备"],["000989","九芝堂",8.31,2.09,-0.84,-2.92,7763,"中药Ⅱ"],["000990","诚志股份",5.01,1.62,-5.11,-18.54,8279,"化学原料"],["000993","闽东电力",11.22,2,-4.34,-35.42,27881,"电力"],["000995","皇台酒业",15.6,10.01,16.68,37.69,19232,"白酒Ⅱ"],["000997","新 大 陆",16.5,4.63,-12.28,-14.02,24080,"计算机设备"],["000998","隆平高科",7.82,1.16,-3.22,-7.24,8137,"种植业"],["000999","华润三九",25.71,1.7,2.75,11.53,20717,"中药Ⅱ"],["001201","东瑞股份",15.11,4.35,1.62,-6.39,10027,"养殖业"],["001202","炬申股份",12.3,-0.24,-4.72,-17.09,2144,"物流"],["001203","大中矿业",17.43,0.87,-4.23,-20.05,15804,"冶钢原料"],["001205","盛航股份",12.45,-2.73,-7.3,-13.54,3063,"航运港口"],["001206","依依股份",15.22,1.47,-9.19,-10.73,2769,"个护用品"],["001207","联科科技",16.36,1.68,-3.31,-11.03,2250,"橡胶"],["001208","华菱线缆",12.35,-0.88,1.73,-6.73,16065,""],["001209","洪兴股份",15.78,-0.69,-8.84,-16.02,2506,"服装家纺"],["001210","金房能源",20.57,0.24,-2.47,-23.18,16346,"电力"],["001211","双枪科技",26.34,-0.9,-11.83,-3.55,10998,"家居用品"],["001212","中旗新材",26.62,0.57,-9.95,-28.05,6212,""],["001213","中铁特货",3.46,0.87,-1.14,0,2078,"铁路公路"],["001215","千味央厨",30.85,-1.09,-1.22,-5.43,4091,"食品加工"],["001216","华瓷股份",18.68,10.01,-26.2,-33.38,62359,"家居用品"],["001217","华尔泰",9.13,2.7,-5.88,-17.6,4369,""],["001218","丽臣实业",20.35,4.15,-0.73,-13.5,4852,"化学制品"],["001219","青岛食品",21.93,9.98,61.01,69.61,76196,"休闲食品"],["001220","世盟股份",27.3,0.44,-4.36,-13.88,1003,"物流"],["001221","悍高集团",32.78,1.45,-1.06,-0.43,5121,"家居用品"],["001222","源飞宠物",13.14,0.61,-7.14,-16.31,2799,"文娱用品"],["001223","欧克科技",32.53,-1.42,-10.78,-23.16,3034,"自动化设备"],["001225","和泰机电",32.7,3.94,6.05,-1.46,11998,"专用设备"],["001226","拓山重工",33.5,-0.42,-11.28,-27.3,2094,"工程机械"],["001227","兰州银行",2.16,0.47,2.86,4.85,14628,"银行Ⅱ"],["001228","永泰运",31.67,0.38,-4.84,-13.57,4212,"物流"],["001229","魅视科技",29.85,4.63,-12.05,-20.19,5813,""],["001230","劲旅环境",18.8,10.01,10.01,-2.84,4849,""],["001231","农心科技",17.29,-1.31,-10.56,-23.94,3073,"农化制品"],["001232","嘉立创",154.05,0.44,-12.21,-19.38,27088,"元件"],["001233","海安集团",54.85,-1.46,-2.63,26.02,20752,"汽车零部件"],["001234","泰慕士",19.9,1.58,-5.2,-37.57,3874,"服装家纺"],["001236","弘业期货",7.11,4.41,-4.57,-7.31,5948,""],["001237","惠康科技",41.59,0.07,-9.05,-14.53,2342,"通用设备"],["001238","浙江正特",21.16,1.05,-12.71,-20.12,1236,"文娱用品"],["001239","永达股份",12.01,0.5,-5.36,-1.8,5967,"工程机械"],["001246","力勤资源",27.96,0.65,-5.28,0,24021,"能源金属"],["001248","华润新能",10.39,1.07,-4.15,-9.73,18511,"电力"],["001255","博菲电气",23,0.17,-8.11,-15.84,2168,"塑料"],["001256","炜冈科技",17.56,0.34,-8.01,-17.63,3488,"专用设备"],["001257","盛龙股份",17.49,0.46,-4.89,-17.84,5889,"小金属"],["001258","立新能源",8.08,0.87,-4.49,-21.09,10679,""],["001259","利仁科技",36.27,-0.49,-8.62,-17.17,2076,"小家电"],["001260","坤泰股份",16.16,0.31,-8.08,-15.79,1855,""],["001266","宏英智能",36.5,10.01,-5.39,1.19,14368,"自动化设备"],["001267","汇绿生态",22.6,1.03,-10.29,-31.98,30623,"通信设备"],["001268","联合精密",19.82,-0.65,-6.61,-22.43,3353,""],["001269","欧晶科技",16.28,-0.06,-7.18,-16.25,2315,"光伏设备"],["001270","铖昌科技",79.56,-0.74,5.26,-17.1,63869,"军工电子Ⅱ"],["001277","速达股份",26.11,0,-8.51,-13.54,2046,"专用设备"],["001278","一彬科技",14.47,3.14,-7.78,-13.41,3571,"汽车零部件"],["001279","强邦新材",24.54,0.99,-2.55,-5.95,625,"包装印刷"],["001280","中国铀业",56.43,-2.35,-0.69,-6.42,23663,"小金属"],["001282","三联锻造",15.89,0.38,-2.7,-4.97,8994,"汽车零部件"],["001283","豪鹏科技",49.8,2.87,-10.81,7.46,17773,"电池"],["001285","瑞立科密",28.48,0,-2.96,-1.62,3453,""],["001286","陕西能源",10.18,0.3,-0.29,7.27,15784,"电力"],["001287","中电港",20.34,0.49,5.5,-11.8,84617,"其他电子Ⅱ"],["001288","运机集团",29.8,-2.77,-4.24,-11.31,8626,"专用设备"],["001289","龙源电力",14.51,0.55,-0.27,-2.48,3693,"电力"],["001296","长江材料",19.69,-0.51,6.83,-0.1,6346,"非金属材料Ⅱ"],["001298","好上好",14.17,-3.8,-15.96,-12.86,16967,"其他电子Ⅱ"],["001299","美能能源",8.68,-0.23,-7.36,-13.46,2775,"燃气Ⅱ"],["001300","三柏硕",10.36,2.37,-11.16,-15.65,4534,"文娱用品"],["001301","尚太科技",47.77,1.62,1.42,2.24,23810,"电池"],["001306","夏厦精密",56.36,1.37,-6.15,-1.51,6051,"通用设备"],["001308","康冠科技",18.44,3.77,-3.81,2.39,4907,"光学光电子"],["001309","德明利",207.75,-0.93,-14.32,-21.33,252804,"半导体"],["001311","多利科技",14.64,-0.68,-2.91,-12.63,8570,"汽车零部件"],["001312","福恩股份",15.93,0.63,-6.07,-10.66,1214,"纺织制造"],["001313","粤海饲料",6.48,0.78,-9,-9.89,2594,""],["001314","亿道信息",36.65,3.01,-16.59,-28.08,13361,"消费电子"],["001316","润贝航科",23.9,-0.21,-3.43,-13.41,3833,"炼化及贸易"],["001317","三羊马",52.2,-0.48,-2.11,-18.27,44615,""],["001318","阳光乳业",14.43,0,19.5,22.44,48533,"饮料乳品"],["001319","铭科精技",18.8,1.51,-6.85,-10.62,3740,"汽车零部件"],["001322","箭牌家居",5.91,0.68,-5.89,-6.93,1119,"家居用品"],["001323","慕思股份",16.95,0.36,-5.89,-6.92,2696,""],["001324","长青科技",17.53,-0.85,-6.26,-12.67,3090,"轨交设备Ⅱ"],["001325","元创股份",32.79,2.44,-9.14,-9.47,2304,"橡胶"],["001326","联域股份",83,5.53,-8.08,-19.23,12821,"照明设备Ⅱ"],["001328","登康口腔",33.4,1.33,-0.83,9.53,11669,""],["001330","博纳影业",5.35,5.73,-3.61,-16.04,46524,""],["001331","胜通能源",30.67,-3.95,-12.25,-24.57,34206,"燃气Ⅱ"],["001332","锡装股份",21.65,2.61,-5.09,-18.29,2712,"专用设备"],["001333","光华股份",17.51,0.63,-10.22,-12.29,1463,"塑料"],["001335","信凯科技",28.1,-0.35,-6.8,-15.33,2071,"化学制品"],["001336","楚环科技",14.96,0.13,-10.84,-21.38,3839,"环保设备Ⅱ"],["001337","四川黄金",33.66,-3.83,-10.92,-22.91,26842,"贵金属"],["001338","永顺泰",8.12,2.14,-4.47,-12.3,3459,"农产品加工"],["001339","智微智能",56.52,-2.45,-10.05,-18.53,62299,"计算机设备"],["001356","富岭股份",8.24,0.12,-4.62,-11.86,1628,"家居用品"],["001358","兴欣新材",20.85,0.77,-8.44,-15.56,1630,"化学制品"],["001359","平安电工",68.51,1.9,-1.61,-15.42,15505,"塑料"],["001360","南矿集团",15.59,-1.7,-3.17,-20.39,9073,"专用设备"],["001365","天海电子",29.17,1,-6,-20.46,5019,"汽车零部件"],["001366","播恩集团",10.93,-0.82,-8,-16.56,2493,"饲料"],["001367","海森药业",18.82,0.75,-3.34,-12.3,2013,"化学制药"],["001368","通达创智",23.92,4.59,-13.28,-42.82,9109,"文娱用品"],["001369","双欣材料",10.53,0.77,-7.48,-11.97,2828,"化学纤维"],["001373","翔腾新材",24.74,0.24,-12.93,-21.42,3103,"光学光电子"],["001376","百通能源",9.66,2.33,-6.3,-23.33,5191,"电力"],["001378","德冠新材",16.74,1.89,-11.15,-25.1,5250,""],["001379","腾达科技",14.42,-0.69,-3.22,-8.09,5045,"通用设备"],["001380","华纬科技",14.05,0.86,-7.02,-24.83,1830,"汽车零部件"],["001382","新亚电缆",14.97,1.22,-5.44,-8.5,1366,"电网设备"],["001386","马可波罗",16,1.91,7.1,1.33,4192,"家居用品"],["001387","雪祺电气",10.45,0.1,-9.14,-15.53,2248,""],["001388","信通电子",22.02,0.69,-0.95,11.02,6742,"电网设备"],["001389","广合科技",88.32,3.3,-17.47,-50.32,82044,"元件"],["001390","古麒绒材",15.05,0.47,-4.81,-13.61,1963,""],["001391","国货航",4.02,1.77,1.52,5.25,6586,"物流"],["001393","维通利",35.85,0.2,0.14,-9.33,3992,"电网设备"],["001395","亚联机械",23.9,0.08,-4.4,-20.87,2533,"专用设备"],["001396","誉帆科技",25.73,1.18,-7.77,-18.49,1289,"基础建设"],["001399","惠科股份",16.16,2.28,-4.78,-28.77,18233,"光学光电子"],["001400","江顺科技",94.95,-2.32,29.67,14.2,38037,"专用设备"],["001696","宗申动力",12.66,1.61,-8.72,-20.13,22948,"通用设备"],["001872","招商港口",25.37,0.32,5.09,5.22,10191,"航运港口"],["001896","豫能控股",8.78,0.11,-5.38,-16.6,12183,"电力"],["001914","招商积余",8.51,2.28,-5.12,-5.96,11443,"房地产服务"],["001965","招商公路",10.04,-1.47,-2.43,2.03,15500,"铁路公路"],["001979","招商蛇口",7.94,-2.46,-2.94,10.15,65423,"房地产开发"],["002001","新 和 成",25.06,-2.11,-3.21,-1.88,53366,"化学制品"],["002003","伟星股份",12.77,2,8.49,12.6,12988,"纺织制造"],["002004","华邦健康",4.51,3.2,7.4,4.65,12973,"化学制药"],["002005","德豪润达",2.17,0,-3.13,-21.66,2578,"小家电"],["002006","精工科技",11.97,-1.16,-10.28,-8.77,10145,"专用设备"],["002007","华兰生物",12.09,0.58,-8.06,-8.34,9645,"生物制品"],["002008","大族激光",51.23,1.51,-12.34,-37.52,172420,"自动化设备"],["002009","天奇股份",16.6,-3.66,-3.44,7.94,77379,"专用设备"],["002010","传化智联",4.45,1.83,-3.67,-0.22,4004,"物流"],["002011","盾安环境",11.56,3.68,11.41,-10.21,31272,"家电零部件Ⅱ"],["002012","凯恩股份",5.33,-1.48,-8.12,-23.23,3280,"造纸"],["002014","永新股份",11.66,2.1,3.83,6.19,4129,"包装印刷"],["002015","协鑫能科",12.02,0.42,-6.39,-17.22,20652,"电力"],["002016","世荣兆业",3.83,-0.52,-12.18,-17.14,3142,"房地产开发"],["002017","东信和平",12.27,3.63,-7.81,-10.76,10691,""],["002019","亿帆医药",9.27,0.43,-1.69,-1.07,4747,"化学制药"],["002020","京新药业",11.4,1.33,-0.26,0.62,9074,"化学制药"],["002021","中捷资源",2.15,-0.46,-8.9,-16.02,3816,"专用设备"],["002022","科华生物",5,-0.99,-9.09,-17.22,3930,"医疗器械"],["002023","海特高新",8.46,1.32,-4.72,-9.12,7152,"航空装备Ⅱ"],["002025","航天电器",48.96,2.9,-2.16,-28.54,37158,"军工电子Ⅱ"],["002026","山东威达",10.24,1.49,-7.84,-6.15,7836,"通用设备"],["002027","分众传媒",5.44,3.42,5.02,16.24,109093,"广告营销"],["002028","思源电气",106.23,4.18,-0.55,-12.27,87885,"电网设备"],["002029","七 匹 狼",9.11,6.67,14.72,2.93,47684,""],["002030","达安基因",5.23,0.97,-2.61,-6.94,4843,""],["002031","巨轮智能",5.08,-2.68,-2.5,-8.63,78251,"专用设备"],["002032","苏 泊 尔",43.25,1.29,3.39,9.05,9585,"小家电"],["002033","丽江股份",8.27,0.85,2.35,1.1,8304,"旅游及景区"],["002034","旺能环境",14.65,2.52,7.33,5.78,12482,""],["002035","华帝股份",4.23,1.44,-4.3,-11.87,2957,"厨卫电器"],["002036","联创电子",4.87,-0.61,-14.39,-18.26,12366,"光学光电子"],["002037","保利联合",6.3,1.12,-6.25,-6.11,3179,""],["002038","双鹭药业",5.05,1.41,-3.63,-10,4449,"化学制药"],["002039","黔源电力",18.41,-0.65,-0.11,-5.01,8946,""],["002040","南 京 港",7.83,0.64,-2.24,-12.21,3879,"航运港口"],["002041","登海种业",8.39,0.48,-4.33,-10.74,8264,""],["002042","华孚时尚",3.2,1.59,-4.48,-12.81,4400,"纺织制造"],["002043","兔 宝 宝",12.56,-0.24,-5.13,10.75,7113,"装修建材"],["002044","美年健康",4.77,2.36,-4.02,8.16,35241,"医疗服务"],["002045","国光电器",8.82,9.98,-2,2.2,26239,"消费电子"],["002046","国机精工",52.59,1.27,-4.77,-14.53,37173,"通用设备"],["002047","宝鹰股份",2.56,0.79,-8.57,-17.68,3873,"装修装饰Ⅱ"],["002048","宁波华翔",17.46,0.06,-10.1,-2.35,39289,"汽车零部件"],["002049","紫光国微",47.92,1.12,-14.31,-18.3,32745,"半导体"],["002050","三花智控",33.42,0.54,-2.85,-5.35,152531,"家电零部件Ⅱ"],["002051","中工国际",8.24,1.35,-2.6,-2.83,10066,"专业工程"],["002052","同洲电子",6.35,-0.31,-7.84,-20.82,4367,"其他电源设备Ⅱ"],["002053","云南能投",8.5,1.55,-6.28,-9.56,2878,"电力"],["002054","德美化工",6.22,0.65,-3.72,-11.02,3515,"化学制品"],["002056","横店东磁",16.29,2.13,-1.81,-14.84,21102,"光伏设备"],["002057","中钢天源",7.28,0,-6.06,-14.65,6754,""],["002058","紫竹高科",19.21,10.02,3.06,15.1,18716,"电池"],["002059","云南旅游",3.83,1.06,-1.54,-9.03,4625,"旅游及景区"],["002060","广东建工",3.1,0.65,-0.96,3.33,3264,"基础建设"],["002061","浙江交科",3.22,0.94,-2.13,-1.23,4223,"基础建设"],["002062","宏润建设",7.8,-2.38,-3.46,-11.25,11866,"基础建设"],["002063","远光软件",5.15,4.04,-5.17,-1.15,10963,"软件开发"],["002064","华峰化学",8.6,-0.35,-0.12,-8.32,23887,"化学纤维"],["002065","东华软件",6.09,4.28,-7.72,-5.57,16992,"IT服务Ⅱ"],["002066","瑞泰科技",14.17,-2.48,-13.7,-27.89,7283,"装修建材"],["002067","景兴纸业",3.51,0.57,-4.36,-11.14,6959,"造纸"],["002068","黑猫股份",7.14,0.85,-7.86,-21.6,7895,"橡胶"],["002069","獐子岛",3.21,-0.31,-7.49,-12.53,4588,"渔业"],["002072","凯瑞德",5.83,0.34,-12.52,-18.19,2905,"贸易Ⅱ"],["002073","软控股份",5.7,1.06,0.89,1.79,12971,""],["002074","国轩高科",22.96,1.64,-13.33,-11.97,42658,"电池"],["002075","沙钢股份",3.24,1.89,-5.56,-6.65,4941,""],["002076","星光股份",1.88,0.53,-16.52,-10.53,10136,"照明设备Ⅱ"],["002077","大港股份",11,1.1,-14.33,-25.63,18635,"半导体"],["002078","太阳纸业",13.84,0.51,6.3,2.22,28642,"造纸"],["002079","苏州固锝",7.7,2.26,-4.23,-9.94,10281,"光伏设备"],["002080","中材科技",33.56,1.36,-8.98,-36.35,92583,"玻璃玻纤"],["002081","金 螳 螂",3.85,2.39,-5.64,-19.12,22611,"装修装饰Ⅱ"],["002083","孚日股份",8.58,3.5,-2.39,-6.84,16594,"纺织制造"],["002084","海鸥住工",3.87,0.26,-11.62,-33.1,8585,"家居用品"],["002085","万丰奥威",8.41,0.96,-11.74,-9.27,23811,"汽车零部件"],["002086","东方海洋",3.11,9.89,35.22,53.96,51880,"农产品加工"],["002088","鲁阳节能",7.41,-4.26,-4.39,-6.91,9303,"装修建材"],["002090","金智科技",7.92,0.76,-9.81,-10.42,2122,"电网设备"],["002091","江苏国泰",7.68,2.26,3.64,2.67,7926,"贸易Ⅱ"],["002092","中泰化学",3.88,-0.26,-7.38,-9.53,9285,"化学原料"],["002093","国脉科技",7.1,2.75,-1.53,-12.99,17181,""],["002094","青岛金王",4.8,10.09,5.26,-5.14,22781,""],["002095","生 意 宝",15.31,9.99,-7.1,-3.22,20077,"数字媒体"],["002096","易普力",9.05,3.08,-1.31,1,3559,"化学制品"],["002097","山河智能",5.77,-1.54,-18.85,-14.26,13767,""],["002098","浔兴股份",6.92,0.29,-7.49,-16.83,2385,"纺织制造"],["002099","海翔药业",5.59,0.9,-4.28,-6.83,5623,"化学制药"],["002100","天康生物",7.94,4.89,0.89,1.15,17488,"养殖业"],["002101","广东鸿图",7.81,0.77,-8.12,-7.46,3417,"汽车零部件"],["002103","广博股份",6.25,4.52,-4.43,-5.16,7197,"文娱用品"],["002104","恒宝股份",9.22,3.13,-7.06,-9.79,20119,"通信设备"],["002105","信隆健康",4.91,0.2,-9.07,-17.89,3108,"摩托车及其他"],["002106","莱宝高科",9.01,2.15,-11.32,-25.9,6774,"光学光电子"],["002107","沃华医药",5.86,0.69,-3.14,-17.58,2839,"中药Ⅱ"],["002108","沧州明珠",3.95,0.25,-4.13,-6.84,4099,"塑料"],["002110","三钢闽光",2.67,1.52,-3.97,-6.34,3223,"普钢"],["002111","威海广泰",7.74,0.78,-3.37,-15.7,4321,"航空装备Ⅱ"],["002112","三变科技",11.68,-4.89,-19.95,-15.91,14022,"电网设备"],["002114","罗平锌电",5.66,-1.22,-11.42,-20.51,2993,""],["002115","三维通信",8.63,3.23,-11.03,-9.54,22799,""],["002116","中国海诚",6.59,0.61,-5.99,-6.79,1825,"专业工程"],["002117","东港股份",6.82,2.1,-15.42,-12.93,4076,"包装印刷"],["002119","康强电子",18.22,1.17,-9.67,-38.71,30012,""],["002120","韵达股份",6.2,0.49,-7.32,-8.42,22970,"物流"],["002121","科陆电子",4.13,2.48,-1.9,0,8175,"电网设备"],["002123","梦网科技",7.31,3.98,-4.69,-2.92,11208,"通信服务"],["002124","天邦食品",1.82,1.68,-5.18,-8.5,7606,"养殖业"],["002125","湘潭电化",10.98,2.52,1.39,-5.84,12194,"电池"],["002126","银轮股份",28.93,0.98,-9.29,-15.89,36513,"汽车零部件"],["002127","南极电商",2.86,4.76,-2.07,-3.73,10269,"互联网电商"],["002128","电投能源",27.6,-3.06,-4.99,-0.4,40081,"煤炭开采"],["002130","沃尔核材",14.12,1.73,-3.55,-9.95,16824,"其他电子Ⅱ"],["002131","利欧股份",3.79,3.27,-9.35,-10,62189,"通用设备"],["002132","恒星科技",3.27,0,-8.4,-18.05,7776,"通用设备"],["002133","广宇集团",2.4,-2.04,-10.45,-15.19,3265,""],["002134","天津普林",17.21,-1.15,-17.41,-29.14,25111,"元件"],["002135","东南网架",4.47,0.22,-15.21,-24.02,6186,""],["002136","安 纳 达",9.85,0.82,-6.99,-15.23,5529,"化学原料"],["002137","实益达",6.78,0.44,-8.64,-12.53,8874,"光学光电子"],["002138","顺络电子",39.87,-1.12,0.2,-16.79,76420,"元件"],["002139","拓邦股份",9.51,0.85,-3.84,-0.83,11468,"消费电子"],["002140","东华科技",9.44,2.28,4.08,4.78,5639,"专业工程"],["002141","贤丰控股",4.89,2.3,-5.41,-22.1,30066,"元件"],["002142","宁波银行",34.37,-2.27,0.97,-0.64,119377,"银行Ⅱ"],["002144","宏达高科",9.08,0,-11.24,-16.08,3084,"纺织制造"],["002145","钛能化学",3.74,0.81,-4.59,-19.4,10983,"化学原料"],["002146","荣盛发展",1.05,0.96,-4.59,-14.05,5080,""],["002148","北纬科技",5.64,1.99,-8.14,-8.29,5587,"通信服务"],["002149","西部材料",34.35,2.32,22.43,8.98,194009,"小金属"],["002150","正泰电源",18.61,1.69,6.23,-7.28,14475,"光伏设备"],["002151","北斗星通",25.66,0.43,-8.1,-9.84,20945,"军工电子Ⅱ"],["002152","广电运通",8.56,5.94,-6.54,-3.49,24392,"计算机设备"],["002153","石基信息",7.08,5.36,-7.81,-2.88,12584,"软件开发"],["002154","报 喜 鸟",3.37,1.2,-5.35,-11.81,6740,"服装家纺"],["002155","湖南黄金",17.57,-1.51,-12.33,-22.5,58441,"贵金属"],["002156","通富微电",41.17,1.11,-7.61,-30.1,154087,"半导体"],["002157","正邦科技",2.8,2.19,-1.75,-3.44,22703,"养殖业"],["002158","汉钟精机",19.74,1.44,-8.01,-19.91,15693,"通用设备"],["002159","三特索道",13.34,5.45,3.17,0.75,6080,"旅游及景区"],["002160","常铝股份",3.33,-0.3,-9.02,-12.37,3159,"工业金属"],["002161","远 望 谷",4.92,1.44,-9.07,-21.82,6676,"其他电子Ⅱ"],["002162","悦心健康",3.55,1.14,-6.08,-14.04,3683,""],["002163","海南发展",6.64,0.15,-6.21,-9.29,11397,""],["002164","宁波东力",18.95,-0.42,15.1,53.53,114722,"通用设备"],["002165","红 宝 丽",5.51,1.29,-11.72,-18.64,10726,"化学制品"],["002166","莱茵生物",6.1,3.21,-6.15,-9.09,3201,""],["002167","东方锆业",12.85,-0.23,-5.38,-15.46,34950,"小金属"],["002169","智光电气",8.15,2.52,-11.03,-33.52,11056,"电网设备"],["002170","芭田股份",9.53,0.53,-6.66,-9.15,9084,"农化制品"],["002171","楚江新材",8.5,2.04,-4.17,-12.1,12891,"工业金属"],["002172","澳洋健康",6.5,9.98,49.77,28.21,121322,"医疗服务"],["002173","创新医疗",16.31,-5.28,-0.43,-4.9,50442,"医疗服务"],["002174","游族网络",11.19,9.17,-7.69,-15.71,36937,"游戏Ⅱ"],["002176","江特电机",7.29,-1.75,-6.53,-9.65,18861,"电机Ⅱ"],["002177","御银股份",5.08,3.89,-6.63,-5.94,8217,"一般零售"],["002178","延华智能",4.5,4.17,-15.73,-8.16,11463,"软件开发"],["002179","中航光电",34,2.6,4.87,2.19,59726,"军工电子Ⅱ"],["002180","奔图科技",15.5,2.18,-5.43,-3.61,6544,"计算机设备"],["002181","粤 传 媒",9.89,5.89,1.13,13.58,78587,"出版"],["002182","宝武镁业",9.91,1.02,-10.56,-9.66,7434,"小金属"],["002183","怡 亚 通",3.62,1.12,-10.62,-11.27,9416,"贸易Ⅱ"],["002184","海得控制",9.61,2.45,-15.48,-2.04,9298,"自动化设备"],["002185","华天科技",15.02,0.13,0.6,-11.65,183352,"半导体"],["002186","全 聚 德",9.13,2.13,-1.3,-2.04,4448,"酒店餐饮"],["002187","广百股份",5.8,10.06,7.81,7.41,25637,"一般零售"],["002188","中天服务",4.74,-0.42,-9.2,-14.9,5235,"房地产服务"],["002189","中光学",16.08,1.01,-10.72,-15.01,2652,"军工电子Ⅱ"],["002190","成飞集成",20.87,0.58,-7.08,-9.46,4958,""],["002191","劲嘉股份",3.13,0.97,1.3,-10.6,2844,"包装印刷"],["002192","融捷股份",44.54,0.09,-1.83,-20.63,32765,"能源金属"],["002194","武汉凡谷",8.82,1.73,-5.77,-11.8,8104,"通信设备"],["002195","岩山科技",5.43,3.82,-10.41,-7.82,48426,"IT服务Ⅱ"],["002196","方正电机",9.16,-3.78,-8.85,-10.62,37681,"电机Ⅱ"],["002197","证通电子",5.41,3.24,-8.31,-15.2,7379,"计算机设备"],["002199","东晶电子",9.34,0,-9.23,-18.5,2036,"元件"],["002200","交投生态",5.75,1.59,-7.13,-14.22,2666,"基础建设"],["002201","九鼎新材",7.9,3.67,2.2,-15.43,23156,"玻璃玻纤"],["002202","金风科技",14.33,-0.42,-1.44,-16.83,76630,"风电设备"],["002203","海亮股份",14.33,1.99,-0.56,-16.08,23776,"工业金属"],["002204","大连重工",4.83,1.05,-2.23,-7.29,6543,"专用设备"],["002205","国统股份",10,2.46,-3.67,-13.97,9037,"水泥"],["002206","海 利 得",4.89,1.66,-1.01,1.03,2421,""],["002208","合肥城建",7.62,0.66,-8.2,-21.47,9996,"房地产开发"],["002209","达 意 隆",11.59,-0.94,-5.62,-12.4,5657,"专用设备"],["002210","飞马国际",1.86,1.09,-6.06,-10.14,5138,"环境治理"],["002212","天融信",5.67,2.53,-21.39,-22.25,29011,"软件开发"],["002213","大为股份",20.55,1.13,-7.55,-25.91,9481,"半导体"],["002214","大立科技",16.33,-2.1,-3.66,-6.95,7171,"军工电子Ⅱ"],["002215","诺 普 信",8.35,0.24,0.12,-10.5,7154,"农化制品"],["002216","三全食品",11.64,1.57,1.57,1.48,6668,"食品加工"],["002218","拓日新能",3.31,1.53,-4.87,-9.78,6063,""],["002219","新里程",1.92,1.59,0,-7.25,6104,"医疗服务"],["002221","东华能源",5.16,2.18,-5.32,-7.69,5233,"炼化及贸易"],["002222","福晶科技",44.63,1.85,-4.78,-27.67,62533,"光学光电子"],["002223","鱼跃医疗",28.1,1.19,-1.44,6.72,30929,"医疗器械"],["002224","三 力 士",3.36,1.2,-5.88,-8.94,2327,""],["002225","濮耐股份",3.07,0.99,-5.83,-8.9,2727,"装修建材"],["002226","江南化工",5.06,3.48,-0.59,3.7,8790,"化学制品"],["002228","合兴包装",2.85,0.71,-10.66,-11.76,5170,"包装印刷"],["002229","鸿博股份",8.82,1.73,-8.5,-13.94,9686,""],["002230","科大讯飞",37.19,2.62,-4.1,-0.11,62055,"软件开发"],["002232","启明信息",13.09,2.67,-8.01,-19.53,5604,""],["002233","塔牌集团",7.56,0.4,-1.82,13.34,7385,"水泥"],["002234","民和股份",6.54,0.77,-10.04,-16.26,2270,"养殖业"],["002235","安妮股份",6.6,1.38,-7.82,-13.95,8161,"造纸"],["002236","大华股份",14.24,1.28,-3.2,-6.57,22549,"计算机设备"],["002237","恒邦股份",10.8,-0.55,-5.1,-11.85,14705,"贵金属"],["002238","天威视讯",6.5,8.15,-2.55,-14.49,13186,"电视广播Ⅱ"],["002239","奥特佳",2.36,2.61,-2.07,-2.48,8265,"汽车零部件"],["002240","盛新锂能",18.48,0.22,-7.51,-24.39,27847,"能源金属"],["002241","歌尔股份",22.49,1.67,-4.38,-2.85,117393,"消费电子"],["002242","九阳股份",23.09,4.29,7.34,123.62,169166,"小家电"],["002243","力合科创",6.75,3.05,-3.99,-1.03,6977,"化妆品"],["002244","滨江集团",9.17,-2.86,-5.46,6.63,25343,"房地产开发"],["002245","蔚蓝锂芯",10.53,0.77,-8.36,-35.22,53784,"电池"],["002246","北化股份",20.26,2.53,-2.08,-18.61,28475,"化学制品"],["002247","聚力文化",2.03,0.5,-10.57,-17.81,4255,"装修建材"],["002248","华东数控",8.3,1.1,-3.26,-10.55,8502,"通用设备"],["002249","大洋电机",7.37,0,6.8,16.77,127235,"电机Ⅱ"],["002250","联化科技",13.32,0,-1.48,-5.06,9004,"农化制品"],["002251","步步高",3.31,2.8,-1.49,-1.49,13544,"一般零售"],["002252","上海莱士",4.78,1.06,-1.85,-5.91,15022,"生物制品"],["002253","川大智胜",7.54,-0.66,-10.45,-11.08,3719,"软件开发"],["002254","泰和新材",9.25,1.31,-4.14,-20.38,8785,"化学纤维"],["002255","海陆重工",6.69,1.06,-4.84,-7.47,3337,""],["002256","兆新股份",2.57,1.18,-6.91,-17.95,5089,"电力"],["002258","利尔化学",14.58,4.89,6.74,4.59,23175,"农化制品"],["002259","升达林业",3.87,0.78,-3.73,-19.54,4270,"燃气Ⅱ"],["002261","拓维信息",20.87,3.68,-5.9,-13.36,44008,"软件开发"],["002262","恩华药业",21.78,0.79,-2.9,1.11,12575,"化学制药"],["002263","大东南",2.91,0.34,-3.96,-5.83,5891,""],["002264","新 华 都",6.16,4.58,-4.79,-19.37,12708,""],["002265","建设工业",20.48,-0.97,1.04,8.02,38174,"汽车零部件"],["002266","浙富控股",3.76,0,-6.72,-17.22,19575,"环境治理"],["002267","陕天然气",7.03,-0.14,-0.14,-1.68,3123,""],["002268","电科网安",13.32,4.23,-12.2,-10.31,14547,"计算机设备"],["002269","美邦服饰",1.25,1.63,-3.1,-8.09,3558,""],["002270","华明装备",18.74,1.96,-3.9,11.81,24466,"电网设备"],["002271","东方雨虹",10.45,3.77,-3.78,3.16,49582,"装修建材"],["002272","川润股份",11.07,-0.45,-7.21,-23.23,11452,""],["002273","水晶光电",22.1,1.84,-0.14,-7.34,72938,"光学光电子"],["002274","华昌化工",4.58,0.44,-15.19,-21.17,4997,"化学原料"],["002275","桂林三金",16.48,10.01,34.53,36.54,16453,"中药Ⅱ"],["002276","万马股份",9.4,0.86,-5.15,-3.39,9826,"电网设备"],["002277","友阿股份",5.36,0.56,8.72,5.72,17115,"一般零售"],["002278","神开股份",6.77,-0.73,-14.3,-14.2,4123,"专用设备"],["002279","久其软件",5.68,3.46,-16.62,-12.36,10775,""],["002281","光迅科技",101.8,-0.78,-16.89,-37.83,224738,"通信设备"],["002282","博深股份",5.44,0.93,-6.7,-10.4,1718,"通用设备"],["002283","天润工业",7.09,2.16,0.57,-7.8,15030,""],["002284","亚太股份",9.16,2,4.32,-0.54,16966,"汽车零部件"],["002285","世联行",2.28,0,-9.52,-30.06,9962,"房地产服务"],["002286","保龄宝",7.93,5.17,-4,-4.23,6472,"农产品加工"],["002287","奇正藏药",19.01,1.39,-1.3,-1.56,2663,"中药Ⅱ"],["002289","宇顺电子",31.71,-0.84,1.81,-6.85,13275,"光学光电子"],["002290","禾盛新材",41.16,3.18,-18.2,-40.85,27675,"家电零部件Ⅱ"],["002291","遥望科技",5.3,8.83,-7.84,-1.31,31702,"广告营销"],["002292","奥飞娱乐",8.71,9.97,-7.04,1.87,66962,"文娱用品"],["002293","罗莱生活",12.27,1.07,6.23,15.1,9139,"服装家纺"],["002294","信立泰",30.76,2.91,0.36,2.98,34731,"化学制药"],["002295","精艺股份",7.42,-0.13,-11.88,-23.11,3397,"工业金属"],["002296","辉煌科技",8.69,3.58,-2.03,-10.87,5329,"通信设备"],["002297","博云新材",14.26,-1.66,-7.7,-29.98,45100,"航空装备Ⅱ"],["002298","中电鑫龙",7.23,0.7,-2.29,-15.91,8448,"电网设备"],["002299","圣农发展",16.67,2.84,0.66,5.76,16051,"养殖业"],["002300","太阳电缆",7.84,3.7,11.84,0.13,35667,"电网设备"],["002301","齐心集团",6.72,2.6,-3.17,-20.64,9060,"文娱用品"],["002302","西部建设",4.34,0.7,-4.41,-5.86,1690,"水泥"],["002303","美盈森",4.24,5.21,-13.09,-29.52,24537,""],["002304","洋河股份",37.86,2.21,-0.97,2.24,52379,"白酒Ⅱ"],["002307","北新路桥",3.21,-0.62,0,11.46,20758,"基础建设"],["002309","中利集团",2.36,0.43,-7.06,-14.13,10700,""],["002310","东方新能",2,0,-2.91,-12.28,8083,"电力"],["002311","海大集团",48.51,2.67,15.06,17.42,46212,"饲料"],["002312","川发龙蟒",6.54,1.87,-13.03,-18.86,7106,"农化制品"],["002313","日海智能",7.65,3.94,-14.73,-11.47,9767,"通信设备"],["002314","南山控股",2.02,-0.49,-6.51,-11.45,2311,""],["002315","焦点科技",28.03,7.11,-0.57,16.11,43813,"互联网电商"],["002316","亚联发展",3.91,1.03,-7.36,-10.55,5481,"综合Ⅱ"],["002317","众生药业",23.22,5.45,-12.47,0.56,47776,"中药Ⅱ"],["002318","久立特材",16.18,2.53,-11.1,-10.51,11868,"特钢Ⅱ"],["002319","乐通股份",8.56,1.9,-10.93,-14.23,4963,"化学制品"],["002320","海峡股份",5.47,2.05,-5.35,-13.56,6200,"航运港口"],["002321","华英农业",1.72,1.18,-3.93,-19.34,5110,"养殖业"],["002322","理工能科",13.06,4.06,-3.97,8.66,15069,""],["002324","普利特",7.95,-1.12,-2.81,-8.3,25111,"塑料"],["002326","永太科技",14.11,0.93,-3.75,-11.76,14094,"化学制品"],["002327","富安娜",5.42,0.93,-2.69,-10.4,2211,"服装家纺"],["002328","新朋股份",6.14,1.49,-9.31,-25.67,9360,"汽车零部件"],["002329","皇氏集团",3.61,4.34,-2.69,2.26,9621,"饮料乳品"],["002330","得利斯",3.69,0,-4.4,-10,2537,"食品加工"],["002331","皖通科技",6.65,3.26,-9.78,-1.48,4945,"IT服务Ⅱ"],["002332","仙琚制药",8.92,0.34,-1.76,3.01,9791,"化学制药"],["002333","罗普斯金",4.78,0.63,-1.44,-14.16,2407,"装修建材"],["002334","英威腾",6.02,0.84,-5.93,-5.19,4431,"自动化设备"],["002335","科华数据",23.46,2.89,-8.93,-22.8,24878,"其他电源设备Ⅱ"],["002337","赛象科技",4.54,-4.22,-4.62,-3.4,14766,"专用设备"],["002338","奥普光电",35.28,0.77,-6.86,-19.19,12830,"军工电子Ⅱ"],["002339","积成电子",6.16,1.15,-10.45,-12.23,4431,"电网设备"],["002340","格林美",5.51,1.85,-5.81,-7.55,27378,"电池"],["002342","巨力索具",6.71,-0.59,-0.59,-22.81,32506,"通用设备"],["002343","慈文传媒",7.7,-4.58,-21.73,37.21,93416,"影视院线"],["002344","海宁皮城",3.77,1.07,-2.33,-4.56,3473,"一般零售"],["002345","潮宏基",7.92,0.89,3.26,-4.7,12788,"饰品"],["002346","柘中股份",13.43,-0.07,-11.7,-25.26,4968,"电网设备"],["002347","泰尔股份",6.39,-0.31,-1.08,-0.47,31642,"通用设备"],["002348","高乐股份",7,-4.24,-14.9,-33.56,16023,""],["002349","精华制药",6.89,0.73,-5.09,-20.51,9152,""],["002350","北京科锐",10.73,-3.51,-14.39,-20.19,6907,"电网设备"],["002351","漫步者",11.36,3.93,2.06,15.2,13690,"消费电子"],["002352","顺丰控股",33.22,1.22,2.69,9.07,72448,"物流"],["002353","杰瑞股份",89.1,0.79,-2.24,-19.28,111912,"专用设备"],["002354","天娱数科",7.62,1.33,-6.75,6.29,182447,"广告营销"],["002355","兴民智通",4.15,2.47,-10.56,-9.78,5815,"汽车零部件"],["002356","鹏飞绿能",2.28,0.88,-6.56,-12.98,4235,""],["002357","富临运业",9.4,0,-14.39,-17.33,3546,"铁路公路"],["002358","森源电气",4.82,1.05,-1.83,-5.3,3214,"电网设备"],["002361","神剑股份",9.6,-0.52,7.64,-5.52,81052,"塑料"],["002362","汉王科技",16.97,9.98,-2.3,7.07,19248,"软件开发"],["002363","隆基机械",6.17,-3.29,-10.97,-9.93,8436,"汽车零部件"],["002364","中恒电气",23.41,2.99,-11.54,-28.27,31593,"其他电源设备Ⅱ"],["002365","永安药业",12.46,1.88,9.6,-5.54,51399,"化学制药"],["002366","融发核电",5.18,1.17,-3.72,-5.47,7237,"其他电源设备Ⅱ"],["002367","康力电梯",4.81,0.63,-5.31,-16.35,2500,"专用设备"],["002368","太极股份",13.14,7.62,-11.04,4.29,35649,"IT服务Ⅱ"],["002369","卓翼科技",4.95,1.43,-8.67,-10.16,4190,"消费电子"],["002370","亚太药业",4.3,-0.46,-7.92,-15.52,3306,"化学制药"],["002371","北方华创",492.01,2.77,-4.96,-22.49,327647,"半导体"],["002372","伟星新材",8.46,0.24,0.12,4.57,8985,"装修建材"],["002373","千方科技",7.8,2.5,-2.98,7.58,14043,"IT服务Ⅱ"],["002374","中锐股份",2.9,1.05,-5.54,-11.31,3769,"包装印刷"],["002375","亚厦股份",3.38,0.6,-6.89,-10.34,1990,""],["002376","新北洋",7.4,-2.25,-2.76,10.79,57910,"计算机设备"],["002377","国创高新",2.33,-1.27,-9.69,-19.38,5550,"炼化及贸易"],["002378","章源钨业",16.73,3.34,-6.22,-21.63,28156,"小金属"],["002379","宏桥控股",14.19,-1.18,1.87,-10.02,25253,"工业金属"],["002380","科远智慧",27.06,1.58,-7.21,1.54,15164,"IT服务Ⅱ"],["002381","双箭股份",5.44,2.06,2.65,-2.34,3876,"橡胶"],["002382","蓝帆医疗",5.45,0.74,-5.39,-10.67,5179,"医疗器械"],["002383","合众思壮",6.44,0.16,-10.82,-20.62,4129,"军工电子Ⅱ"],["002384","东山精密",92.64,7.65,-11.86,-44.78,877371,"元件"],["002385","大北农",2.91,2.11,-3.64,-4.9,7914,"饲料"],["002386","天原股份",4.98,0.61,-7.09,-13.39,2901,"化学原料"],["002387","维信诺",5.64,2.92,-9.63,-15.97,4532,"光学光电子"],["002388","新亚制程",5.14,3.42,-22.79,-17.07,24060,""],["002389","航天彩虹",16.24,0.93,-10.42,-10.12,13946,"航空装备Ⅱ"],["002390","信邦制药",3.1,0.98,9.96,6.19,11657,"医药商业"],["002391","长青股份",4.63,0,-4.34,-8.68,2132,"农化制品"],["002392","北京利尔",6.11,-0.81,-9.33,-18.18,5366,""],["002393","力生制药",12.43,-0.8,-5.11,-10.25,1652,"化学制药"],["002394","联发股份",9.01,-0.44,-10.88,-12.35,8835,"纺织制造"],["002395","双象股份",10.52,1.74,-10.47,-24.75,2774,"塑料"],["002396","星网锐捷",21.95,1.53,-11.42,-33.43,56083,"通信设备"],["002397","梦洁股份",3.03,0,-9.28,-15.13,3905,"服装家纺"],["002398","垒知集团",3.66,-1.08,-9.63,-14.08,3891,"水泥"],["002399","海普瑞",9.21,-0.11,-1.5,-4.66,2044,"化学制药"],["002400","省广集团",5.87,5.58,-10.37,-6.07,31173,"广告营销"],["002401","中远海科",11.78,3.33,-5.68,-1.75,5367,"IT服务Ⅱ"],["002402","和而泰",15.29,1.39,-11.26,-14.15,26509,"家电零部件Ⅱ"],["002403","爱仕达",10.13,-1.07,-7.65,-3.15,15794,"小家电"],["002404","嘉欣丝绸",5.39,0.75,-3.58,-7.24,2762,"服装家纺"],["002405","四维图新",6.05,3.07,-5.92,2.55,19125,"软件开发"],["002406","远东传动",6.04,1.17,-3.51,-5.77,5520,"汽车零部件"],["002407","多氟多",21.92,1.48,-5.92,-26.29,71466,"化学制品"],["002408","齐翔腾达",4.33,1.41,-2.48,-17.4,5884,"炼化及贸易"],["002409","雅克科技",78.8,1.78,-12.32,-36.67,87786,"半导体"],["002410","广联达",8.54,3.39,-4.59,2.65,18139,"软件开发"],["002412","汉森制药",7.65,2.27,1.87,-13.57,11401,"中药Ⅱ"],["002413","雷科防务",7.08,-0.14,-4.19,-22.77,26009,"军工电子Ⅱ"],["002414","高德红外",9.96,1.22,-6.92,-12.4,29809,"军工电子Ⅱ"],["002415","海康威视",35.14,1.71,0.31,9.14,128304,"计算机设备"],["002416","爱施德",7.57,3.27,-6.2,-13.98,10106,"专业连锁Ⅱ"],["002418","康盛股份",3.53,2.02,-6.37,-17.52,19252,"家电零部件Ⅱ"],["002419","天虹股份",4.55,2.02,-6.2,-0.44,10162,"一般零售"],["002420","毅昌科技",5.91,-0.67,-4.98,-1.83,8523,"综合Ⅱ"],["002421","达实智能",2.88,-5.57,-16.08,-8.31,50025,""],["002422","科伦药业",39.43,-1.79,-10.85,2.57,38432,"化学制药"],["002423","中粮资本",9.1,4.48,0.55,0.44,20800,"多元金融"],["002425","凯撒文化",3.04,6.29,-8.16,0.33,17955,""],["002426","胜利精密",2.05,0.99,-10.09,-23.22,8501,""],["002427","尤夫股份",4.18,0,-3.91,-6.7,2167,"化学纤维"],["002428","云南锗业",71.96,3.69,-6.48,-18.1,303143,"小金属"],["002429","兆驰股份",6.26,3.99,-6.28,-21.92,30372,"黑色家电"],["002430","杭氧股份",26.03,0.31,9.92,8.86,29198,"化学制品"],["002432","九安医疗",55.79,-0.8,5.31,-5.8,161049,"医疗器械"],["002434","万里扬",6.33,0.48,4.29,2.27,34613,""],["002436","兴森科技",28.02,-3.08,-13.03,-31.84,175964,"元件"],["002437","誉衡药业",2.93,1.03,-2.66,-15.07,25946,"化学制药"],["002438","江苏神通",12.08,1.09,-6.84,-13.06,3689,"通用设备"],["002439","启明星辰",14.23,5.64,-5.83,-0.91,50299,"软件开发"],["002440","闰土股份",10.27,1.48,-0.77,-22.2,22846,"化学制品"],["002441","众业达",7.82,0.51,-4.63,-3.93,5752,"电网设备"],["002442","龙星科技",4.41,0.23,-9.47,-15.87,3447,"橡胶"],["002443","金洲管道",9.38,1.3,-9.37,-24.48,11419,"特钢Ⅱ"],["002444","巨星科技",26.54,3.15,1.65,-0.68,20253,"通用设备"],["002445","中南文化",3.08,1.99,-0.64,0.32,8546,"通用设备"],["002446","盛路通信",6.66,0.76,-7.37,-14.06,9704,"军工电子Ⅱ"],["002448","中原内配",10.11,0.1,-2.79,-5.96,10142,"汽车零部件"],["002449","国星光电",5.73,1.42,-9.34,-11.44,2694,"光学光电子"],["002451","摩恩电气",6.54,-0.15,-8.01,-12.2,2512,"电网设备"],["002452","长高电气",9.34,2.3,-1.68,-16.67,10373,""],["002453","华软科技",3.94,0.51,-6.62,-14.13,3967,"化学制品"],["002454","松芝股份",4.44,0,-4.09,-12.92,3417,"汽车零部件"],["002455","百川股份",5.64,0.36,-7.53,-15.04,8725,"化学制品"],["002456","欧菲光",5.29,2.12,-16.8,-18.59,30097,"光学光电子"],["002457","青龙管业",9.68,1.26,-9.03,-11.04,5230,"装修建材"],["002458","益生股份",7.03,0.57,-7.62,-13.42,11409,"养殖业"],["002459","晶澳科技",6.63,3.11,-2.36,0.91,24527,"光伏设备"],["002460","赣锋锂业",35.17,0.6,-5.18,-16.06,77239,"能源金属"],["002461","珠江啤酒",8.4,1.94,1.69,1.33,5789,"非白酒"],["002462","嘉事堂",10.49,-2.15,-11.32,-14.22,4207,"医药商业"],["002463","沪电股份",85.6,-1.99,-13.43,-26.95,391712,"元件"],["002465","海格通信",9.69,0.73,-1.53,-3.2,40957,"军工电子Ⅱ"],["002466","天齐锂业",34.46,-0.12,-6.66,-12.59,69675,"能源金属"],["002467","二六三",4.4,2.09,-4.76,-11.82,11125,"通信服务"],["002468","申通快递",14.35,1.7,-2.32,-1.85,15762,"物流"],["002469","三维化学",5.45,0.55,-4.56,-9.18,4347,"化学原料"],["002470","金正大",1.67,0.6,-6.7,-14.36,7901,""],["002471","中超控股",4.6,-1.71,-0.65,-12.55,17413,"电网设备"],["002472","双环传动",42.11,2.18,2.59,8.77,122413,"汽车零部件"],["002474","榕基软件",5.43,4.22,-22.54,-15.02,18528,"IT服务Ⅱ"],["002475","立讯精密",45.55,-0.11,-8.51,-8.51,221562,"消费电子"],["002476","新叶股份",4.17,-1.65,-6.29,-14.37,2839,"炼化及贸易"],["002478","常宝股份",5.18,-0.38,-4.07,-19.03,2665,""],["002479","富春环保",5.42,-0.37,-3.55,-6.38,8299,""],["002480","新筑股份",5.31,1.14,-5.85,-6.02,2241,"电力"],["002481","双塔食品",4.41,4.01,2.56,3.76,8275,"农产品加工"],["002482","广田集团",1.16,1.75,-5.69,-12.78,3031,"装修装饰Ⅱ"],["002483","润邦股份",5.44,0.55,-2.85,-7,4900,""],["002484","江海股份",33.04,2.32,-8.2,-36.68,87431,"元件"],["002486","嘉麟杰",2.33,3.56,-3.72,-13.06,7101,""],["002487","大金重工",30.2,-1.56,-3.7,-27.04,75673,"风电设备"],["002488","金固股份",6,-0.17,-13.79,-16.55,11847,"汽车零部件"],["002489","浙江永强",2.44,1.67,-7.92,-16.44,3794,""],["002490","山东墨龙",6.48,-2.26,-15.86,-7.04,13005,"专用设备"],["002491","通鼎互联",13.72,1.7,-11.78,-35.99,76876,"通信设备"],["002492","恒基达鑫",4.77,-0.83,-10.67,-25,3766,"物流"],["002493","荣盛石化",11.87,-0.67,1.28,-13.37,22477,"炼化及贸易"],["002494","华斯股份",4.11,0.24,-7.42,-14.88,3719,"服装家纺"],["002495","佳隆股份",2.1,0,-7.08,-13.22,4768,"调味发酵品Ⅱ"],["002496","辉丰股份",1.77,0,-8.81,-15.79,2980,"农化制品"],["002497","雅化集团",12.6,1.04,-5.41,-18.46,25374,"化学制品"],["002498","汉缆股份",5.25,0.96,-7.73,-13.93,11473,"电网设备"],["002500","山西证券",5.04,4.35,-0.59,0,15423,"证券Ⅱ"],["002506","协鑫集成",2.18,2.35,-5.63,-5.63,31637,"光伏设备"],["002507","涪陵榨菜",11.64,1.39,2.83,4.96,16968,"调味发酵品Ⅱ"],["002508","老板电器",15.92,3.85,-1.61,-0.87,7302,"厨卫电器"],["002510","天汽模",6.05,1.17,6.14,7.84,20189,""],["002511","中顺洁柔",7.57,0.4,10.36,10.2,15311,"个护用品"],["002513","蓝丰生化",4.17,0.24,-13.33,-21.8,3312,"农化制品"],["002515","金字火腿",5.56,-0.18,-9.02,-21.61,12414,"食品加工"],["002516","旷达科技",5.22,0.77,-6.96,-6.8,6991,"汽车零部件"],["002517","恺英网络",15.89,5.79,1.86,1.15,82208,"游戏Ⅱ"],["002518","科士达",26.17,2.39,-4.84,-22.83,17846,"其他电源设备Ⅱ"],["002519","银河电子",4.93,0.2,-4.82,-12.87,9412,""],["002520","日发精机",6.1,-1.61,1.33,-4.99,29475,"通用设备"],["002521","齐峰新材",5.18,1.37,-6.17,-15.66,2066,"造纸"],["002522","浙江众成",4.56,0.88,-4.6,-13.14,6126,"塑料"],["002523","天桥起重",3.29,0,-0.3,-2.94,4937,""],["002524","光正眼科",3.56,-0.28,-6.79,-11.41,4032,"医疗服务"],["002526","山东矿机",2.81,-4.75,2.94,9.38,27332,"专用设备"],["002527","新时达",10.03,1.11,-8.14,-4.01,12415,"专用设备"],["002529","海源复材",5.45,0,-12.66,-17.55,2429,"专用设备"],["002530","金财互联",6.81,4.77,-6.19,-1.73,10828,"通用设备"],["002531","天顺风能",7.08,0.57,8.94,-9.13,35393,"风电设备"],["002532","天山铝业",11.92,-0.08,5.31,1.36,52082,"工业金属"],["002533","金杯电工",10.27,3.74,-1.53,-4.11,6548,""],["002534","西子洁能",13.2,-2.29,-7.43,-20.96,14155,"其他电源设备Ⅱ"],["002535","林州重机",2.45,1.66,-26.43,1.24,14255,"专用设备"],["002536","飞龙股份",29.81,-5.37,-21.42,-35.87,108405,"汽车零部件"],["002537","海联金汇",5.63,4.65,-3.44,0.9,10980,"汽车零部件"],["002539","云图控股",11.09,3.07,-2.12,-5.69,13795,"农化制品"],["002540","亚太科技",4.66,-0.21,-3.32,-4.31,2774,""],["002541","鸿路钢构",19.77,2.38,-4.45,8.21,17830,"专业工程"],["002543","万和电气",6.53,1.56,-13.15,-11.26,3700,"厨卫电器"],["002544","普天科技",14.65,2.38,-2.27,-3.93,15158,"通信服务"],["002545","东方铁塔",11.33,-0.35,-9.14,-17.42,20158,"农化制品"],["002546","新联电子",5.52,1.1,-13.21,-23.97,3941,"电网设备"],["002548","金新农",3.38,0.6,-6.89,-12.44,4588,"饲料"],["002549","凯美特气",10.54,0.76,-9.83,-15.94,10582,""],["002550","千红制药",6.09,0.66,-1.77,-4.09,7920,""],["002551","尚荣医疗",2.93,0,-7.57,-12.8,3109,"医疗器械"],["002552","宝鼎科技",32.97,0.7,-6.04,-28.91,52787,"元件"],["002553","南方精工",15.6,3.52,0.26,-9.92,20714,"汽车零部件"],["002554","惠博普",2.5,0,-4.94,-7.75,1979,"油服工程"],["002555","三七互娱",15.47,6.91,-6.81,-9.33,83636,"游戏Ⅱ"],["002556","辉隆股份",4.24,1.92,-10.74,-16.21,4121,"农业综合Ⅱ"],["002557","洽洽食品",19.36,3.25,3.37,4.93,15823,"休闲食品"],["002558","巨人网络",20.68,10,-0.96,-6.76,132696,"游戏Ⅱ"],["002559","亚威股份",7.64,-0.13,-6.03,-11.98,7219,"通用设备"],["002560","通达股份",5.35,0.56,-5.96,-17.54,5924,"电网设备"],["002561","徐家汇",6.96,2.5,-8.18,-4.4,8640,""],["002562","兄弟科技",4.1,-0.24,-7.85,-14.2,3667,"化学制品"],["002563","森马服饰",5.76,2.49,4.92,6.47,12214,"服装家纺"],["002564","天沃科技",4.04,0.5,-5.83,-20.78,3750,"专用设备"],["002565","顺灏股份",8.12,-0.73,7.28,-4.92,69168,""],["002566","益盛药业",5.94,-0.34,-9.47,-15.41,2624,""],["002567","唐人神",3.48,0.87,-3.06,-3.86,4316,"饲料"],["002568","百润股份",17.63,2.68,0.74,-8.91,20155,"非白酒"],["002570","贝因美",4.35,3.82,-0.46,-0.23,8750,""],["002571","德力股份",9.5,-1.66,-2.26,-12.2,2314,"家居用品"],["002572","索菲亚",7.54,1.07,1.75,1.62,5770,"家居用品"],["002573","清新环境",2.83,1.07,-3.41,-8.12,2599,"环境治理"],["002574","明牌珠宝",4.19,0.24,-11.04,-15.18,2108,"饰品"],["002575","群兴玩具",4.59,2.46,-7.27,-8.02,5908,"综合Ⅱ"],["002576","通达动力",13.75,-0.36,-7.97,-5.37,6164,"电机Ⅱ"],["002577","雷柏科技",18.33,2.46,-7.38,-14.43,7992,"计算机设备"],["002578","闽发铝业",3.42,9.97,-5,-16.99,13840,"工业金属"],["002579","中京电子",11.94,2.4,-7.65,-30.92,52504,"元件"],["002580","圣阳股份",17.18,-1.77,5.94,-5.93,72975,"电池"],["002582","好想你",10,0.7,9.06,7.3,58238,"休闲食品"],["002583","海能达",7.8,1.56,-1.64,-7.8,13455,""],["002584","西陇科学",7.04,0.43,-4.86,-17.85,10909,"电子化学品Ⅱ"],["002585","双星新材",8.24,3.39,-9.66,-21.32,40374,"塑料"],["002586","围海股份",2.95,-1.34,-8.1,-19.18,1761,"基础建设"],["002587","奥拓电子",5.23,4.81,-8.74,0.58,14834,"光学光电子"],["002588","史丹利",7.09,1.43,1.58,-3.67,3580,""],["002589","瑞康医药",2.78,2.21,-4.47,-14.46,9353,"医药商业"],["002590","万安科技",9.29,1.42,-2.72,-1.69,9057,"汽车零部件"],["002591","恒大高新",5.14,1.58,-10.31,-19.09,5724,"化学制品"],["002593","日上集团",3.99,-1.24,-9.73,-13.07,5798,"专业工程"],["002594","比亚迪",84.35,3.31,2.37,1.2,230728,"乘用车"],["002595","豪迈科技",41.21,2.51,7.13,7.71,27692,"专用设备"],["002596","海南瑞泽",2.87,-1.03,-12.77,-10.87,4058,"水泥"],["002597","金禾实业",19.75,4.44,-4.13,-5.69,9878,"化学制品"],["002599","盛通股份",5.46,1.87,-7.6,-0.73,7651,"包装印刷"],["002600","领益智造",11.34,0.8,-2.24,-5.66,59035,"消费电子"],["002601","龙佰集团",14.74,0.61,1.38,-0.07,20632,"化学原料"],["002602","世纪华通",12.3,6.77,5.05,-11.46,125402,"游戏Ⅱ"],["002603","以岭药业",15.74,1.68,-0.76,3.89,21484,"中药Ⅱ"],["002605","姚记科技",17.35,6.83,-4.04,6.52,17332,""],["002606","大连电瓷",11.85,4.04,-4.96,0.25,13347,"电网设备"],["002607","中公教育",1.65,2.48,-6.74,-9.29,16609,"教育"],["002608","江苏国信",7.41,1.51,5.26,2.78,13475,"电力"],["002609","捷顺科技",7.32,2.38,-8.27,-7.34,3686,"IT服务Ⅱ"],["002611","东方精工",12.86,0.31,-6.74,-12.51,24677,"专用设备"],["002612","朗姿股份",17.45,1.69,0.75,2.71,11261,""],["002613","北玻股份",3.12,0.32,-2.19,-5.17,4598,"玻璃玻纤"],["002614","奥佳华",7.06,0.28,-10.98,-17.06,11867,"其他家电Ⅱ"],["002615","哈尔斯",5.45,0,-8.08,-14.02,3834,""],["002616","长青集团",4.81,3,3.88,1.05,5329,"电力"],["002617","露笑科技",5.59,2.01,-6.82,-17.04,18141,"电力"],["002622","皓宸医疗",2.14,2.88,-5.73,-16.08,6147,"医疗服务"],["002623","亚玛顿",19.28,9.98,12.95,2.66,16663,"光伏设备"],["002624","完美世界",10.51,6.05,3.65,12.27,80586,"游戏Ⅱ"],["002625","光启技术",18.88,1.02,-21.33,-15.8,118037,"航空装备Ⅱ"],["002626","金达威",17.49,-0.06,-5.2,9.18,12001,"食品加工"],["002627","三峡旅游",6.47,-0.31,2.86,-0.46,6841,"旅游及景区"],["002628","成都路桥",4.17,0.48,-7.13,-14.2,2736,"基础建设"],["002629","仁智股份",3.53,-0.28,-10.15,-17.87,4019,"油服工程"],["002631","德尔未来",7.94,-0.87,-17.43,-38.72,15794,""],["002632","道明光学",7.54,0.94,-7.15,-17.43,3521,"塑料"],["002633","申科股份",13.24,1.69,-2.22,-13.43,2737,""],["002635","安洁科技",12.8,1.83,0.39,-13.04,14766,"消费电子"],["002636","金安国纪",63.85,0.27,17.3,-19.53,419103,"元件"],["002637","赞宇科技",8.13,0.62,-7.3,-20.14,4262,"化学制品"],["002638","勤上股份",3.77,2.72,-6.68,-22.59,7033,""],["002639","雪人集团",13.25,-4.12,-2.65,-7.37,84199,"通用设备"],["002640","跨境通",3.14,3.63,-6.55,-20.71,25875,"互联网电商"],["002641","公元股份",3.37,0.9,-7.9,-9.87,1455,"装修建材"],["002642","荣联科技",6.6,3.45,-7.3,-4.07,6216,""],["002643","万润股份",11.46,3.24,0.88,-8.76,13802,"电子化学品Ⅱ"],["002644","佛慈制药",7.4,0.41,-3.9,-9.76,2185,"中药Ⅱ"],["002645","华宏科技",12.65,1.61,-6.58,-25.91,14973,"环保设备Ⅱ"],["002646","天佑德酒",6.89,4.55,0.15,-2.54,8167,"白酒Ⅱ"],["002647","仁东控股",7.12,1.71,-6.82,-38.23,12516,"多元金融"],["002648","卫星化学",24.86,-1.35,-1.11,-7.17,52058,"化学原料"],["002649","博彦科技",8.9,4.71,-7.4,-1.77,8785,"IT服务Ⅱ"],["002651","利君股份",7.32,-0.54,-7.7,-7.93,4120,""],["002652","扬子新材",3.7,-5.37,0.27,-17.04,20901,"装修建材"],["002653","海思科",57.54,4.96,-2.01,-5.25,30576,"化学制药"],["002654","万润科技",9.35,2.3,-8.6,-25.2,17489,"光学光电子"],["002655","共达电声",25.58,3.6,-11.11,-25.84,38107,"消费电子"],["002656","摩登大道",2.55,0,-4.85,-7.61,3502,"服装家纺"],["002657","中科金财",13.96,6,-6.69,-3.73,12393,"IT服务Ⅱ"],["002658","雪迪龙",6.6,0.15,-2.94,-9.22,1571,"环保设备Ⅱ"],["002659","凯文教育",4.09,3.81,-6.21,-12.45,4976,"教育"],["002660","茂硕电源",6.79,0.74,-7.74,-12.5,3175,"消费电子"],["002661","克明食品",6.73,-1.17,-5.34,-10.98,3441,"食品加工"],["002662","峰璟股份",2.8,0.36,-6.64,-9.35,3753,"汽车零部件"],["002663","普邦股份",1.51,0.67,-6.75,-11.11,3096,"基础建设"],["002664","信质集团",13.36,-0.89,-6.63,-6.83,8799,""],["002666","德联集团",3.58,-0.83,-9.37,-14.15,3186,"化学制品"],["002668","TCL智家",8.53,0.47,0,-2.51,6302,"白色家电"],["002669","康达新材",10.66,-0.19,-7.14,-27.78,7065,"化学制品"],["002670","国盛证券",10.03,6.03,-1.38,-9.16,21022,"证券Ⅱ"],["002671","龙泉股份",3.41,-1.45,-10.03,-15.17,2737,"水泥"],["002672","东江环保",3.25,0.31,-7.93,-11.44,1845,"环境治理"],["002673","西部证券",6.17,2.83,-3.44,-5.21,19757,"证券Ⅱ"],["002674","兴业科技",17.17,-0.41,-16.68,-11.9,10712,"纺织制造"],["002675","东诚药业",12.68,-0.7,-3.94,0.32,7182,"化学制药"],["002676","顺威股份",5.14,0.39,-0.77,-1.72,3874,"家电零部件Ⅱ"],["002677","浙江美大",5.71,0.88,-5.31,-7.61,1813,"厨卫电器"],["002678","珠江钢琴",4.01,2.04,-6.31,-7.6,2696,""],["002679","福建金森",9.64,0.52,-2.23,-18.72,11049,"林业Ⅱ"],["002681","奋达科技",4.15,0.73,-6.95,-6.11,13987,""],["002682","龙洲股份",4.25,-0.23,-7.21,-13.62,5183,"物流"],["002683","广东宏大",31.85,-0.84,5.04,17.74,30691,"化学制品"],["002685","华东重机",4.48,0.67,-7.8,-14.31,4342,""],["002686","亿利达",5.34,0.56,-8.25,-14.29,2872,"通用设备"],["002687","乔治白",6.07,0.33,-8.86,6.49,9273,"服装家纺"],["002688","金河生物",4.55,0,-6.19,-11.65,1970,"动物保健Ⅱ"],["002690","美亚光电",16.68,0.6,7.41,8.38,10497,"专用设备"],["002692","远程股份",3.69,-1.6,-13.41,-13.21,4760,"电网设备"],["002693","双成药业",7.61,-2.44,-14.4,-16.37,7991,"化学制药"],["002695","煌上煌",10.66,-1.2,-0.19,1.14,9890,""],["002696","百洋股份",11.16,0.36,-1.33,71.49,65702,"饲料"],["002697","红旗连锁",4.74,2.16,0.85,2.82,7344,"一般零售"],["002698","博实股份",10.37,-1.43,-7.74,-6.74,11143,"自动化设备"],["002700","万憬能源",5.21,-2.07,-12.01,-17.59,2824,"燃气Ⅱ"],["002701","奥瑞金",4.21,1.2,-2.77,-0.71,8876,"包装印刷"],["002702","海欣食品",5.39,3.06,-5.27,-0.92,31802,""],["002703","浙江世宝",13.52,-1.24,-6.57,-11.4,27918,"汽车零部件"],["002705","新宝股份",10.89,1.78,-3.21,-9.52,4201,"小家电"],["002706","良信股份",8.3,3.75,-2.47,-1.19,17774,"电网设备"],["002707","众信旅游",4.93,3.14,-0.2,-1.79,7183,""],["002708","光洋股份",20.4,7.26,29.78,19.4,250032,"汽车零部件"],["002709","天赐材料",25.96,-0.61,-5.5,-14.93,88488,"电池"],["002712","思美传媒",4.75,5.79,-6.5,-2.66,16288,"广告营销"],["002713","东易日盛",7.21,2.56,-8.15,-28.19,6301,""],["002714","牧原股份",41.52,2.77,0.05,-0.36,154047,"养殖业"],["002715","登云股份",11.06,0.55,-3.41,-15.05,3887,"汽车零部件"],["002716","湖南白银",6.81,-0.87,-9.32,-20.16,42505,"贵金属"],["002718","友邦吊顶",75.8,-3.04,-7.51,-5.23,9611,"装修建材"],["002721","金一文化",2.34,1.74,-4.1,-8.59,6729,"饰品"],["002722","物产金轮",12.3,0.74,-7.17,-6.82,3354,"专用设备"],["002723","小崧股份",6.16,3.36,-10.74,-16.44,5952,"照明设备Ⅱ"],["002724","海洋王",13.25,-9.99,11.34,89.29,15114,"照明设备Ⅱ"],["002725","跃岭股份",9.31,-0.75,-5.96,-13.07,3041,"汽车零部件"],["002727","一心堂",13.52,2.04,3.05,26.4,15693,""],["002728","特一药业",8.78,0.92,-1.01,-9.2,8913,"中药Ⅱ"],["002729","好利科技",12.36,-0.32,-3.06,-8.17,3521,"其他电子Ⅱ"],["002730","电光科技",14.93,0.54,-8,-28.74,7427,""],["002732","燕塘乳业",12.78,-0.16,-6.98,-9.1,1831,"饮料乳品"],["002733","雄韬股份",15.01,1.62,-6.01,-10.91,13136,"电池"],["002734","利民股份",11.27,0.45,-11.82,-39.27,10214,"农化制品"],["002735","王子新材",9.15,0.99,-8.79,-14.91,8044,"包装印刷"],["002736","国信证券",8.91,4.58,-8.43,-7.95,38699,"证券Ⅱ"],["002737","葵花药业",11.97,1.01,4.81,6.02,9350,"中药Ⅱ"],["002738","中矿资源",34.67,2.3,0.32,-14.64,57420,"能源金属"],["002739","儒意电影",8.6,4.24,1.18,5.01,37955,"影视院线"],["002741","光华科技",18.38,-1.24,3.03,-28.59,37613,"电子化学品Ⅱ"],["002742","冀衡医药",3.35,0,-6.69,-18.29,3312,"化学制药"],["002745","木林森",10.34,2.38,-1.89,-8.24,43682,"光学光电子"],["002746","仙坛股份",6.13,-0.97,1.66,-3,8426,"养殖业"],["002747","埃斯顿",28.65,-2.02,-6.37,0.67,192622,"自动化设备"],["002748","世龙实业",10.16,-0.88,-3.88,-14.85,5050,"化学原料"],["002749","国光股份",8.06,1.51,-3.7,-4.5,1203,"农化制品"],["002752","昇兴股份",5.14,0.39,-11.55,-14.78,3210,"包装印刷"],["002753","永东股份",5.74,-2.71,-11.28,-14.46,1913,"橡胶"],["002755","奥赛康",11.84,1.63,-3.66,-5.36,5783,"化学制药"],["002756","永兴材料",34.56,-1,-2.95,-7.99,29529,"能源金属"],["002757","南兴股份",15.2,3.05,-8.5,-19.13,14245,"专用设备"],["002758","浙农股份",7.39,0.14,-6.69,-12.85,3688,"综合Ⅱ"],["002760","凤形股份",15.97,-2.32,-9.99,-8.86,5135,"通用设备"],["002761","浙江建投",7,0.86,-4.11,-3.45,3775,"房屋建设Ⅱ"],["002762","金发拉比",8.16,3.03,-2.16,-16.31,3404,"服装家纺"],["002763","汇洁股份",7.19,1.99,4.35,-1.91,4134,"服装家纺"],["002765","蓝黛科技",6.41,-0.93,-5.6,-5.46,6615,"汽车零部件"],["002766","索菱股份",4.01,3.35,-3.38,0.25,6646,"汽车零部件"],["002767","先锋电子",14.32,0.28,-11.42,-21.46,3005,"通用设备"],["002768","国恩股份",52.54,0.38,-2.92,-25.18,16957,"塑料"],["002769","普路通",5.63,0.18,-7.4,-14.83,3897,"物流"],["002771","真视通",10.32,1.38,-13.7,-22.33,5363,"IT服务Ⅱ"],["002772","众兴菌业",7.66,1.19,-9.99,-24.23,5988,"种植业"],["002773","康弘药业",19.4,3.19,-2.27,-8.1,8136,"生物制品"],["002774","快意电梯",14.54,8.1,-6.19,-12.56,13031,"专用设备"],["002775","文科股份",2.73,-2.15,-11.9,-17.47,3141,""],["002777","久远银海",11.85,5.15,-13.82,-4.97,11757,"IT服务Ⅱ"],["002778","中晟高科",13.22,0.3,-7.68,-15.74,2525,"环境治理"],["002779","中坚科技",81.34,-1.12,-3.74,6.45,28997,"专用设备"],["002780","三夫户外",12.91,-0.54,-9.15,-13.01,7972,"服装家纺"],["002782","可立克",11.92,1.88,-2.93,-15.56,6499,"其他电子Ⅱ"],["002783","凯龙股份",7.38,2.64,-4.27,-7.73,3618,"化学制品"],["002785","万里石",27.49,1.74,-2.77,-25.75,11160,"装修建材"],["002786","银宝山新",6.14,0.66,-13.52,-19.1,3735,"专用设备"],["002787","华源控股",16.62,0.12,-12.74,-33.73,12376,"包装印刷"],["002788","鹭燕医药",9.48,0.96,-4.34,-11.32,5019,"医药商业"],["002790","瑞尔特",5.68,1.43,-4.7,-11.25,3021,"家居用品"],["002791","坚朗五金",13.58,1.34,-16.12,-10.13,5093,"装修建材"],["002792","通宇通讯",25.75,-0.62,-10.02,-15.2,51881,"通信设备"],["002793","罗欣药业",4,1.01,-6.32,-15.79,4014,"化学制药"],["002795","永和智控",6.35,-0.31,-7.97,-15.33,5525,"通用设备"],["002796","世嘉科技",17.86,0.79,-11.01,-31.94,9452,"通信设备"],["002797","第一创业",5.77,4.91,-3.51,-5.41,28045,"证券Ⅱ"],["002798","帝欧水华",4.92,0.41,-10.2,-24.96,2944,""],["002799","环球印务",6.17,0.98,-10.85,-10.2,3596,"包装印刷"],["002800","天顺股份",11.68,-1.43,-8.01,-19.74,2540,""],["002801","微光股份",25.12,0.32,-4.88,-4.92,3635,"电机Ⅱ"],["002802","洪汇新材",11.35,2.81,-2.33,-7.05,3581,"化学制品"],["002803","吉宏股份",16.32,0.25,-14.34,-18.73,14427,"互联网电商"],["002805","丰元股份",12.86,0.31,-9.5,-16.66,12682,"电池"],["002806","华锋股份",11.66,0.09,-10.51,-20.95,3528,"汽车零部件"],["002807","江阴银行",4.34,-0.46,6.9,7.16,18641,"银行Ⅱ"],["002809","红墙股份",7.12,0.56,-7.89,-15.04,3188,"化学制品"],["002810","山东赫达",16.2,2.86,0.31,-20.61,5663,"化学制品"],["002811","郑中设计",17.11,10.03,-14.32,7.81,59907,"装修装饰Ⅱ"],["002812","恩捷股份",47.45,1.69,-1.23,6.18,101156,"电池"],["002813","路畅科技",25.84,3.03,-1,19.35,10033,""],["002815","崇达技术",15.38,-1.09,-11.46,-30.78,84327,"元件"],["002817","黄山胶囊",6.05,1.17,-4.87,-10.22,4565,"化学制药"],["002818","富森美",10.89,-1.89,-3.29,-0.18,5024,"一般零售"],["002819","东方中科",18.13,3.01,-12.88,-27.43,5644,"通用设备"],["002820","桂发祥",9.25,1.98,-9.32,-4.64,22619,""],["002821","凯莱英",137.06,1.82,-1.95,-24,63499,"医疗服务"],["002823","凯中精密",11.73,-0.09,-4.4,-7.42,12463,"电机Ⅱ"],["002824","和胜股份",17.15,0.53,-14.03,-31.9,13821,"工业金属"],["002825","纳尔股份",7.61,-0.26,-7.65,-17.73,2185,"塑料"],["002826","易明医药",14.58,-0.14,-7.78,-16.93,5015,"化学制药"],["002827","高争民爆",56.98,10,5.42,-16.33,5176,"化学制品"],["002828","贝肯能源",9.26,0,-8.59,-13.7,3517,""],["002829","星网宇达",14.47,-1.36,-13.93,-25.62,11225,"航天装备Ⅱ"],["002830","名雕股份",12.26,-0.97,-11.05,-16.79,2367,"装修装饰Ⅱ"],["002831","裕同科技",26.9,4.87,5.8,-2.47,20891,"包装印刷"],["002832","比音勒芬",28.1,4.11,3.12,12.54,20881,"服装家纺"],["002833","弘亚数控",16.2,1,-7.1,-12.18,5748,"专用设备"],["002835","同为股份",12.89,3.95,-5.64,-1.07,5996,"计算机设备"],["002836","新宏泽",8.94,-0.11,-12.25,-22.64,3196,"包装印刷"],["002837","英维克",37.74,-0.16,-12.17,-30.57,80689,"专用设备"],["002838","道恩股份",19.4,1.89,-0.31,-20.39,8305,"塑料"],["002839","张家港行",4.4,-2,0.69,4.27,19418,"银行Ⅱ"],["002840","华统股份",7.21,3.3,-3.87,-9.88,11093,"食品加工"],["002841","视源股份",42.29,5.41,0.57,-4.2,30406,"消费电子"],["002842","翔鹭钨业",22.24,-0.04,-13.52,-27.75,24208,"小金属"],["002843","泰嘉股份",12.83,2.8,-8.02,-13.48,7388,"通用设备"],["002845","同兴达",10.96,0.83,-11.11,-20.23,4434,"光学光电子"],["002846","英联股份",9.15,1.22,-7.67,-15.28,4108,"包装印刷"],["002847","盐津铺子",40.04,3.04,-2.03,-7.81,12081,"休闲食品"],["002848","高斯贝尔",12.49,-1.26,-8.16,-15.72,5429,"黑色家电"],["002849","威星智能",14.17,3.43,-11.84,-36.49,9220,"通用设备"],["002850","科达利",161.96,5.75,0.02,-0.84,70821,"电池"],["002851","麦格米特",79.42,2.19,-11.21,-31.12,160432,"其他电源设备Ⅱ"],["002852","道道全",7.1,0.28,-8.27,-20.22,2318,"农产品加工"],["002853","皮阿诺",18.56,3.63,-2.68,-9.82,1489,"家居用品"],["002855","捷荣技术",9.63,1.8,-10.08,-24.05,4052,"消费电子"],["002857","三晖电气",14.3,0.49,-8.85,-18.82,2452,""],["002858","力盛体育",10.18,4.73,-7.29,-11.86,5720,""],["002859","洁美科技",40.5,0.57,-9.54,-32.48,33334,"其他电子Ⅱ"],["002860","星帅尔",14.1,-4.08,-15.28,-8.77,9954,""],["002861","瀛通通讯",11.17,0.99,-11.07,-20.55,4734,"消费电子"],["002862","实丰文化",13.71,-9.98,-5.12,-8.29,13554,"文娱用品"],["002863","今飞凯达",4.44,-2.63,-6.53,-6.53,5524,"汽车零部件"],["002864","盘龙药业",19.57,0.82,-3.49,-6.21,2713,"中药Ⅱ"],["002865","钧达股份",39.37,-0.93,16.96,8.77,110163,"光伏设备"],["002866","传艺科技",12.47,2.13,-10.22,-10.6,9632,"消费电子"],["002867","周大生",10.69,0.38,4.19,8.2,8846,"饰品"],["002868","绿康生化",18.4,1.94,-6.36,-17.08,1911,"动物保健Ⅱ"],["002869","金溢科技",14.69,1.17,-26.55,-11.86,6989,"计算机设备"],["002870","香山股份",34.82,-0.51,-7.05,-24.77,6559,"汽车零部件"],["002871","伟隆股份",13.71,-1.08,-10.41,-21.99,2701,"通用设备"],["002873","新天药业",7.36,-0.14,-6.25,-12.91,3287,"中药Ⅱ"],["002875","安奈儿",11.26,0.99,-6.94,-11.48,3737,"服装家纺"],["002876","三利谱",25.85,3.4,-13.17,-18.04,11522,"光学光电子"],["002877","智能自控",7.65,-1.03,1.46,3.1,15980,"通用设备"],["002878","元隆雅图",13.47,4.99,-1.32,8.37,25848,"广告营销"],["002879","长缆科技",13.54,1.2,-5.06,-22.34,3972,"电网设备"],["002880","卫光生物",19.37,0.89,-3.25,-11.83,1428,"生物制品"],["002881","美格智能",38.81,3.08,-8.04,-8.94,24872,"通信设备"],["002882","金龙羽",20.38,4.73,-4.86,-8.53,17531,"电网设备"],["002884","凌霄泵业",15.19,1,0.66,-0.39,2518,"通用设备"],["002885","京泉华",19.3,1.37,-7.74,-26.52,14285,"其他电子Ⅱ"],["002886","沃特股份",18.77,0.86,-9.13,-22.25,17224,"塑料"],["002887","绿茵生态",7.65,0.92,-5.21,-19.32,2905,"环境治理"],["002888","惠威科技",14.8,0.48,-13.38,-19.96,3614,"消费电子"],["002889","东方嘉盛",11.87,-7.34,-11.89,-0.84,25364,"物流"],["002890","弘宇股份",12.71,-0.7,-4.22,-16.33,1368,"专用设备"],["002891","中宠股份",27.34,4.71,1.41,-1.73,20928,"饲料"],["002892","科力尔",8.59,-0.92,-4.13,0.23,7026,""],["002893","京能热力",9.24,0.87,-3.85,-9.23,3698,"电力"],["002895","川恒股份",28.19,1.29,1.44,-6.19,8083,"农化制品"],["002896","中大力德",56.13,1.08,-4.81,-11.21,39493,"通用设备"],["002897","意华股份",39.4,1.97,-9.22,-33.38,17572,"通信设备"],["002899","英派斯",17.55,-3.04,-12.2,-15.14,5164,"文娱用品"],["002900","哈三联",9.81,-0.3,-4.29,-24.89,4867,""],["002901","大博医疗",40.55,0.62,-3.77,-1.79,3666,"医疗器械"],["002902","铭普光磁",18.91,1.18,-9.74,-26.02,11444,"通信设备"],["002903","宇环数控",23.86,3.11,-6.83,-18.56,14344,"通用设备"],["002905","金逸影视",7.9,3.4,-1.62,-9.82,4262,"影视院线"],["002906","华阳集团",23.98,0.67,-3.81,-10.09,11897,"汽车零部件"],["002907","华森制药",13.12,-0.68,-3.82,-9.52,6837,"中药Ⅱ"],["002908","德生科技",6.62,4.75,-12.32,-5.16,7408,""],["002909","集泰股份",5.33,0.95,-6.17,-28.69,7663,"化学制品"],["002910","庄园牧场",8.44,1.08,-8.77,-14.5,5363,"饮料乳品"],["002911","佛燃能源",11.56,2.03,4.23,2.57,6489,"燃气Ⅱ"],["002912","中新赛克",23.23,4.12,-8.1,-12.5,20153,"计算机设备"],["002913","奥士康",56.3,0.9,-13.52,-31.76,64258,"元件"],["002915","中欣氟材",14.71,-2.9,-5.28,-9.14,10552,"化学制品"],["002916","深南电路",227.02,-2.57,-15.02,-38.72,171275,"元件"],["002917","金奥博",9.98,0.1,-6.91,-0.7,8523,"化学制品"],["002918","蒙娜丽莎",8.68,1.28,-6.16,-17.88,4599,"家居用品"],["002919","名臣健康",15.77,6.05,-5.96,0.45,7500,"游戏Ⅱ"],["002920","德赛西威",78.46,1.82,-0.71,-2,27096,"汽车零部件"],["002921","联诚精密",16.89,1.99,-0.94,-14.7,8943,"汽车零部件"],["002922","伊戈尔",19.69,5.69,2.18,-7.82,38995,""],["002923","润都股份",8.84,0.34,-5.15,-17.77,4168,"化学制药"],["002925","盈趣科技",17.93,4.49,-14.99,-18.99,14246,"消费电子"],["002926","华西证券",7.61,2.7,-0.52,-5.69,14221,"证券Ⅱ"],["002927","泰永长征",12.84,1.42,-10.08,-32.81,4879,""],["002928","华夏航空",6.13,4.07,5.52,0.66,14034,""],["002929","润建股份",54.54,10,5.33,14.39,127546,"通信服务"],["002930","宏川智慧",7.25,-1.09,-12.35,-19.64,4452,"物流"],["002931","锋龙股份",39.07,4.58,-7.84,0.49,50701,"通用设备"],["002933","新兴装备",23.76,-1.61,-15.21,-12.34,5385,""],["002935","天奥电子",14.38,1.55,-5.14,-21.14,6060,"军工电子Ⅱ"],["002936","郑州银行",1.79,1.7,5.26,5.88,25755,"银行Ⅱ"],["002937","兴瑞科技",19.35,5.16,-6.8,-28.98,12163,"汽车零部件"],["002938","鹏鼎控股",54.42,-2.12,-19.36,-31.67,128337,"元件"],["002939","长城证券",7.44,4.2,-0.54,-3.13,16282,"证券Ⅱ"],["002940","昂利康",23.42,10,-2.25,4.27,29264,""],["002941","新疆交建",10.83,1.69,1.79,5.25,12347,""],["002942","新农股份",14.26,-0.97,-7.94,-13.41,1975,"农化制品"],["002943","宇晶股份",25.85,0.74,7.19,-10.52,36126,"通用设备"],["002945","华林证券",14.81,3.35,-2.95,5.26,54542,"证券Ⅱ"],["002946","新乳业",15.79,-0.19,3.95,8.67,26522,"饮料乳品"],["002947","恒铭达",45,3.66,-4.56,-22.76,22922,"消费电子"],["002948","青岛银行",6.2,-0.96,7.64,2.31,24373,"银行Ⅱ"],["002949","华阳国际",14.08,10,10.95,6.67,35300,"工程咨询服务Ⅱ"],["002950","奥美医疗",8.25,0.73,-1.79,-2.94,2123,"医疗器械"],["002951","金时科技",13.31,0.3,-4.53,-15.94,3304,"其他电源设备Ⅱ"],["002952","亚世光电",16.56,1.04,-7.49,-13.39,2697,"光学光电子"],["002953","日丰股份",9.15,0.77,-2.25,-8.05,2763,"电网设备"],["002955","鸿合科技",25.48,3.33,-10.14,-29.68,10647,"光学光电子"],["002956","西麦食品",19.97,5.22,3.79,11.93,17145,"休闲食品"],["002957","科瑞技术",24.66,1.57,-10.16,-33.79,19135,"自动化设备"],["002958","青农商行",2.99,-1.32,4.2,3.47,30373,"银行Ⅱ"],["002959","小熊电器",32.59,1.88,-7.18,-3.52,2920,"小家电"],["002960","青鸟智控",8.18,2.12,-5.8,-3.33,5294,"专用设备"],["002961","瑞达期货",11.28,4.64,-12.68,-13.88,13494,"多元金融"],["002962","五方光电",11.96,1.18,-0.08,-18.97,10239,"光学光电子"],["002963","豪尔赛",15.97,0.57,-4.88,-27.74,4712,"装修装饰Ⅱ"],["002965","祥鑫科技",22.72,1.97,-5.38,-25.49,16772,"汽车零部件"],["002966","苏州银行",9.66,-2.82,3.31,4.09,39668,"银行Ⅱ"],["002967","广电计量",17.58,1.03,-0.06,-2.33,7671,"专业服务"],["002968","新大正",8.4,0.24,-7.08,-13.67,3518,""],["002969","嘉美包装",9.4,2.96,-7.56,-11.97,20723,"包装印刷"],["002970","锐明技术",33.2,2.6,-11.53,-16.89,11226,"计算机设备"],["002971","和远气体",32.05,0.79,-2.26,-18.82,12531,"化学制品"],["002972","科安达",11.08,1.47,-9.7,-15.68,4207,"轨交设备Ⅱ"],["002973","侨银股份",9.75,0.31,-8.11,-20.16,5040,"环境治理"],["002975","博杰股份",74.6,-1.01,-5.32,-25.38,66742,"自动化设备"],["002976","瑞玛精密",16.09,3.81,-6.36,-29.28,6152,"汽车零部件"],["002978","安宁股份",23.41,-0.26,0,0,3167,"小金属"],["002979","雷赛智能",50.07,0.14,-7.61,-3.77,81088,"自动化设备"],["002980","华盛昌",68.62,0.84,-18.86,-31.55,51363,"电网设备"],["002981","朝阳科技",22.32,3.72,2.1,-3.58,12372,"消费电子"],["002982","湘佳股份",13.22,-1.34,-2.29,4.01,7745,"养殖业"],["002983","芯瑞达",22.22,10,-2.46,2.25,7151,"光学光电子"],["002984","森麒麟",11.96,1.79,-2.6,-5.9,8930,"汽车零部件"],["002985","北摩高科",27.33,1.41,-1.94,1.49,9841,"航空装备Ⅱ"],["002986","宇新股份",9.89,1.64,-10.93,-22.12,3492,"炼化及贸易"],["002987","京北方",10.68,7.23,-2.65,1.62,15349,"软件开发"],["002988","豪美新材",26.56,-2.28,-13.54,-13.28,8744,""],["002989","中天精装",17.78,1.08,-1.33,-27.17,4955,"装修装饰Ⅱ"],["002990","盛视科技",32.59,-0.91,-23.39,-36.23,27367,"计算机设备"],["002991","甘源食品",40.65,-1.29,3.67,9.16,8660,"休闲食品"],["002992","宝明科技",27.25,-1.23,-3.94,-16.06,3985,"光学光电子"],["002993","奥海科技",25.02,0,-14.41,-23.05,11866,""],["002995","天地在线",18.27,9.99,1.67,10.53,44586,""],["002996","顺博合金",5.49,0.55,-3.86,-6.16,1552,"工业金属"],["002997","瑞鹄模具",24.3,2.23,0.79,-4.75,3591,"汽车零部件"],["002998","优彩资源",6.61,0,-8.08,-17.5,5280,"化学纤维"],["002999","天禾股份",5.35,-0.19,-8.25,-15.37,4621,""],["003000","劲仔食品",9.28,-0.11,0.54,-2.62,3709,"休闲食品"],["003001","中岩大地",14.18,2.98,-7.21,-28.59,5781,"专业工程"],["003002","壶化股份",12.68,1.68,-6.56,-18.4,2338,"化学制品"],["003003","天元股份",9.31,-0.75,-8.9,-15.44,3192,"包装印刷"],["003004","声迅股份",50.27,-1.82,-11.97,-11.98,5813,"计算机设备"],["003005","竞业达",12.72,3.92,-13.6,-14.24,8246,""],["003006","百亚股份",22.19,-3.44,-2.42,-1.47,73654,"个护用品"],["003007","直真科技",35.66,4.7,-6.67,-10.11,7979,"软件开发"],["003008","开普检测",17.52,0.92,-5.96,-10.89,2328,"专业服务"],["003009","中天火箭",44.2,-0.76,-0.78,-2.19,20980,"航天装备Ⅱ"],["003010","若羽臣",28.04,3.16,9.76,0.07,24045,""],["003011","海象新材",16.42,-0.91,-5.25,-17.49,7996,"家居用品"],["003012","东鹏控股",4.39,0.92,-3.31,-3.74,2290,"家居用品"],["003013","地铁设计",14.82,-4.69,-10.98,-4.32,8313,""],["003015","日久光电",11.32,0.18,-2.5,-6.84,3485,"光学光电子"],["003016","欣贺股份",6.32,-0.47,-10.35,-16.07,1860,"服装家纺"],["003017","大洋生物",21.24,-2.97,-0.56,-4.75,13402,"化学原料"],["003018","金富科技",32.68,-1.42,-8.19,-27.22,16358,"包装印刷"],["003019","宸展光电",25.43,9.99,5.39,-2.57,10599,"光学光电子"],["003020","立方制药",14.8,0,-7.85,-12.63,3159,"化学制药"],["003021","兆威机电",89.07,-1.47,-7.64,29.02,86078,"电机Ⅱ"],["003022","联泓新科",14.75,-1.21,-8.21,-19.4,11702,"光伏设备"],["003023","彩虹集团",19.65,-0.46,-8.02,-23.7,3237,"小家电"],["003025","思进智能",11.43,0.18,-3.88,-4.84,3390,"通用设备"],["003026","中晶科技",25.11,0.4,-5.32,-25.81,18753,"半导体"],["003027","同兴科技",13.59,-1.09,-9.93,-16.31,2497,"环境治理"],["003028","振邦智能",22.51,-5.97,-3.93,-3.81,10842,"家电零部件Ⅱ"],["003029","吉大正元",16.35,1.55,-21.2,-7.68,19957,"软件开发"],["003030","祖名股份",20.93,-0.38,-5.93,-20.18,2925,"农产品加工"],["003031","中瓷电子",84.21,4.87,-11.34,-27.89,55370,"通信设备"],["003032","传智教育",9.33,-6.33,16.08,6.4,78938,""],["003033","征和工业",71.55,-1.97,-13.03,-18.2,13133,"摩托车及其他"],["003035","南网能源",4.88,1.67,-1.42,-6.7,7179,"电力"],["003036","泰坦股份",28.62,0.39,-12.98,-43.77,10245,"专用设备"],["003037","三和管桩",5.11,-0.2,-7.26,-11.13,1974,"水泥"],["003038","鑫铂股份",9.22,-0.43,-8.26,-13.26,3141,"工业金属"],["003039","顺控发展",11.73,0.34,-0.09,-6.32,2629,""],["003040","楚天龙",12.29,4.33,-7.26,-12.67,24137,"通信设备"],["003041","真爱美家",32.66,6,-5.8,-15.64,7341,"服装家纺"],["003042","中农联合",11.87,-0.5,-9.04,-16.23,2252,"农化制品"],["003043","华亚智能",44.24,-0.29,-12.97,-26.07,10333,"半导体"],["003816","中国广核",4.75,-0.84,4.17,11.5,70031,"电力"],["300001","特锐德",28.03,1.08,-4.01,-19.26,25114,"电网设备"],["300002","神州泰岳",8.07,5.91,-2.77,3.19,29457,"游戏Ⅱ"],["300003","乐普医疗",12.26,1.74,-0.24,9.07,23643,"医疗器械"],["300004","南风股份",6.41,1.42,-6.56,-15.77,5790,"专用设备"],["300005","探路者",8.61,-2.93,-15.69,-18.33,20495,"服装家纺"],["300006","莱美药业",10.38,4.53,16.84,93.63,159353,"化学制药"],["300007","汉威科技",35.72,1.19,-4.31,18.05,62044,"通用设备"],["300008","天海防务",5.63,1.44,-7.41,-9.35,11981,"航海装备Ⅱ"],["300009","安科生物",7.83,0.9,-2.24,-6.89,6544,"生物制品"],["300011","鼎汉技术",5.28,0.76,-9.12,-8.49,1698,"轨交设备Ⅱ"],["300012","华测检测",15.11,-2.07,-6.73,9.65,37532,"专业服务"],["300013","新宁物流",3.64,-0.55,-5.45,-13.74,3993,"物流"],["300014","亿纬锂能",48.57,3.78,2.77,1.98,139725,"电池"],["300015","爱尔眼科",8.75,2.7,3.92,11.32,79751,"医疗服务"],["300016","北陆药业",7.99,-0.99,-0.62,-15.7,14790,"化学制药"],["300017","网宿科技",14.98,3.67,-0.99,1.56,105145,"IT服务Ⅱ"],["300018","中元股份",10.97,-1.88,-7.36,-4.45,9542,"电网设备"],["300019","硅宝科技",12.05,1.26,-6.82,-11.94,2776,"化学制品"],["300021","大禹节水",3.18,1.92,-9.92,-14.75,1817,"农业综合Ⅱ"],["300022","吉峰科技",7.47,-1.45,-3.49,-3.61,3994,"专业连锁Ⅱ"],["300024","机器人",12.85,0.31,-4.89,-0.46,25847,"自动化设备"],["300025","华星创业",4.82,-0.21,-9.25,-16.35,4412,"通信服务"],["300026","红日药业",3.12,1.63,-1.27,-2.5,7032,"中药Ⅱ"],["300030","阳普医疗",6.92,-5.34,7.61,1.02,35210,"医疗器械"],["300031","宝通科技",23.38,7.05,-11.07,16.85,86633,"游戏Ⅱ"],["300032","金龙机电",3.31,1.22,-6.76,-11.26,4849,"消费电子"],["300033","同花顺",207,8.43,-0.51,4.73,322119,"软件开发"],["300034","钢研高纳",13.37,1.44,-10.46,-13.42,10881,"航空装备Ⅱ"],["300035","中科电气",11.38,0.26,-1.64,-3.8,9825,""],["300036","超图软件",9.78,4.38,-8.26,-2.2,10003,"软件开发"],["300037","新宙邦",49.76,3.88,-6.15,-25.03,54120,"电池"],["300039","上海凯宝",4.78,1.7,-3.04,-7.72,3224,"中药Ⅱ"],["300040","九洲集团",4.9,1.24,-7.89,-13.73,3573,"电力"],["300041","回天新材",9.91,1.75,3.55,-7.12,13811,"化学制品"],["300042","朗科科技",29.35,3.49,1.63,-20.39,33291,""],["300043","星辉娱乐",4.5,7.66,1.35,5.15,21407,"游戏Ⅱ"],["300045","华力创通",13.66,1.94,-0.66,22.44,54669,"军工电子Ⅱ"],["300046","台基股份",20.79,2.72,-2.16,-13.88,6142,"半导体"],["300047","天源迪科",8.05,5.23,-9.96,-10.06,10533,"软件开发"],["300048","合康新能",4.27,-0.23,-7.59,-9.17,3194,"自动化设备"],["300049","福瑞医科",38.63,2.41,-0.1,-15.96,22054,"医疗器械"],["300050","世纪鼎利",6.06,-3.81,-5.9,-13.92,11933,"通信服务"],["300051","琏升科技",6.15,1.15,-9.97,-21.78,5818,"光伏设备"],["300052","中青宝",9.57,4.82,-3.33,-4.2,6455,"IT服务Ⅱ"],["300053","航宇微",10.53,-0.28,-4.79,-9.92,17279,""],["300054","鼎龙股份",56,3.7,-2.41,-17.04,79146,"电子化学品Ⅱ"],["300055","万邦达",4.65,0.87,-6.63,-17.41,4325,"炼化及贸易"],["300056","中创环保",7.42,5.25,0,-0.54,6318,"环境治理"],["300057","万顺新材",5.09,0.59,-3.95,-16.26,6450,"工业金属"],["300058","蓝色光标",12,4.26,-4.08,-5.44,132419,"广告营销"],["300059","东方财富",18.75,6.53,1.13,4.98,602740,"证券Ⅱ"],["300061","旗天科技",7.38,6.34,8.52,9.32,39003,"广告营销"],["300062","中能电气",5.35,1.71,-7.76,-10.68,2830,"电网设备"],["300063","天龙集团",7.72,5.32,-6.21,-6.33,18065,"广告营销"],["300065","海兰信",12.93,0.23,-7.18,-13,22541,"航海装备Ⅱ"],["300066","三川智慧",3.98,1.53,-9.73,-12.11,2780,"通用设备"],["300067","安诺其",4.64,2.2,-4.91,-9.71,9045,""],["300069","金利华电",23.29,2.01,10.59,-1.44,27582,"电网设备"],["300070","碧水源",3.22,1.58,-4.17,-3.3,7480,"环境治理"],["300071","福石控股",3.71,5.7,-4.63,-6.55,12707,"广告营销"],["300072","海新能科",3.67,0.82,-2.14,7.65,5737,"化学制品"],["300073","当升科技",32.57,0.22,-10.69,-10.27,29154,"电池"],["300074","华平股份",3.28,1.86,-9.64,-13.68,5025,""],["300075","数字政通",9.31,4.84,-8.64,-8.55,9125,"软件开发"],["300077","国民技术",15.14,2.37,-9.17,-29.04,24780,"半导体"],["300078","思创智联",2.57,3.63,-8.24,-5.19,5057,"IT服务Ⅱ"],["300079","数码视讯",4.61,5.25,-4.55,-1.71,10553,"IT服务Ⅱ"],["300080","易成新能",3.46,2.06,-1.99,-4.43,4448,"光伏设备"],["300082","奥克股份",6.66,0.3,-5.93,-18.08,2930,""],["300083","创世纪",10.68,2.2,-4.39,-7.7,56606,"自动化设备"],["300084","海默科技",7.86,-1.26,-16.29,-20.69,6397,"专用设备"],["300085","银之杰",26.68,20.02,0.95,-9.41,173998,"软件开发"],["300086","康芝药业",4.63,0.22,-7.06,-13.67,4669,"化学制药"],["300088","长信科技",5.14,1.58,-16.31,-26.19,24038,"光学光电子"],["300092","科新机电",9.78,0.51,-6.77,-11.33,1888,"专用设备"],["300093","金刚光伏",15.52,-1.15,-12.97,-21.56,6195,"光伏设备"],["300094","国联水产",2.74,1.86,0,-4.18,11670,"渔业"],["300095","华伍股份",7.8,0.39,-5.68,-11.16,4440,""],["300096","易联众",8.48,-0.7,-13.03,-8.13,6484,"IT服务Ⅱ"],["300097","智云股份",7.67,2.82,-6.44,-23.15,5795,"自动化设备"],["300098","高新兴",3.95,1.8,-10.63,-5.05,10614,""],["300099","尤洛卡",5.58,1.09,-4.12,-10.43,3603,"专用设备"],["300100","双林股份",20.05,0.25,-3.56,-8.7,19675,"汽车零部件"],["300101","振芯科技",12.36,1.15,-4.26,-10.64,8236,"军工电子Ⅱ"],["300102","乾照光电",14.98,1.15,5.49,-5.78,79450,"光学光电子"],["300103","达刚控股",6.4,-1.69,-10.24,-19.09,3208,"专用设备"],["300105","龙源技术",6.32,1.94,-2.47,-9.96,3356,"其他电源设备Ⅱ"],["300106","西部牧业",8.94,1.82,-4.69,-14.61,8496,""],["300107","建新股份",6.81,2.41,-7.47,3.97,12111,"化学制品"],["300109","新开源",10.6,-0.28,-5.78,-15.4,5415,"化学制品"],["300110","华仁药业",2.58,1.57,-5.49,-21.34,6384,""],["300111","向日葵",3.12,0,-8.5,5.76,21176,"化学制药"],["300112","万讯自控",6.86,1.78,-4.06,-33.14,9801,"通用设备"],["300113","顺网科技",17.35,8.3,3.08,10.91,43471,"游戏Ⅱ"],["300115","长盈精密",28.3,8.22,-1.22,25.82,182732,"消费电子"],["300118","东方日升",7.65,-0.39,-7.15,-12.16,16904,"光伏设备"],["300119","瑞普生物",16.77,3.07,3.2,1.39,6290,""],["300120","经纬辉开",7.89,12.23,-1.38,9.43,28826,"光学光电子"],["300121","阳谷华泰",9.86,0.1,-1.89,4.34,13430,"橡胶"],["300122","智飞生物",13.9,3.04,6.51,7.5,40648,"生物制品"],["300124","汇川技术",55.35,-0.07,0.13,5.79,156104,"自动化设备"],["300125","聆达股份",6.63,2.79,-6.76,-22.93,3592,""],["300126","锐奇股份",5.36,1.71,-9.31,-18.54,3210,"通用设备"],["300127","银河磁体",21.49,1.37,-3.85,-6.52,5918,"金属新材料"],["300128","锦富技术",3.8,1.06,-6.65,-18.84,7320,"消费电子"],["300129","泰胜风能",6.31,0.64,-1.71,-13.8,5828,"风电设备"],["300130","新国都",17.68,9.2,-6.15,0.28,23652,"计算机设备"],["300131","英唐智控",9.51,-1.04,-17.23,-29.03,41867,"其他电子Ⅱ"],["300132","诺斯贝尔",5.93,-0.67,-3.89,-2.79,3978,""],["300133","华策影视",9.42,11.35,9.66,27.99,99782,"影视院线"],["300134","大富科技",7.19,2.42,-9.55,-11.33,6950,"通信设备"],["300135","宝利国际",3.31,3.76,-0.6,-3.22,6596,"炼化及贸易"],["300136","信维通信",42.4,-0.28,-3.94,-19.62,169481,"消费电子"],["300137","先河环保",7.02,0.72,-9.54,-28.51,10190,"环保设备Ⅱ"],["300138","晨光生物",12.84,1.18,1.5,14.85,9229,"农产品加工"],["300139","晓程科技",31.33,-1.66,-13.67,-25.14,32123,"贵金属"],["300140","节能环境",5.3,3.31,2.91,1.73,6509,"环境治理"],["300141","和顺电气",8.4,1.69,-8.79,-13.93,3266,"电网设备"],["300142","沃森生物",10.95,0.55,-12.82,-19.49,36244,"生物制品"],["300143","盈康生命",7.4,0.54,-4.76,-4.64,3699,""],["300144","宋城演艺",5.42,3.24,-2.52,-3.04,13160,"旅游及景区"],["300145","南方泵业",3.83,1.06,-4.95,-18.3,9666,""],["300146","汤臣倍健",10.3,3.94,3.73,11.02,20145,"食品加工"],["300148","天舟文化",3.63,7.4,0.56,4.02,16724,"出版"],["300149","睿智医药",8.63,-2.92,7.32,-10.82,27500,"医疗服务"],["300150","世纪瑞尔",3.98,3.11,-6.99,-2.92,2964,"IT服务Ⅱ"],["300151","昌红科技",14.65,2.09,-8.61,-26.27,12367,"专用设备"],["300153","科泰电源",21.39,7.98,11.93,-13.65,40827,"其他电源设备Ⅱ"],["300154","瑞凌股份",12.08,7.95,-3.21,-9.06,13034,"通用设备"],["300155","安居宝",3.64,0.28,-9.9,-17.83,2866,"计算机设备"],["300157","新锦动力",3.15,0.32,-7.35,-12.5,4286,"通用设备"],["300158","振东制药",4.79,3.68,-2.84,-6.63,5887,""],["300159","新研股份",2.43,-2.02,-5.45,-10.99,6876,"专用设备"],["300160","秀强股份",4.05,-0.25,-4.71,-8.37,1809,"家电零部件Ⅱ"],["300161","华中数控",25.49,1.35,-0.27,-0.82,9998,"通用设备"],["300162","雷曼光电",6.09,3.4,-6.6,-29.76,6742,"光学光电子"],["300163","先锋新材",5.4,4.85,-6.72,-29.1,10292,"化学制品"],["300164","通源石油",7.98,-0.87,-4.55,-10.24,30597,""],["300165","天瑞仪器",4.53,2.03,-5.43,-8.11,6982,"通用设备"],["300166","东方国信",10.23,4.82,-10.58,-13.31,25725,"IT服务Ⅱ"],["300168","万达信息",4.71,3.74,-7.47,0.86,8472,"IT服务Ⅱ"],["300169","天晟新材",4.51,1.35,-9.64,-20.07,3307,"化学制品"],["300170","汉得信息",13.76,5.52,-14.19,-7.85,48479,"IT服务Ⅱ"],["300171","东富龙",13.61,0,-4.95,-16.23,14796,"医疗器械"],["300172","中电环保",4.02,0.25,-6.94,-11.06,4165,"环境治理"],["300174","元力股份",14.88,0.61,-4.61,-13.73,8109,"化学制品"],["300175","朗源股份",4.49,0.9,-8.18,-16.07,1911,"农产品加工"],["300176","鸿特科技",3.69,0.54,-10.44,-16.52,3195,"汽车零部件"],["300177","中海达",6.14,-1.92,-1.45,1.66,27240,"军工电子Ⅱ"],["300179","四方达",26.35,1.89,-8.55,-40.57,56351,"通用设备"],["300180","华峰超纤",3.87,3.48,-8.96,-9.81,7833,"塑料"],["300181","佐力药业",12.29,2.42,-6.76,-5.32,11640,"中药Ⅱ"],["300182","捷成股份",5.28,12.34,-4.7,5.4,112964,"影视院线"],["300183","东软载波",9.77,2.52,-4.59,-9.03,3085,""],["300184","力源信息",9.3,1.42,-10.23,-17.04,25544,"其他电子Ⅱ"],["300185","通裕重工",2.56,1.59,-4.85,-6.93,8773,"风电设备"],["300187","永清环保",4.3,1.42,-2.49,-3.59,1937,"环境治理"],["300188","国投智能",10.19,3.24,-9.43,-4.23,9589,"软件开发"],["300189","神农种业",4.75,-0.21,-5,-19.22,20422,"种植业"],["300190","维尔利",3.27,-0.3,-4.68,-13.76,1826,""],["300191","潜能恒信",24.21,-6.16,-15.47,-20.79,22477,"油服工程"],["300192","科德教育",17.39,3.39,-9.41,-26.68,25801,"教育"],["300193","佳士科技",7.27,-1.49,-5.22,-6.92,4163,"通用设备"],["300194","福安药业",3.59,0.84,-4.27,-6.75,3098,"化学制药"],["300195","长荣股份",4.69,0.43,-15.32,-24.68,4286,"专用设备"],["300196","长海股份",14.39,1.55,0,-17.25,10292,"玻璃玻纤"],["300197","节能铁汉",1.8,0,-3.76,-5.29,7275,"基础建设"],["300199","翰宇药业",22.09,1.05,-9.62,-1.38,43958,"化学制药"],["300200","高盟新材",7.43,1.36,-4.38,-9.61,2277,"化学制品"],["300201","海伦哲",9.57,-0.42,-4.78,-24.55,19913,"工程机械"],["300203","聚光科技",11.83,0.6,-1.91,-13.77,8937,"通用设备"],["300204","舒泰神",16.87,0.84,-5.06,-14.58,9015,"化学制药"],["300206","理邦仪器",11.78,-0.51,1.82,1.38,4744,"医疗器械"],["300207","欣旺达",17.7,10.21,-2.79,-16.93,158453,"电池"],["300209","行云科技",21.25,-1.71,-24.06,-36.58,99088,"软件开发"],["300210","森远股份",6.36,0.16,-7.81,-8.21,2533,"环保设备Ⅱ"],["300211","亿通科技",6.16,0.98,-10.47,-11.75,3399,""],["300213","佳讯飞鸿",6.65,6.74,6.4,5.22,22616,"通信设备"],["300214","日科化学",7.29,3.11,-6.78,-23.74,9105,"化学制品"],["300215","电科院",5.28,1.15,-11.24,-13.56,3634,"专业服务"],["300217","东方电热",3.83,0.52,-4.01,-3.04,4548,""],["300218","安利股份",12.11,-0.08,0.67,-2.34,6015,"塑料"],["300219","鸿利智汇",5.84,1.92,-6.26,-12.57,4506,"光学光电子"],["300220","金运激光",9.23,-0.22,-12.71,-17.93,2586,"自动化设备"],["300221","银禧科技",9.38,0.97,-6.57,-26.81,10240,""],["300222","科大智能",7.89,0.77,-12.82,-17.64,11064,"电网设备"],["300223","君正股份",114.36,4.33,15.21,-13.63,480926,"半导体"],["300224","正海磁材",12.56,-1.1,6.25,8.26,30552,"金属新材料"],["300225","金力泰",6.7,-1.62,-3.32,-14.1,7871,"化学制品"],["300226","上海钢联",16.4,7.4,-7.25,-2.33,13742,"软件开发"],["300227","光韵达",7.28,0.14,-13.54,-27.78,8634,"自动化设备"],["300228","富瑞特装",5.77,1.41,-8.27,-9.7,2821,"通用设备"],["300229","拓尔思",12.46,7.14,-9.84,-0.64,30132,"软件开发"],["300230","永利股份",4.42,1.38,1.38,2.08,4363,"塑料"],["300231","银信科技",7.42,3.2,-6.19,-8.4,6403,"IT服务Ⅱ"],["300232","洲明科技",4.73,1.72,-10.1,-9.23,6015,"光学光电子"],["300233","金城医药",11.37,1.97,-6.35,-13.74,6841,"化学制药"],["300234","开尔新材",11.39,3.26,9.63,14.49,12845,"装修建材"],["300235","方直科技",9.16,2.92,-15.78,-21.87,5026,"软件开发"],["300236","上海新阳",68.55,1.44,-4.23,-20.65,29578,"电子化学品Ⅱ"],["300238","冠昊生物",10.2,-0.58,-6.67,-14.13,3097,"医疗器械"],["300239","东宝生物",4.8,1.69,-3.23,-10.78,3224,"生物制品"],["300240","飞力达",5.22,0.58,-7.77,-14.14,3548,""],["300241","瑞丰光电",5.12,0.59,-3.4,-9.86,7166,"光学光电子"],["300242","佳云科技",3.51,3.54,-8.36,-9.54,4555,"广告营销"],["300243","瑞丰高材",13.83,2.29,-15.93,-35.58,20029,"塑料"],["300244","迪安诊断",20.55,1.63,-3.33,1.18,68537,"医疗服务"],["300246","宝莱特",12.35,2.75,-2.37,-18.61,5522,"医疗器械"],["300247","融捷健康",3.26,0.93,-5.22,-11.38,2749,"其他家电Ⅱ"],["300248","新开普",7.82,4.27,-10.1,-3.09,6163,"计算机设备"],["300249","依米康",10.8,2.86,-3.66,-14.02,6041,"计算机设备"],["300250","初灵信息",13.6,3.5,-8.36,-6.01,6546,"IT服务Ⅱ"],["300251","光线传媒",12.15,8.29,3.41,11.68,79520,"影视院线"],["300252","金信诺",8.98,0.45,-9.19,-20.3,10393,"军工电子Ⅱ"],["300253","卫宁健康",6.75,5.3,-7.92,-1.32,31965,"软件开发"],["300254","仟源医药",7.31,-0.81,-9.63,-19.38,4889,""],["300255","常山药业",19.04,-0.21,-1.45,-15.18,25453,"化学制药"],["300256","星星科技",2.44,2.09,-3.56,-5.06,4303,"消费电子"],["300257","开山股份",12.98,3.34,-6.48,-27.2,11949,"通用设备"],["300258","精锻科技",8.62,1.89,-4.55,-5.7,9755,"汽车零部件"],["300259","新天科技",3.4,1.49,-3.13,-14.36,4138,"通用设备"],["300260","新莱应材",39.73,2.13,-9.14,-32.18,39251,"通用设备"],["300261","雅本化学",4.24,1.44,-7.84,-11.51,1931,"农化制品"],["300263","隆华科技",7.24,1.83,-9.73,-28.6,13897,""],["300264","佳创视讯",5.51,5.35,-3.33,-9.67,7844,"IT服务Ⅱ"],["300265","通光线缆",10.08,0.8,-6.58,-16.76,8217,"电网设备"],["300266","兴源环境",1.59,0.63,-9.71,-13.19,2485,"环境治理"],["300267","尔康制药",2.9,1.75,0.69,-9.66,6974,""],["300268","佳沃食品",9.26,0.54,-9.29,-22.34,2458,"农产品加工"],["300269","联建光电",3.94,2.6,-6.84,-17.71,4501,"光学光电子"],["300270","中威电子",8.2,0.99,-11.45,-19.05,4905,"计算机设备"],["300271","华宇软件",5.27,3.94,-11,-8.2,7760,""],["300272","开能健康",4.95,-1.59,-2.75,-16.81,2854,"小家电"],["300274","阳光电源",70.65,8.21,0.56,-12.88,534605,"光伏设备"],["300275","梅安森",8.27,1.97,-2.82,-7.18,3665,"计算机设备"],["300276","三丰智能",6.05,-0.33,-1.79,-2.89,21221,"自动化设备"],["300277","汽轮科技",11.01,0.18,-8.49,-13.39,20587,"其他电源设备Ⅱ"],["300278","华昌达",3.57,0,-5.32,1.71,6920,"自动化设备"],["300279","和晶科技",4.81,0.21,-7.84,-18.99,4068,"家电零部件Ⅱ"],["300281","金明精机",6.15,-2.84,-7.66,-13.26,3656,"专用设备"],["300283","温州宏丰",9.4,2.06,-8.02,-28.63,12780,"电网设备"],["300284","苏交科",4.85,2.54,-6.37,-2.81,5107,"工程咨询服务Ⅱ"],["300285","国瓷材料",38.03,1.96,-11.92,-41.53,113697,"电子化学品Ⅱ"],["300286","安科瑞",18.14,1.8,1.8,-3.25,8914,"电网设备"],["300287","飞利信",3.38,4,-2.87,-4.25,7487,"IT服务Ⅱ"],["300288","朗玛信息",9.3,5.68,-8.11,-3.63,5734,"IT服务Ⅱ"],["300289","利德曼",6.08,3.05,7.8,2.36,18274,"医疗器械"],["300291","百纳千成",5.8,9.43,9.66,19.88,53303,"影视院线"],["300292","吴通控股",4.07,2.52,-0.25,-7.52,10541,"通信服务"],["300293","蓝英装备",12.32,0.98,-3.76,-12.21,2578,"专用设备"],["300294","博雅生物",13.85,1.61,-5.2,-3.75,3857,"生物制品"],["300296","利亚德",5.56,3.35,-17.99,17.8,110051,"光学光电子"],["300298","三诺生物",18.68,3.72,-2.96,15.38,23561,"医疗器械"],["300299","富春股份",5.99,13.45,2.41,12.67,43037,"游戏Ⅱ"],["300300","海峡创新",8.89,-2.2,-6.92,-19.86,49011,"IT服务Ⅱ"],["300302","同有科技",20.73,1.02,-9.12,-20.95,27635,"计算机设备"],["300303","聚飞光电",5.53,1.65,-5.46,-14.24,10877,"光学光电子"],["300304","云意电气",9.51,1.93,-5.75,-19.83,7556,"汽车零部件"],["300305","裕兴股份",5.05,-0.39,-8.99,-21.06,2715,""],["300306","远方信息",9.61,1.48,-6.15,-7.23,2651,"通用设备"],["300307","慈星股份",8.99,2.04,-4.06,28.98,62337,""],["300308","中际旭创",555.55,0.46,-6.55,-31.73,1336582,"通信设备"],["300310","宜通世纪",4.25,3.91,0,0.95,7364,"通信服务"],["300311","任子行",4.77,3.47,-11.19,-23.35,10256,"软件开发"],["300313","天山生物",9.65,0.94,-2.72,-21.37,6163,"养殖业"],["300314","戴维医疗",13.5,0.45,-8.6,4.65,6907,"医疗器械"],["300315","掌趣科技",4.3,7.23,-3.36,10.23,54649,"游戏Ⅱ"],["300316","晶盛机电",32.03,3.22,-1.51,-17.11,18057,"光伏设备"],["300317","珈伟新能",3.49,1.16,-4.66,-16.95,4723,"电力"],["300318","博晖创新",4.41,-0.9,-8.12,-14.7,2285,"生物制品"],["300319","麦捷科技",14.19,1.07,-7.79,-24.47,49910,"元件"],["300320","海达股份",7.4,0.54,-5.01,-8.53,1901,"橡胶"],["300321","同大股份",26.48,-5.16,-10.55,-19.78,8093,"化学制品"],["300322","硕贝德",14.02,2.94,-7.71,-14.27,14584,"消费电子"],["300323","华灿光电",7.37,1.52,-10.35,-32.72,19936,"光学光电子"],["300324","旋极信息",3.13,2.62,-9.54,-18.06,7265,""],["300327","中颖电子",20.86,0.97,-7.82,-17.81,12780,""],["300328","宜安科技",10.8,-1.82,-5.35,-12.76,18003,""],["300329","海伦钢琴",10.29,1.48,-6.79,-11.29,1542,"文娱用品"],["300331","苏大维格",30.03,3.2,-6.63,-30.98,19239,"光学光电子"],["300332","天壕能源",4.35,0,-2.46,-9.17,4214,"燃气Ⅱ"],["300333","兆日科技",10.01,4.71,-9.16,-11.17,16031,"计算机设备"],["300334","津膜科技",6.79,-0.59,-8.85,-19.81,2758,"环境治理"],["300335","迪森股份",4.8,1.48,-6.09,-12.29,3594,"电力"],["300337","银邦股份",8.33,0.6,-3.36,-5.98,11281,"工业金属"],["300339","润和软件",30.37,6.19,-12.12,-9.64,46607,"IT服务Ⅱ"],["300340","科恒股份",7.27,0.28,-11.04,-14.5,5290,"电池"],["300341","麦克奥迪",11.96,3.46,-2.61,-5.83,5058,"电网设备"],["300342","天银机电",26.74,1.17,5.57,-11.08,61065,"家电零部件Ⅱ"],["300343","联创股份",4.48,0.45,-6.47,-13.35,2545,"化学制品"],["300345","华民股份",5.5,1.1,-3.51,-17.17,6198,"光伏设备"],["300346","南大光电",37.79,3.34,-6.58,-27.56,56843,"电子化学品Ⅱ"],["300347","泰格医药",49.77,0.2,-0.56,-12.27,36605,"医疗服务"],["300348","长亮科技",8.67,7.17,-8.35,-5.56,14684,""],["300349","金卡智能",8.7,1.99,-9.75,-13.86,3289,"通用设备"],["300350","华鹏飞",4.39,0.92,-6.38,-5.78,7771,"物流"],["300351","永贵电器",11.8,2.25,-5.45,-12.28,5522,""],["300353","东土科技",14.78,1.86,-10.32,-9.33,16100,"通信设备"],["300354","东华测试",26.43,1.03,-9.77,-4.96,9769,"通用设备"],["300355","蒙草生态",2.46,1.65,-6.82,-9.23,2714,"基础建设"],["300357","我武生物",21.5,0.19,2.38,8.04,15274,"生物制品"],["300358","楚天科技",9.17,-0.54,2.81,-4.88,28853,"医疗器械"],["300359","全通教育",3.68,3.37,-6.12,-9.36,3360,"教育"],["300360","炬华科技",11.32,1.98,1.52,4.14,6566,"电网设备"],["300363","博腾股份",23.01,-2.09,9.57,-3.72,36104,"医疗服务"],["300364","中文在线",24.29,9.81,3.68,4.8,184476,"数字媒体"],["300365","恒华科技",3.9,1.3,-9.93,-12.36,3358,"软件开发"],["300368","汇金股份",8.24,7.71,-4.3,-11.21,31749,"计算机设备"],["300369","绿盟科技",10.01,5.81,-15.78,11.51,68985,"软件开发"],["300370","安控科技",1.87,0.54,-5.58,-11.43,2977,"通用设备"],["300371","汇中股份",8.68,0.35,-6.46,-14.05,1467,"通用设备"],["300373","扬杰科技",72.36,2.77,-1.75,-14.86,44497,"半导体"],["300374","中铁装配",9.26,0.43,-6.38,-7.78,1797,"基础建设"],["300375","鹏翎股份",3.69,0.27,-5.63,-8.89,2863,"汽车零部件"],["300376","易事特",3.87,1.84,-3.01,-4.68,5456,"其他电源设备Ⅱ"],["300377","赢时胜",12.88,17.63,1.65,-1.9,71682,"软件开发"],["300378","鼎捷数智",35.88,7.43,-17.75,-5.59,68927,"软件开发"],["300380","安硕信息",26.41,10.27,-3.79,-2.98,12986,"软件开发"],["300381","溢多利",5.29,3.93,1.93,-6.54,4404,"化学制药"],["300382","斯莱克",10.42,0.29,-11.01,-29,18042,""],["300383","光环新网",9.51,4.39,-8.48,-12.76,26369,"通信服务"],["300384","三联虹普",10.87,1.68,-6.62,-8.12,1703,"专业工程"],["300386","飞天诚信",10.53,6.8,-10.24,-0.38,8316,"计算机设备"],["300387","富邦科技",6.54,0.31,-6.7,-11.02,1943,""],["300388","节能国祯",6.26,1.13,-1.88,-5.72,1922,"环境治理"],["300389","艾比森",11.9,2.67,-12.18,-6.74,7319,"光学光电子"],["300390","天华新能",34.02,1.13,-9.59,-29.08,58844,"电池"],["300393","中来股份",5.04,1.41,-2.51,-13.4,10223,"光伏设备"],["300394","天孚通信",142.04,-4.03,-27.91,-41.99,502338,"通信设备"],["300395","菲利华",65.51,4.22,-12.93,-25.96,78033,"航空装备Ⅱ"],["300397","天和防务",8.9,1.83,-9.37,-21.1,7923,"军工电子Ⅱ"],["300398","飞凯材料",27.63,4.9,6.3,-22.22,86317,"电子化学品Ⅱ"],["300399","天利科技",17.65,9.49,-4.23,-6.71,15155,"IT服务Ⅱ"],["300400","劲拓股份",21.67,0.32,-15.16,-34.65,15267,"自动化设备"],["300401","花园生物",11.89,0.59,-4.73,-21.98,9722,"化学制药"],["300402","宝色股份",12.64,-1.4,-9.27,-12.66,2622,"通用设备"],["300403","汉宇集团",8.25,0.73,-5.83,-5.5,10560,"家电零部件Ⅱ"],["300404","博济医药",11.56,0.17,5.02,-17.71,29779,"医疗服务"],["300405","科隆股份",4.58,-0.43,-11.22,-20.31,4564,"化学制品"],["300406","九强生物",12.63,1.36,3.02,6.4,8677,"医疗器械"],["300407","凯发电气",10.17,0.59,-3.51,-2.12,3890,"电网设备"],["300408","三环集团",75.92,-4.18,-7.93,-34.19,338568,"元件"],["300409","道氏技术",12.73,-1.24,-12.21,-21.95,24580,"电池"],["300410","正业科技",6.99,-0.14,-7.17,-16.49,7903,"电池"],["300411","金盾股份",7.67,1.86,-3.4,-5.78,7206,"专用设备"],["300412","迦南科技",3.8,-0.26,-8.21,-15.37,3532,""],["300413","芒果超媒",26.76,20,10.76,42.64,185966,"数字媒体"],["300414","中光防雷",9.59,0.84,-4.58,-9.1,2873,""],["300415","伊之密",17.62,0,-2.98,-6.43,6641,"专用设备"],["300416","苏试试验",12.15,0,-4.56,-11.32,10985,"专业服务"],["300417","南华仪器",9.87,1.23,-6.79,-17.93,4957,"通用设备"],["300418","昆仑万维",35.21,5.89,-12.04,-12.93,106764,"数字媒体"],["300420","五洋自控",6,-0.33,0,-19.35,40433,"通用设备"],["300421","力星股份",16.51,0.79,-1.96,-4.07,26781,"通用设备"],["300422","博世科",3.4,0.29,-8.63,-16.09,1490,"环境治理"],["300423","昇辉科技",4.57,-0.87,-8.4,-14.07,3186,"电网设备"],["300424","航新科技",11.33,0.53,-4.79,-13.18,4843,"航空装备Ⅱ"],["300425","中建环能",3.65,-0.82,-4.95,-8.75,2701,"环境治理"],["300426","华智数媒",7.31,13.33,2.64,-2.25,13106,""],["300427","红相股份",4.97,0.81,-7.45,-17.72,5825,"电网设备"],["300428","立中集团",21.2,-1.62,12.06,11.23,24401,"汽车零部件"],["300429","强力新材",8.23,1.98,-8.87,-25.81,6985,"电子化学品Ⅱ"],["300432","富临精工",13.63,-0.15,-2.71,8,70322,"电池"],["300433","蓝思科技",25.48,-0.39,-8.94,-19.17,92527,"消费电子"],["300434","金石亚药",12.53,0.97,1.78,-0.24,30253,""],["300435","中泰股份",12.25,0.25,-15.74,-21.31,6027,"专用设备"],["300436","广生堂",73.44,1.38,-1.66,-12.06,13236,"化学制药"],["300437","清水源",9.25,0.33,-5.34,-12.36,3322,"环境治理"],["300438","鹏辉能源",36.93,4.62,-6.46,-21.18,73496,"电池"],["300439","美康生物",10.22,7.69,8.27,-0.97,14418,"医疗器械"],["300440","运达科技",17.9,1.7,6.62,10.51,13226,""],["300441","鲍斯股份",6.48,-0.15,-4.29,-7.7,2119,"通用设备"],["300442","润泽科技",52.5,3.02,-8.7,-19.34,72094,"通信服务"],["300443","金雷股份",17.22,1,-0.23,-17.68,7102,"风电设备"],["300444","双杰电气",7.04,1,-11.78,-16.49,8969,"电网设备"],["300445","康斯特",16.25,-0.12,-4.53,-12.94,3039,"通用设备"],["300446","航天智造",11.38,-0.26,-3.4,-8.08,7824,"汽车零部件"],["300447","全信股份",12.62,0.4,-4.46,-8.01,5576,"军工电子Ⅱ"],["300448","浩云科技",4.78,3.91,-8.64,-12.5,6283,"IT服务Ⅱ"],["300449","汉邦高科",5.96,1.71,-7.88,-10.51,3004,"计算机设备"],["300450","先导智能",30.67,0.72,-0.49,-1.63,133211,"电池"],["300451","创业慧康",3.38,4.64,-8.42,-1.75,8446,"软件开发"],["300452","山河药辅",11.38,0.44,-2.82,-14.19,3608,"化学制药"],["300453","三鑫医疗",9.39,0.97,-0.85,3.76,4802,""],["300454","深信服",126.49,3.05,-12.98,-9.33,93848,"软件开发"],["300455","航天智装",16.52,-0.36,1.35,1.1,22612,"计算机设备"],["300456","赛微电子",23.66,1.11,-15.28,-32.44,37269,"半导体"],["300457","赢合科技",18.03,1.63,-5.99,-10.95,17952,"电池"],["300458","全志科技",24.77,0.04,-13.39,-23.24,59270,"半导体"],["300459","汤姆猫",3.67,7.94,-1.88,6.4,52477,"游戏Ⅱ"],["300461","田中精机",42.6,2.4,30.91,20.9,58938,"自动化设备"],["300463","迈克生物",8.99,0.11,-4.26,-3.33,3166,"医疗器械"],["300464","星徽股份",6.65,-0.89,-8.39,-36.02,4645,"互联网电商"],["300465","高伟达",10.22,5.69,-6.75,-6.41,9983,""],["300466","赛摩智能",7.86,2.75,-8.09,11.84,10295,"通用设备"],["300467","迅游科技",29.06,4.16,-5.96,-10.18,7389,"游戏Ⅱ"],["300468","四方精创",18.57,6.72,-4.92,-10.51,39077,"软件开发"],["300469","信息发展",46.08,3.13,-6.71,-0.95,20570,"软件开发"],["300470","中密控股",27.79,0.8,1.05,4.63,4985,"通用设备"],["300471","厚普股份",9.25,3.24,-4.15,-5.23,4443,"专用设备"],["300473","德尔股份",36.85,-3.46,-5.33,1.97,35412,"汽车零部件"],["300474","景嘉微",44.49,-1.13,-14.27,-14.53,46099,"军工电子Ⅱ"],["300475","香农芯创",94.44,0.44,-13.46,-40.9,141647,"其他电子Ⅱ"],["300476","胜宏科技",133.44,-4.03,-28.99,-37.47,514685,"元件"],["300478","杭州高新",30.64,1.49,0.59,-10.01,6056,"塑料"],["300479","神思电子",13.43,2.91,-11.98,-8.69,6140,"计算机设备"],["300480","光力科技",24.16,1.13,-11.6,-19.58,15129,"专用设备"],["300481","濮阳惠成",12.34,2.83,-2.3,-8.73,9107,"电子化学品Ⅱ"],["300482","万孚生物",15.83,-0.94,-2.82,-3.36,7925,""],["300483","首华燃气",20.35,-0.15,-5.39,-11.28,12668,""],["300484","蓝海华腾",12.14,0.91,-11.85,-5.9,4890,"自动化设备"],["300485","赛升药业",7.64,-0.39,-3.66,-10.02,2676,"生物制品"],["300486","东杰智能",16.62,-1.36,-11.84,-2.58,14138,"自动化设备"],["300487","蓝晓科技",62.32,-0.83,-0.86,-6.91,26755,"塑料"],["300488","恒锋工具",36.46,2.01,9.18,-0.36,26920,"通用设备"],["300489","光智科技",181.69,-3.25,-13.4,-29.48,179266,"光学光电子"],["300490","华自科技",8.23,1.11,-9.18,-19.19,9145,"电网设备"],["300491","通合科技",21.16,2.47,-9.95,-38.94,15602,"其他电源设备Ⅱ"],["300492","华图山鼎",17.85,5.62,-15.69,-13.57,7644,""],["300493","润欣科技",10.92,6.85,-11.08,-14.16,14876,"其他电子Ⅱ"],["300494","盛天网络",10.27,7.31,3.74,31.41,30262,"游戏Ⅱ"],["300496","中科创达",54.56,1.28,-6.59,2.52,41117,"IT服务Ⅱ"],["300497","富祥股份",13.38,0.75,-4.08,-23.44,20978,""],["300498","温氏股份",15.97,1.91,0.76,7.04,57370,"养殖业"],["300499","高澜股份",23.72,0.89,-9.33,-29.22,25907,""],["300500","启迪设计",7.94,0.13,-9.27,-18.42,2541,"工程咨询服务Ⅱ"],["300501","海顺新材",9.89,-0.8,-7.58,-5.45,3619,"包装印刷"],["300502","新易盛",193.72,-1.16,-23.11,-51.58,1121351,"通信设备"],["300503","昊志机电",58.7,-0.68,-6.62,-5.05,104890,"通用设备"],["300504","天邑股份",17.14,6.79,16.28,-1.04,39211,"通信设备"],["300505","川金诺",16.06,3.01,-5.19,-15.25,7911,"农化制品"],["300506","名家汇",3.33,0.91,-12.17,-29.36,4898,"装修装饰Ⅱ"],["300507","苏奥传感",5.46,0.74,-6.19,-12.92,6505,"汽车零部件"],["300508","维宏股份",40.9,11.75,5.94,10.82,30366,"计算机设备"],["300509","新美星",7.48,-0.66,-9.55,-16.33,3276,"专用设备"],["300510","金冠股份",3.05,1.67,-6.46,-10.32,3208,"电网设备"],["300511","雪榕生物",3.97,0,-6.81,-16.42,3437,"种植业"],["300512","中亚股份",6.38,0,-8.84,-13.88,2932,"专用设备"],["300513","恒实科技",6.12,1.16,-13.8,-16.62,4065,"通信服务"],["300514","友讯达",8.68,1.64,-9.3,-14.14,2863,"电网设备"],["300515","三德科技",15.03,1.01,-5.42,-8.02,4179,""],["300516","久之洋",31.85,-3.66,0.47,-6.56,40248,""],["300517","海波重科",8.59,-1.15,-14.07,-24.67,3117,""],["300518","新迅达",19.76,0.3,-5.86,-23.34,8988,"互联网电商"],["300519","新光药业",14.03,1.01,-9.3,-4.1,4004,"中药Ⅱ"],["300520","科大国创",21.12,6.24,-7.09,-6.55,18516,"软件开发"],["300521","爱司凯",19.71,-1.35,-5.65,-17.94,5804,""],["300522","世名科技",11.05,2.79,-9.35,-21.85,9573,"化学制品"],["300523","辰安科技",18.57,0.92,-10.12,-15.09,2831,"IT服务Ⅱ"],["300525","博思软件",7.38,5.43,-8.66,-3.91,11790,"软件开发"],["300527","中船应急",6.53,0.31,-11.64,-20.17,4350,""],["300528","幸福蓝海",12.36,5.64,1.73,-7.42,10066,""],["300529","健帆生物",18.74,5.94,20.06,24.87,40734,"医疗器械"],["300530","领湃科技",23.52,6.23,-4.41,26.53,24274,"电池"],["300531","优博讯",14.53,4.83,-5.1,-2.68,10735,""],["300532","今天国际",7.66,6.09,3.93,4.08,19553,"IT服务Ⅱ"],["300533","冰川网络",15.49,11.28,4.25,13.11,26567,"游戏Ⅱ"],["300534","陇神戎发",9.72,1.57,-3.67,-25.23,15147,"中药Ⅱ"],["300535","达威股份",12.38,-1.04,-12.51,-20.89,2496,"化学制品"],["300536","农尚环境",7.57,2.71,-9.24,-7.47,4473,"IT服务Ⅱ"],["300537","广信材料",17.09,2.52,0.53,-16.14,11172,"电子化学品Ⅱ"],["300538","同益股份",11.1,-1.86,-12.11,-22.43,4834,"塑料"],["300539","横河精密",18.59,0.43,13.48,7.02,32654,"塑料"],["300540","蜀道装备",19.12,1.22,-12.65,-24.69,9385,""],["300541","先进数通",8.69,2.72,-7.45,-5.95,3951,"IT服务Ⅱ"],["300542","新晨科技",10.73,4.58,-13.26,-12.19,5273,"软件开发"],["300543","朗科智能",6.96,0.72,-6.71,-10.9,3482,"家电零部件Ⅱ"],["300545","联得装备",20.48,1.39,-9.07,-23.49,6750,"光学光电子"],["300546","雄帝科技",15.23,5.62,-7.93,-7.65,5492,"计算机设备"],["300547","川环科技",20.17,2.23,-3.59,-14.87,6254,"汽车零部件"],["300548","长芯博创",124.24,-1.46,-21.56,-41.67,134226,"通信设备"],["300549","优德精密",13.49,1.05,-5.4,-9.47,8152,"专用设备"],["300550","和仁科技",11.59,3.48,-9.18,-16.52,5395,"软件开发"],["300551","古鳌科技",9.11,2.82,-11.48,-21.42,6750,"计算机设备"],["300552","万集科技",19.17,2.95,-14.84,-2.54,11846,""],["300553","集智股份",36.52,0.94,-10.55,-38.97,10732,""],["300554","三超新材",16.92,-0.18,-11.56,-26.99,3318,"通用设备"],["300556","丝路视觉",19.51,19.99,7.79,23.25,33160,"软件开发"],["300557","理工光科",19.66,1.81,-7.27,-17.64,2684,"通用设备"],["300558","贝达药业",46.06,14.86,9.35,-3.37,104323,"化学制药"],["300559","佳发教育",10.57,2.32,-6.96,-16.65,4622,"软件开发"],["300560","中富通",11.65,1.39,-9.55,-26.82,9063,"通信服务"],["300561","汇金科技",15.82,13.73,6.6,10.31,62220,""],["300562","乐心股份",12.08,-0.41,-5.46,-23.82,10899,"医疗器械"],["300563","神宇股份",18.86,1.84,-9.42,-21.82,4356,"通信设备"],["300564","筑博设计",10.27,1.99,-10.31,-17.51,3397,"工程咨询服务Ⅱ"],["300565","科信技术",8.4,2.44,-7.69,-12.32,5527,"通信设备"],["300566","激智科技",17.52,5.73,-7.49,-27.77,19538,"光学光电子"],["300567","精测电子",104.85,1.13,-17.35,-45.95,77902,"通用设备"],["300568","星源材质",11.84,2.42,-10.23,-26.49,35770,"电池"],["300569","天能重工",4.48,0.67,-2.82,-18.55,3741,"风电设备"],["300570","太辰光",113.26,-3.89,-25.99,-44.07,181974,"通信设备"],["300571","平治信息",23.64,4.6,-7.07,-13.91,11470,"通信服务"],["300572","安车检测",20.31,1.55,-2.31,-12.37,7223,""],["300573","兴齐眼药",33.81,0.71,-2.03,-5.03,15863,"化学制药"],["300575","中旗股份",5.2,1.56,-6.13,-14.31,3992,"农化制品"],["300576","容大感光",22.2,2.87,-3.64,-19.67,15053,"电子化学品Ⅱ"],["300577","开润股份",17.44,0.63,1.93,-6.88,3320,"服装家纺"],["300578","会畅科技",12.3,3.89,-14.88,-19.24,6062,"通信服务"],["300579","数字认证",21.64,5.25,-17.3,-8.59,10028,"软件开发"],["300580","贝斯特",17.17,0.35,-5.56,-5.04,16471,"汽车零部件"],["300581","晨曦航空",10.14,0.7,-5.84,2.42,23419,""],["300582","英飞特",9.4,-0.11,-12.5,-10.5,5153,""],["300583","赛托生物",10.82,-1.64,-13.3,-19.91,5478,"化学制药"],["300584","海辰药业",31.92,0.6,-5.19,7.57,11876,"化学制药"],["300585","奥联电子",10.77,0.09,-9.76,-22.42,4177,""],["300586","美联新材",6.51,0.31,-10.08,-24.65,6295,"塑料"],["300587","天铁科技",3.35,-2.62,-15.4,-24.04,10044,"橡胶"],["300588","熙菱信息",17.4,1.75,-9.21,-17.92,3340,"计算机设备"],["300589","江龙船艇",11.92,1.62,-14.24,-9.7,13397,"航海装备Ⅱ"],["300590","移为通信",8.69,0.93,-20.42,-21.07,7957,"通信设备"],["300591","万里马",5.12,1.79,-7.41,-19.75,4603,"服装家纺"],["300592","华凯易佰",16.16,4.26,-2.59,-16,11919,"互联网电商"],["300593","新雷能",20.31,0.59,-13.29,-32.43,19076,"其他电源设备Ⅱ"],["300595","欧普康视",10.43,1.36,-0.1,4.61,7548,"医疗器械"],["300596","利安隆",39.18,2.11,11.09,0.1,7452,"化学制品"],["300597","吉大通信",6.78,1.65,-9.36,-14.5,2336,""],["300598","诚迈科技",26.86,5.21,-7.95,-11.96,11121,"软件开发"],["300599","雄塑科技",10.26,1.89,-5.43,-30.33,4763,"装修建材"],["300600","国瑞科技",8.42,-0.36,-9.37,-16.73,2746,"航海装备Ⅱ"],["300601","康泰生物",12.1,0.25,-4.42,-5.69,13839,"生物制品"],["300602","飞荣达",27.05,0.67,-9.01,-23.09,38356,"消费电子"],["300603","立昂技术",7.03,2.03,-6.65,-10.23,4202,"通信服务"],["300604","长川科技",165.11,-1.88,-8.42,-33.61,260400,"半导体"],["300605","恒锋信息",8.9,2.65,0,0,5168,"软件开发"],["300606","金太阳",27.78,3.27,-1.14,-15.2,13976,"通用设备"],["300607","拓斯达",28.22,1.15,-6.65,-7.84,52825,"自动化设备"],["300608","思特奇",9.47,6.17,-7.71,-2.17,10839,"软件开发"],["300609","汇纳科技",19.9,4.63,-8.82,-16.9,6263,"IT服务Ⅱ"],["300610","晨化股份",8.89,-0.11,-6.62,-13.61,4177,""],["300611","美力科技",19.32,-9.47,-23.77,-28.85,17527,"汽车零部件"],["300612","宣亚国际",11.87,8.4,-6.54,-1.08,13089,"广告营销"],["300613","富瀚微",66.35,-2.71,0.93,-19.28,126626,"半导体"],["300614","百川畅银",8.36,0.36,-11.25,-18.83,2421,"环境治理"],["300615","欣天科技",10.36,0.1,-6.91,-21.5,5762,"通信设备"],["300616","尚品宅配",9.32,3.9,-23.81,-11.42,10079,"家居用品"],["300617","安靠智电",27.35,1.82,-6.85,-20.1,6514,""],["300618","寒锐钴业",22.6,1.66,-21.76,-25.16,8736,"能源金属"],["300619","金银河",19.42,1.62,-13.04,-17.27,8862,"电池"],["300620","光库科技",195.05,-5.57,-20.59,-23.5,153961,"通信设备"],["300621","维业股份",5.71,-1.55,-10.49,-18.75,2900,"装修装饰Ⅱ"],["300622","博士眼镜",14.99,6.69,-0.4,1.63,16029,""],["300623","捷捷微电",25.92,3.1,-3.75,-21.57,31013,"半导体"],["300624","万兴科技",44.4,8.4,-11.27,-5.49,38739,"软件开发"],["300625","三雄极光",8.49,0.59,-9.58,-14.59,1177,"照明设备Ⅱ"],["300626","华瑞股份",25.4,3.34,1.03,-11.27,6736,"电机Ⅱ"],["300627","华测导航",20.43,1.14,-4.88,-21.38,14158,"通信设备"],["300628","亿联网络",36.12,-2.06,-5,-12.17,25410,"通信设备"],["300629","新劲刚",18.04,-0.77,1.41,-2.7,21388,"军工电子Ⅱ"],["300631","久吾高科",19.62,0.1,-2.34,-5.95,4535,"环保设备Ⅱ"],["300632","光莆股份",13.02,1.72,-8.5,-26.96,7729,"光学光电子"],["300633","开立医疗",21.68,0.37,-0.5,12.39,10370,"医疗器械"],["300634","彩讯股份",18.39,6.06,-11.88,-10.81,15893,"IT服务Ⅱ"],["300635","中达安",9,-0.33,-13.22,-23.42,4825,"工程咨询服务Ⅱ"],["300636","同和药业",6.45,-0.77,-1.37,-8.5,2825,"化学制药"],["300637","扬帆新材",9.91,9.5,7.02,6.22,27495,"化学制品"],["300638","广和通",17.71,5.73,-11.88,-11.27,27551,"通信设备"],["300639","凯普生物",5.65,-1.4,-3.09,-10.17,7557,"医疗器械"],["300640","德艺文创",5.06,0.8,-7.17,-19.33,3651,"家居用品"],["300641","正丹股份",12.13,2.97,-2.8,-6.55,3402,"化学制品"],["300642","透景生命",15.78,-0.32,-8.68,-22.29,12666,"医疗器械"],["300643","万通智控",16.39,-1.21,-6.94,-4.88,4686,"汽车零部件"],["300644","南京聚隆",17.6,-0.56,-8.34,-14.74,3779,""],["300645","正元智慧",12.3,3.1,-6.52,-11.16,5053,"计算机设备"],["300647","超频三",6.24,1.13,-14.4,-34.45,14308,"消费电子"],["300648","星云股份",26.87,-1.21,-14.33,-28.33,6520,"电池"],["300649","杭州园林",23.63,4.93,0.47,-11.36,7403,""],["300650","太龙股份",9.68,0.73,-9.19,-20.39,3690,"其他电子Ⅱ"],["300651","金陵体育",14.28,1.71,-4.74,-10.59,3058,"文娱用品"],["300652","雷迪克",26.74,-0.82,-5.25,-3.57,9940,"汽车零部件"],["300653","正海生物",13.83,-0.14,-7.5,-11.41,1654,"医疗器械"],["300654","世纪天鸿",10.18,-0.1,-1.74,9.46,11558,"出版"],["300655","晶瑞电材",9.73,2.31,-6.08,-23.98,17382,"电子化学品Ⅱ"],["300656","民德电子",19.92,0,-15.68,-29.68,10626,"其他电子Ⅱ"],["300657","弘信电子",27.59,3.33,-13.03,-17.53,35138,"元件"],["300658","延江股份",7.71,0.39,-10.36,-23.91,4588,"个护用品"],["300659","中孚信息",9.56,3.91,-13.04,-17.76,5427,"计算机设备"],["300660","江苏雷利",23.53,0.26,-3.96,0.43,26003,"电机Ⅱ"],["300661","圣邦股份",78.81,-3.22,-9.91,-32.62,105520,"半导体"],["300662","科锐国际",19.31,3.54,-2.53,-4.79,3944,"专业服务"],["300663","科蓝软件",6.77,6.61,-9.13,-9.01,12165,"软件开发"],["300664","鹏鹞环保",4.2,-0.47,-6.03,-7.88,2979,"环境治理"],["300665","飞鹿股份",6.79,-0.29,-10.78,-21.59,3645,"化学制品"],["300666","江丰电子",162.75,4.27,1.52,-30.11,155039,"半导体"],["300667","必创科技",14.36,4.13,3.91,-1.24,13499,"通用设备"],["300668","杰恩股份",22.98,0.75,-13.61,-27.12,4519,"工程咨询服务Ⅱ"],["300669","沪宁股份",21.15,0.24,-7.32,-14.65,2953,"专用设备"],["300670","大烨智能",5.51,-0.36,-7.86,-23.79,4002,"电网设备"],["300671","富满微",35.77,1.19,-11.67,-37.1,40216,"半导体"],["300672","国科微",119.02,2.93,-10.2,-32.27,77576,"半导体"],["300673","佩蒂股份",11.85,0.85,-6.77,-19.51,2188,"饲料"],["300674","宇信科技",14.47,8.63,-8.02,-8.72,30266,"IT服务Ⅱ"],["300675","建科院",11.45,0.09,-10.27,-17.8,2990,"工程咨询服务Ⅱ"],["300676","华大基因",37.35,1.16,-6.43,-16.14,27152,"医疗服务"],["300677","英科医疗",42.04,-2.41,-3.74,-13.33,31643,"医疗器械"],["300678","中科信息",21.37,3.69,-4.52,3.34,10192,"IT服务Ⅱ"],["300679","电连技术",34.33,-0.78,-3.46,-16.36,30564,"消费电子"],["300680","隆盛科技",18.75,1.74,-4.34,-7.27,16169,""],["300681","英搏尔",15.88,1.28,-15.08,-25.09,12408,""],["300682","朗新科技",8.34,2.58,-7.13,-3.81,8653,"IT服务Ⅱ"],["300683","海特生物",21.79,0.05,-5.02,-12.25,6116,"医疗服务"],["300684","中石科技",72.11,5.49,1.17,-34.03,87648,"电子化学品Ⅱ"],["300685","艾德生物",19.31,1.15,-5.57,-7.39,9767,""],["300686","智动力",10.51,1.06,-15.17,-25.67,7188,""],["300687","赛意信息",26.11,9.66,-6.49,-5.4,43918,"IT服务Ⅱ"],["300688","创业黑马",30.1,6.21,-3.5,-9.13,14101,"教育"],["300689","澄天伟业",41.8,-1.9,-12.81,-29.34,7362,"通信设备"],["300690","双一科技",20.73,1.17,-2.17,-19.9,6113,"风电设备"],["300691","联合光电",13.67,5.89,-9.72,-32.61,12393,"计算机设备"],["300692","中赋科技",7.93,-0.88,-1.12,-10.4,6491,"环境治理"],["300693","盛弘股份",30.56,2.65,-2.61,-14.76,22875,"其他电源设备Ⅱ"],["300694","蠡湖股份",9.32,2.08,-5.97,-12.02,3956,"汽车零部件"],["300695","兆丰股份",50.08,-2.93,0.12,3.18,17347,"汽车零部件"],["300696","爱乐达",15.79,-1.62,-13.39,-18.87,6941,"航空装备Ⅱ"],["300697","电工合金",11.98,1.53,-4.47,-14.68,3574,"工业金属"],["300698","万马科技",19.9,-0.45,-26.26,-24.92,4736,"通信设备"],["300699","光威复材",20.77,1.52,-12.87,-7.97,13158,"航空装备Ⅱ"],["300700","岱勒新材",14.72,0.75,2.36,-12.36,9656,"通用设备"],["300701","森霸传感",8.39,-0.94,-9,-15.17,3216,"光学光电子"],["300702","天宇股份",20.23,2.43,-0.49,-9.08,3061,"化学制药"],["300703","创源股份",11.32,5.2,-7,-17.05,5598,"文娱用品"],["300705","九典制药",10.17,0.69,-4.86,-5.66,2773,"化学制药"],["300706","阿石创",36.15,2.84,-2.64,-24.68,19321,"半导体"],["300707","威唐工业",10.56,0.09,-9.61,-11.87,2832,""],["300708","聚灿光电",7.55,1.34,-5.14,-17.29,7083,""],["300709","精研科技",33.4,0.12,-11.85,-5.82,22074,"消费电子"],["300710","万隆光电",22.7,-0.31,-11.22,-23.54,3037,"通信设备"],["300711","广哈通信",15.22,0.13,-8.47,-10.46,5998,"通信设备"],["300712","永福股份",18.93,-0.94,1.12,-3.9,5744,"专业工程"],["300713","英可瑞",11.23,0.18,-11.13,-15.91,3517,""],["300715","凯伦股份",13.92,4.98,1.68,-1.21,9490,"装修建材"],["300717","华信新材",17.37,2.18,-3.56,-8.68,3664,"塑料"],["300718","长盛轴承",50.76,-1.25,-1.21,-11.14,48297,"通用设备"],["300719","安达维尔",10.32,-0.86,-10.79,-12.23,4317,"航空装备Ⅱ"],["300720","海川智能",44.04,-1.43,-14.88,-24.22,18200,"通用设备"],["300721","怡达股份",15.13,5.29,-9.08,-27.97,9752,"化学制品"],["300722","新余国科",20.51,-1.3,-6.04,-2.24,10717,""],["300723","一品红",28.22,2.02,-6.65,-13.14,8286,"化学制药"],["300724","捷佳伟创",52.75,2.43,2.29,-1.82,31812,"光伏设备"],["300725","药石科技",45.38,1.29,4.1,-11.96,91596,"医疗服务"],["300726","宏达电子",38.67,2.65,-1.55,-26.19,24782,"军工电子Ⅱ"],["300727","润禾材料",23.16,1.22,-6.8,-29.7,4167,"化学制品"],["300729","乐歌股份",10.51,0.86,-2.87,-6.16,2676,"家居用品"],["300730","科创信息",9.36,2.18,-8.56,-16.3,3189,"软件开发"],["300731","科创新源",27.18,0.07,-21.55,-40.47,16771,""],["300732","设研院",4.87,-0.81,-10,-15.77,1956,""],["300733","西菱动力",13.92,6.26,4.11,8.07,8212,"汽车零部件"],["300735","光弘科技",14.3,2.51,-10.85,-18.81,10861,"消费电子"],["300736","百邦科技",25.7,0.71,-11.16,-23.56,6172,"其他电子Ⅱ"],["300737","科顺股份",3.85,0,-8.98,-13.29,4287,"装修建材"],["300738","奥飞数据",15.91,1.73,-9.61,-15.02,27425,"通信服务"],["300739","明阳电路",23.15,4.28,7.03,-17.88,80207,""],["300740","水羊股份",17.03,-5.7,-5.88,-16.6,46169,""],["300741","华宝股份",17.09,2.89,-9.52,-32.94,7513,"化学制品"],["300743","天地数码",12.68,1.44,-7.4,-11.92,3925,""],["300745","欣锐科技",19.34,2.33,-9.76,-26.36,9413,"汽车零部件"],["300746","汉嘉数智",13.31,0.91,-13.78,-11.36,16478,"工程咨询服务Ⅱ"],["300747","锐科激光",40.22,7.8,-5.71,11.57,57261,"自动化设备"],["300748","金力永磁",23.39,-0.59,-6.89,-2.01,32548,"金属新材料"],["300749","顶固集创",16.76,-0.24,-15.83,-24.69,4897,"家居用品"],["300750","宁德时代",243.47,4.53,2.29,-16.63,861560,"电池"],["300751","迈为股份",123.18,3.47,-8.03,-32.51,59826,"光伏设备"],["300752","隆利科技",10.1,4.99,-8.51,-21.46,7208,"光学光电子"],["300753","爱朋医疗",20.18,-2.09,-1.08,-1.61,19304,"医疗器械"],["300755","华致酒行",10.99,2.52,3.2,-1.26,8602,"专业连锁Ⅱ"],["300756","金马游乐",16.21,0.56,-24.35,-47.55,13350,"专用设备"],["300757","罗博特科",289.26,-2.28,-24.76,-45.44,165882,"自动化设备"],["300758","七彩化学",10.1,0.6,-6.22,-8.1,3376,"化学制品"],["300759","康龙化成",42.34,2.34,11.05,-1.9,130666,"医疗服务"],["300760","迈瑞医疗",186.02,2.35,1.21,17.48,150414,"医疗器械"],["300761","立华股份",21.2,3.01,-1.71,1.63,13078,"养殖业"],["300762","上海瀚讯",23.43,1.43,1.96,-6.42,45883,"军工电子Ⅱ"],["300763","锦浪科技",46,4.88,-3.91,-12.04,40325,"光伏设备"],["300765","石药创新",31.38,-3,-27.75,-28.73,32439,"化学制药"],["300766","每日互动",19.38,5.73,-8.6,-8.29,23298,"软件开发"],["300767","震安科技",17.18,-2.77,-3.54,-10.9,8757,"橡胶"],["300768","迪普科技",13.52,5.13,-9.87,-10.05,7860,"软件开发"],["300769","德方纳米",33.9,1.19,-2,-11.15,33218,"电池"],["300770","新媒股份",39.27,3.64,8.15,15.73,40280,"电视广播Ⅱ"],["300771","智莱科技",9.86,-0.4,-15.65,-12.2,3235,"计算机设备"],["300772","运达股份",8.5,-0.35,-2.97,-13.81,6463,"风电设备"],["300773","拉卡拉",14.43,5.79,-1.57,-2.89,56281,"多元金融"],["300774","倍杰特",7.29,0.83,-12.8,-23.26,3462,"环境治理"],["300775","三角防务",17.5,1.8,-8.76,-13.32,13170,"航空装备Ⅱ"],["300776","帝尔激光",74.35,2.55,-9.98,-42.71,29852,"光伏设备"],["300777","中简科技",18.13,1.06,-7.26,-9.71,10557,"航空装备Ⅱ"],["300778","新城市",8.74,-0.11,-10.46,-19.54,1889,"工程咨询服务Ⅱ"],["300779","惠城环保",39.7,-0.15,-17.78,-21.8,20192,"环境治理"],["300780","德恩精工",19.6,-0.61,8.19,3.11,19570,"通用设备"],["300781","因赛集团",25.13,11.69,-10.95,-2.91,18777,"广告营销"],["300782","卓胜微",50.12,0.04,-11.77,-28.63,34510,"半导体"],["300783","三只松鼠",16.8,2.82,-1.76,2.19,13393,"休闲食品"],["300784","利安科技",36.57,0.97,-7.33,-13.39,1219,"消费电子"],["300785","值得买",29.78,9.97,-13.34,-11.4,26815,"数字媒体"],["300786","国林科技",10.94,0.55,-9.29,-22.85,3672,"环保设备Ⅱ"],["300787","海能实业",10.6,1.05,-5.44,-9.32,5031,"消费电子"],["300788","中信出版",28.95,12.87,-0.1,1.19,19305,"出版"],["300789","唐源电气",13.9,-1.77,-10.14,-13.23,2296,"计算机设备"],["300790","宇瞳光学",14.66,1.88,-6.87,-18.97,12605,""],["300791","仙乐健康",16.66,0.24,-2.4,-4.42,1325,"食品加工"],["300792","壹网壹创",22.18,5.97,-11.52,-7.25,16868,""],["300793","佳禾智能",12.02,5.07,1.01,1.44,16153,"消费电子"],["300795","米奥会展",10.31,2.79,-11.55,-19.28,7586,"专业服务"],["300796","贝斯美",5.78,-1.53,-9.97,-16.35,2234,"农化制品"],["300797","钢研纳克",11.52,0.52,-7.84,-11.99,3052,"专业服务"],["300798","锦鸡股份",6.49,2.85,-9.74,-21.43,9171,"化学制品"],["300800","力合科技",7.84,0.51,-7.22,-25.62,2246,""],["300801","泰和科技",17.32,1.52,-7.86,-16.67,3802,"化学制品"],["300802","矩子科技",18.79,1.84,-12.57,-24.97,8285,"自动化设备"],["300803","指南针",43.3,13.32,-16.28,-19.38,169978,"软件开发"],["300804","广康生化",34.42,-0.95,-16.67,-22.34,2527,"农化制品"],["300805","电声股份",7.8,5.55,-11.98,-7.81,7706,"广告营销"],["300806","斯迪克",44,3.72,17.32,-8.89,117721,"塑料"],["300807","天迈科技",29.55,1.55,-8.8,-15.35,2608,"计算机设备"],["300808","久量股份",17.06,7.84,-2.12,-15,4603,"光学光电子"],["300809","华辰装备",19.86,1.22,-10.67,-16.56,9543,"通用设备"],["300810","中科海讯",19.53,-0.46,-14.29,-19.84,4963,"航海装备Ⅱ"],["300811","铂科新材",64.95,0.64,-4.6,-16.76,55016,"金属新材料"],["300812","易天股份",14.7,1.17,-5.53,-22.66,4928,"消费电子"],["300813","泰林生物",18.56,0.87,-6.83,-16.14,3178,"专用设备"],["300814","中富电路",94.01,0.98,-4.84,-25.78,32763,"元件"],["300815","玉禾田",16.14,2.28,0.81,7.95,10967,"环境治理"],["300816","艾可蓝",43.8,2.74,-2.19,-24.99,8730,"汽车零部件"],["300817","双飞集团",16,-0.12,-5.44,-8.84,9609,"通用设备"],["300818","耐普矿机",13.56,-2.59,-6.23,-14.25,4789,"通用设备"],["300819","聚杰微纤",32.65,1.02,-8.7,-27.67,5452,"纺织制造"],["300820","英杰电气",49.14,7.29,-0.73,-27.02,33094,"其他电源设备Ⅱ"],["300821","东岳硅材",13.06,1.79,-22.85,-10.85,58045,"化学制品"],["300822","贝仕达克",9.28,1.42,-10.16,-17.58,2108,""],["300823","建科智能",12.29,0.49,-8.96,-15.53,4116,"专用设备"],["300824","北鼎股份",7.1,1.43,-6.33,-12.13,2674,"小家电"],["300825","阿尔特",10.32,3.1,-15.03,-11.6,16936,""],["300826","测绘股份",12.54,-0.63,-10.68,-13.63,1701,"工程咨询服务Ⅱ"],["300827","上能电气",26.62,4.39,10.69,8.17,41015,"光伏设备"],["300828","锐新科技",13.72,1.7,-4.46,-23.89,4670,"通用设备"],["300829","金丹科技",24.29,-0.21,7.35,6.83,48628,""],["300830","金现代",7.21,3.59,-10.32,-8.39,6124,"软件开发"],["300832","新产业",59.98,-3.05,-3.26,20.8,30325,"医疗器械"],["300833","浩洋股份",39.27,2.91,-4.82,-11.57,3065,"专用设备"],["300834","星辉环材",34.85,9.08,-5.3,-8.91,7373,"塑料"],["300835","龙磁科技",121.29,-4.5,-18.57,-34.72,22404,"金属新材料"],["300836","佰奥智能",37.33,-1.24,-16.38,-31.27,5038,"专用设备"],["300837","浙矿股份",18.04,-1.26,-9.47,-18.79,3627,""],["300838","浙江力诺",12.14,-0.08,-8.37,-15.09,4112,"通用设备"],["300839","博汇股份",16.72,-6.17,-12.41,33.09,50588,"炼化及贸易"],["300840","酷特智能",14.6,4.43,-11.14,-21.26,11535,"服装家纺"],["300841","康华生物",48.56,1.51,-0.43,-11.32,6464,"生物制品"],["300842","帝科股份",43.24,0.79,-15.95,-28.5,19795,""],["300843","胜蓝股份",78.53,1.78,-11.97,-32.68,27678,"消费电子"],["300844","山水比德",19.86,2.06,-12.79,-19.59,3354,""],["300845","捷安高科",13.08,1.55,0.93,-9.55,11195,"计算机设备"],["300846","首都在线",15.89,5.51,-8.36,-14.65,24090,"IT服务Ⅱ"],["300847","中船汉光",13.05,0.77,-7.19,-11.11,3003,"计算机设备"],["300848","美瑞新材",9.57,-1.03,-7.44,-12.11,1832,"化学制品"],["300849","锦盛新材",18.01,4.71,-7.12,-16.19,5177,"化妆品"],["300850","新强联",21.87,1.44,-11.13,-27.63,20897,"风电设备"],["300851","交大思诺",20.81,0.48,-7.76,-16.51,2295,""],["300852","四会富仕",52.48,0.31,-9.15,-22.63,59559,"元件"],["300853","申昊科技",26.3,3.54,-8.43,-9.47,11979,"电网设备"],["300854","中兰环保",12.07,0.17,-10.06,-18.99,3542,"环境治理"],["300855","图南股份",30.02,5.15,4.56,-10.88,26792,"金属新材料"],["300856","科思股份",10.29,-0.87,0.1,-0.1,4563,""],["300857","协创数据",147.54,1.01,-22.33,-40.01,200875,"消费电子"],["300858","科拓生物",13.12,0.92,-6.08,-10.08,2438,"化学制品"],["300859","西域旅游",21.14,3.63,0.76,-8.32,4892,"旅游及景区"],["300860","锋尚文化",31.41,2.51,-3.39,10.19,11250,"专业服务"],["300861","美畅股份",13.03,2.6,-7.59,-14.62,7688,"通用设备"],["300862","蓝盾光电",30.94,6.8,-8.64,-34.77,45688,"通用设备"],["300863","卡倍亿",31.25,-0.73,0.13,-17.64,12487,""],["300864","南大环境",23.1,5.87,0.92,-7.13,6305,"环境治理"],["300865","大宏立",22.55,0.58,-6.99,-21.65,3990,"专用设备"],["300866","安克创新",102.19,-5.51,-14.06,-15.12,59243,"消费电子"],["300867","圣元环保",15.67,-0.63,0.38,-7.06,5017,"环境治理"],["300868","杰美特",48.16,1.22,-12.05,-37.9,13607,"消费电子"],["300869","康泰医学",9.79,0.2,-5.5,-13.74,2547,"医疗器械"],["300870","欧陆通",97.92,1.49,-18.34,-46.2,47030,"其他电源设备Ⅱ"],["300871","回盛生物",16.82,1.45,-4.59,-18.7,4091,"动物保健Ⅱ"],["300872","天阳科技",15.67,14.21,2.82,5.51,56717,""],["300873","海晨股份",11.34,1.8,-7.94,-20.45,6744,"物流"],["300875","捷强装备",27.44,0.33,-6.76,-11.43,4663,"地面兵装Ⅱ"],["300876","蒙泰高新",12.06,0.58,-12.24,-21.4,3401,""],["300877","金春股份",25.77,0.66,4.93,-2.13,2701,""],["300878","维康药业",27.92,1.71,-2.32,-6.68,3303,"中药Ⅱ"],["300879","大叶股份",14.99,-0.27,-11,-13.57,7454,"专用设备"],["300880","迦南智能",15.12,1.75,-6.15,-17.06,2469,"电网设备"],["300881","盛德鑫泰",24.3,-0.57,-8.24,-17.86,1801,"特钢Ⅱ"],["300882","万胜智能",11.2,0.63,-8.2,-14.31,2737,"电网设备"],["300883","龙利得",5.24,-2.06,-7.75,-17.09,4071,"包装印刷"],["300884","狄耐克",9.22,-1.39,-16.5,-22.8,10910,"计算机设备"],["300885","海昌新材",17.13,-0.46,-4.08,-7.6,7865,"通用设备"],["300886","华业香料",21.71,1.35,-7.47,-7.86,3524,"化学制品"],["300887","谱尼测试",6.07,0.17,-8.72,-12.66,4720,"专业服务"],["300888","稳健医疗",29.94,3.06,-3.3,2.26,9794,"个护用品"],["300889","爱克股份",16.78,-1,-6.26,-21.48,7078,"光学光电子"],["300890","翔丰华",25.39,1.12,-0.94,-0.28,12241,"电池"],["300891","惠云钛业",5.85,-0.51,-13.84,-22,3202,"化学原料"],["300892","品渥食品",22.77,6.65,4.5,1.43,20110,"饮料乳品"],["300893","松原安全",14.84,4.8,-5.2,12.06,12985,""],["300894","火星人",9.13,4.94,-1.19,-8.17,7611,"厨卫电器"],["300895","铜牛信息",42.15,0.77,-9.18,-28.84,9574,"IT服务Ⅱ"],["300896","爱美客",86.03,-1.4,-16.14,-6.25,24349,"医疗美容"],["300897","山科智能",13.7,-0.22,-5.84,-18.45,2076,"通用设备"],["300898","熊猫乳品",19.54,3.17,-2.59,-3.36,7979,"饮料乳品"],["300899","上海凯鑫",23.33,-0.38,-11.77,-20.58,3266,"环境治理"],["300900","广联航空",21.54,0.19,5.07,-0.46,48175,"航空装备Ⅱ"],["300901","中胤时尚",14.88,1.22,-9.27,-11.12,3604,"服装家纺"],["300902","国安达",13.43,3.07,-13.91,-24.85,4072,"专用设备"],["300903","科翔股份",71.14,10.36,5.47,-24.63,164595,"元件"],["300904","威力传动",36.71,-0.73,-5.45,-23.62,2943,"风电设备"],["300905","宝丽迪",27.53,0.92,-8.41,-21.19,8641,"化学纤维"],["300906","日月明",24.47,-1.92,-10.14,-13.14,2890,"通用设备"],["300907","康平科技",41.7,2.96,-3.72,-19.11,8687,"电机Ⅱ"],["300908","仲景食品",18.35,-0.11,-0.86,6.25,10381,"调味发酵品Ⅱ"],["300909","汇创达",45.23,-0.15,-8.35,-26.06,11922,""],["300910","瑞丰新材",20.86,-0.1,-17,-23.6,10987,"化学制品"],["300911","亿田智能",22.89,3.11,-29.89,-30.28,33598,"厨卫电器"],["300912","凯龙高科",15.6,0.13,-11.81,-19.75,4744,""],["300913","兆龙互连",28.92,4.97,-1.87,-19.68,28576,"通信设备"],["300915","海融科技",24.31,7.9,4.71,4.17,4278,"饮料乳品"],["300916","朗特智能",27.78,10.81,-19.17,0.62,16489,"消费电子"],["300917","特发服务",27.12,1.19,-7.77,-14.66,13907,""],["300918","南山智尚",11.09,1.84,-4.07,4.03,16139,"纺织制造"],["300919","中伟新材",31.16,1.1,-5.86,-12.96,30122,"电池"],["300920","润阳科技",33.63,10.23,5.72,7.24,34755,"塑料"],["300921","南凌科技",12.8,3.81,-14.04,-18.16,5751,"通信服务"],["300922","天秦装备",14.47,0.42,-7.84,-15.45,3394,"地面兵装Ⅱ"],["300923","研奥股份",19.26,0.73,-10.43,-18.82,2753,"轨交设备Ⅱ"],["300925","法本信息",13.17,5.36,-6.2,-2.88,9224,"软件开发"],["300926","博俊科技",14.97,-0.66,-5.25,-6.49,4676,"汽车零部件"],["300927","江天化学",20.62,1.08,-9.64,-23.07,5604,""],["300928","华安鑫创",19.53,1.51,-12.07,-19.16,3387,"汽车零部件"],["300929","华骐环保",13.09,-1.21,-12.61,-16.35,2473,"环境治理"],["300930","屹通新材",22.63,2.4,-2.67,-11.16,3534,""],["300931","通用电梯",13.14,1.55,-8.74,-22.59,6507,"专用设备"],["300932","三友联众",7.92,-1,-12.01,-26.76,9835,"电网设备"],["300933","中辰股份",5.52,1.85,-6.45,-12.54,4824,""],["300935","盈建科",22.03,3.43,-13.35,-19.12,4111,""],["300936","中英科技",49.09,1.2,-11.38,-31.63,9130,"元件"],["300937","药易购",21.09,-0.57,-8.55,-12.53,2333,"医药商业"],["300938","信测标准",20.62,1.83,-13.25,-31.97,14434,""],["300939","秋田微",56.1,-2.65,-23.58,-42.07,20288,"光学光电子"],["300940","南极光",10.98,1.67,-9.49,-17.7,3775,"光学光电子"],["300941","创识科技",14.46,8.64,-9.98,-3.48,7471,"计算机设备"],["300942","易瑞生物",5.61,-1.41,-9.06,-13.8,2504,"医疗器械"],["300943","春晖智控",22.94,2.78,-10.49,-30.36,15948,"通用设备"],["300945","曼卡龙",9.59,1.27,-7.6,-13.82,2852,"饰品"],["300946","恒而达",31.85,-0.75,-3.55,-12.41,7239,"通用设备"],["300947","德必集团",12.3,-0.32,-10.48,-19.13,3440,""],["300948","冠中生态",14.09,2.18,-9.87,-22.45,2804,"基础建设"],["300949","奥雅股份",42.33,2.42,19.08,78.48,20931,"基础建设"],["300950","德固特",15.98,-0.44,-8.69,-22.1,1844,"专用设备"],["300951","博硕科技",44.89,4.59,-13.35,-43.31,13563,"消费电子"],["300952","恒辉安防",18.87,3.62,5.52,12.96,23221,"服装家纺"],["300953","震裕科技",85.8,1.63,-0.24,-8.53,63210,"电池"],["300955","嘉亨家化",22.62,-0.88,-12.67,-18.9,3148,"化妆品"],["300956","英力股份",9.2,0.11,-12.64,-16.68,3220,"消费电子"],["300957","贝泰妮",29.11,0.45,-11.07,-10.35,16600,"化妆品"],["300958","建工修复",9.82,-0.3,-9.41,-20.74,2682,"环境治理"],["300959","线上线下",62.98,-0.11,-11.99,-26.78,14278,"通信服务"],["300960","通业科技",15.57,-3.89,-7.34,-18.19,4482,"轨交设备Ⅱ"],["300961","深水海纳",11.72,-1.6,2.9,1.04,14169,"环境治理"],["300962","中金辐照",13.46,3.06,4.75,3.86,6802,"专业服务"],["300963","中洲特材",9.04,-0.77,-10.57,-14.7,3458,"金属新材料"],["300964","本川智能",53.5,1.52,-13.47,-25.57,21423,"元件"],["300965","恒宇信通",36.42,1.17,-7.37,-13.2,2308,"航空装备Ⅱ"],["300966","共同药业",23.89,-0.29,-2.45,-3.52,3678,"化学制药"],["300967","晓鸣股份",14.56,1.25,-7.03,-9.91,5125,"养殖业"],["300968","格林精密",8.38,1.21,-11.32,-12.25,3257,"消费电子"],["300969","恒帅股份",76.41,8.23,13.04,2.43,28419,"汽车零部件"],["300970","华绿生物",11.86,1.54,-9.69,-30.48,6649,""],["300971","博亚精工",15.34,0.59,-5.84,-11.39,2749,"专用设备"],["300972","万辰集团",150.17,5.83,5.91,-3.65,33638,"休闲食品"],["300973","立高食品",23.89,4.92,-5.92,-6.62,7245,"休闲食品"],["300975","商络电子",18.77,0.86,-6.43,-21.53,39075,"元件"],["300976","达瑞电子",47.4,-3.85,-11.24,-17.69,35148,"消费电子"],["300977","深圳瑞捷",15.22,3.47,-11.81,-19.37,3894,"工程咨询服务Ⅱ"],["300978","东箭科技",7.98,0.63,-7.08,-8.47,2270,"汽车零部件"],["300979","华利集团",39.65,-0.97,13.12,16.55,17078,"纺织制造"],["300980","祥源新材",15.69,0.58,0.19,-4.96,33143,"塑料"],["300981","中红医疗",15.13,1.2,-6.65,-18.31,14000,"医疗器械"],["300982","苏文电能",12.63,0.32,-10.18,-11.25,2189,"基础建设"],["300983","尤安设计",32.95,3,0.09,-11.52,2409,"工程咨询服务Ⅱ"],["300984","金沃股份",34.23,-1.24,-4.41,10.81,29094,"通用设备"],["300985","致远新能",27.54,1.55,-4.76,-20.84,3149,"通用设备"],["300986","志特新材",9.46,1.28,-9.13,-14.4,14871,""],["300987","川网传媒",13.53,8.07,-6.35,-3.49,10106,"数字媒体"],["300988","津荣天宇",13.88,0.8,-3.74,-14,3946,"专用设备"],["300989","蕾奥规划",11.31,-0.96,-8.43,-23.29,4331,"工程咨询服务Ⅱ"],["300990","同飞股份",75.92,-2.32,-8.8,-23.08,32901,"通用设备"],["300991","创益通",19.1,0.37,-11,-27.14,3953,"其他电子Ⅱ"],["300992","泰福泵业",20.92,0.87,-8.29,-24.45,4494,"通用设备"],["300993","玉马科技",8.51,0.12,-5.86,-12.45,2554,"家居用品"],["300994","久祺股份",9.87,2.92,-8.35,-13.03,2398,"摩托车及其他"],["300995","奇德新材",20.7,-1.76,-15.43,-20.5,3878,"塑料"],["300996","普联软件",11.34,4.9,-6.9,-5.89,12973,""],["300997","欢乐家",16.73,5.15,3.47,10.67,26194,"饮料乳品"],["300998","宁波方正",25.3,0.44,-7.16,-13.71,4924,"汽车零部件"],["300999","金龙鱼",25.98,3.38,-0.73,7.4,26308,"农产品加工"],["301000","肇民科技",22.96,-0.69,-5.71,-3.24,13697,""],["301001","凯淳股份",22.14,3.02,-10.03,-12.49,3002,"互联网电商"],["301002","崧盛股份",26,4.54,-10.1,-1.1,16612,"电网设备"],["301003","江苏博云",46.04,0.13,-9.29,-17.9,5850,""],["301004","嘉益股份",30.47,4.53,1.16,-20.4,3076,"家居用品"],["301005","超捷股份",56.11,-1.73,7.97,-3.67,73774,"汽车零部件"],["301006","迈拓股份",11.6,-0.51,-9.77,-15.41,2212,"通用设备"],["301007","德迈仕",24.29,-2.06,-11.48,-20.13,5605,"汽车零部件"],["301008","宏昌科技",32.79,0.55,-11.85,-40.81,18360,"家电零部件Ⅱ"],["301009","可靠股份",7.99,0.76,-7.21,-13.26,1333,"个护用品"],["301010","晶雪节能",19.69,0.97,2.55,1.13,18580,"装修建材"],["301011","华立科技",13.87,7.69,-10.79,-10.03,6398,"文娱用品"],["301012","扬电科技",18.78,1.95,-7.21,-15.29,5201,"电网设备"],["301013","利和兴",24,0.59,-10.83,-30.43,24286,"专用设备"],["301015","百洋医药",24.88,-4.6,-0.32,-0.12,45263,"医药商业"],["301016","雷尔伟",11.69,1.21,-11.38,-22.7,2493,"轨交设备Ⅱ"],["301017","漱玉平民",13.95,0.72,-7.21,7.09,7072,"医药商业"],["301018","申菱环境",63.05,6.59,-8.36,-31.32,63145,"通用设备"],["301019","宁波色母",12.88,0.55,-8.52,-17.75,1659,"塑料"],["301020","密封科技",18.72,1.35,-5.26,-17.23,2217,"汽车零部件"],["301021","英诺激光",49.75,3.95,-12.23,-38.73,23448,"自动化设备"],["301022","海泰科",18.69,-0.43,-10.21,-15.59,2063,""],["301023","奕帆传动",27.24,-0.69,-15.48,-5.14,12994,"电机Ⅱ"],["301024","霍普股份",26.26,5.76,-11.51,-21.97,3279,"工程咨询服务Ⅱ"],["301025","读客文化",9.26,6.31,-4.63,-5.79,11281,"出版"],["301026","浩通科技",15.83,2.19,-5.17,-14.32,3852,"小金属"],["301027","华蓝集团",13.87,4.68,-3.96,-26.36,6926,"工程咨询服务Ⅱ"],["301028","鼎熔岩",10.28,0,-11.37,-20.48,2647,"通用设备"],["301029","怡合达",26.91,2.01,2.05,10.26,28413,"自动化设备"],["301031","中熔电气",90.91,3.19,8.77,-3.51,21515,"其他电子Ⅱ"],["301032","新柴股份",8.84,-0.23,-10.62,-14.01,3428,"通用设备"],["301033","迈普医学",52.24,-1.4,-3.52,-3.37,5206,"医疗器械"],["301035","润丰股份",40.53,0.57,-4.48,-16.96,4539,"农化制品"],["301036","双乐股份",18.27,-0.11,-13.26,-18.01,2429,""],["301037","保立佳",10.18,-0.39,-13.51,-22.64,1815,"化学制品"],["301038","深水规院",13.87,0.14,-7.71,-15.16,2780,"工程咨询服务Ⅱ"],["301039","中集车辆",7.1,2.01,-0.84,-2.2,6582,"商用车"],["301040","中环海陆",20.04,0.55,-9.08,-22.64,3644,"风电设备"],["301041","金百泽",27.65,2.41,-11.91,-21.47,22008,""],["301042","安联锐视",24.71,-1.4,-9.87,-15.24,6764,"计算机设备"],["301043","绿岛风",38.06,-0.08,-6.31,-21.37,1862,"通用设备"],["301045","天禄科技",39.99,0.71,-16.6,-39.9,12675,"光学光电子"],["301046","能辉科技",23.75,3.62,-8.35,-29.57,11411,"专业工程"],["301047","义翘神州",116.06,-1.18,7.33,-20.05,73931,"生物制品"],["301048","金鹰重工",9.8,4.7,5.61,9.88,6912,"轨交设备Ⅱ"],["301049","超越科技",16.07,-1.05,-11.75,-21.15,2187,"环境治理"],["301050","雷电微力",24.1,0.92,-7.27,-10.61,7273,"军工电子Ⅱ"],["301051","信濠光电",13.02,6.72,-4.41,-24.7,10505,"消费电子"],["301052","果麦文化",39.06,19.6,24.94,65.9,108318,"出版"],["301053","远信工业",22.76,3.83,-6.42,-34.49,4461,""],["301055","张小泉",24.46,1.7,-10.14,-17.64,2685,"家居用品"],["301056","森赫股份",10.18,0.3,-10.3,-22.04,3907,"专用设备"],["301057","汇隆新材",17.64,-1.4,-22.31,-21.02,4288,"化学纤维"],["301058","中粮科工",7.88,2.6,-4.84,-6.2,2904,"工程咨询服务Ⅱ"],["301059","金三江",10.79,-1.01,-10.54,-17.39,2521,"化学制品"],["301060","兰卫医学",10.3,1.48,-3.6,-11.98,17815,"医疗服务"],["301061","匠心家居",36.53,2.61,5.47,-11.7,6996,"家居用品"],["301062","上海艾录",5.76,-3.19,-6.94,-15.89,5656,"包装印刷"],["301063","海锅股份",15.4,0.52,-9.05,-17,2324,"专用设备"],["301065","本立科技",17.14,0,-6.24,-14.3,2958,"化学制药"],["301066","万事利",10.91,2.83,-10.87,-11.95,4169,"纺织制造"],["301067","显盈科技",22.62,1.39,-10.72,-30.63,3815,"消费电子"],["301068","大地海洋",20.52,-1.72,-2.9,-14.3,8515,"环境治理"],["301069","凯盛新材",17.35,-2.64,6.18,13.1,19809,"化学原料"],["301070","开勒股份",39.21,2.08,-13.24,-39.13,10479,""],["301071","力量钻石",55.05,8.82,12.14,-16.58,75634,"非金属材料Ⅱ"],["301072","中捷精工",41.56,-2.49,-5.73,-8.41,5146,"汽车零部件"],["301073","君亭酒店",15.93,3.91,-1.3,-7.5,5370,"酒店餐饮"],["301075","多瑞医药",45.12,-0.94,-12.29,-29.1,3450,"化学制药"],["301076","新瀚新材",21.42,-2.01,4.58,4.83,21049,"化学制品"],["301077","星华新材",19.43,1.62,-2.7,-9.08,1844,"化学制品"],["301078","孩子王",6.39,3.06,-4.77,-6.72,8345,"专业连锁Ⅱ"],["301079","邵阳液压",34.01,-7.56,31.49,25.83,63595,"工程机械"],["301080","百普赛斯",100.32,-3.07,14.28,-16.72,137985,"生物制品"],["301081","严牌股份",16.31,-0.85,-5.77,-7.16,3644,"环保设备Ⅱ"],["301082","久盛电气",8.24,-0.12,-9.85,-13.72,2796,"电网设备"],["301083","百胜智能",12.53,-1.96,-14.13,-12.2,8951,"专用设备"],["301085","亚康股份",53,3.29,-15.52,-30.56,12933,"IT服务Ⅱ"],["301086","鸿富瀚",119.06,-4.75,-3.73,-24.62,48341,"消费电子"],["301087","可孚医疗",50.16,-0.87,-9.15,-4.73,6958,"医疗器械"],["301088","戎美股份",12.67,1.69,-3.13,-4.81,1287,"服装家纺"],["301089","拓新药业",20.19,0.35,-8.03,-17.4,2467,"化学制药"],["301090","华润材料",5.96,-1.49,-11.34,-13.91,4835,"塑料"],["301091","深城交",15.16,2.29,-18.14,-22.22,9612,"软件开发"],["301092","争光股份",39.9,-1.72,-3.2,-5.69,7512,"塑料"],["301093","华兰股份",46.68,0.54,-6.41,-26.22,17715,"医疗器械"],["301095","广立微",53.41,2.18,-12.65,-24.35,18594,"软件开发"],["301096","百诚医药",43.35,0.67,-6.14,-5.61,8097,"医疗服务"],["301097","天益医疗",34.23,-0.35,0.85,-0.29,3681,"医疗器械"],["301098","金埔园林",6.3,0.32,-12.03,-26.78,3242,"基础建设"],["301099","雅创电子",37.36,1.63,-6.06,-33.87,15578,""],["301100","风光股份",16.44,1.48,0.37,2.05,2492,"化学制品"],["301101","明月镜片",36.62,10.9,-1.05,22.58,33993,"文娱用品"],["301102","兆讯传媒",8.24,4.83,-11.61,-12.92,5203,"广告营销"],["301103","何氏眼科",15.42,0.13,-3.69,-6.26,2324,"医疗服务"],["301105","鸿铭股份",38.24,0.24,-13.85,-20.58,1712,"专用设备"],["301106","骏成科技",15.64,1.1,-7.34,-16.27,2440,"光学光电子"],["301107","瑜欣电子",18.96,0.9,-5.3,-19.44,2415,"通用设备"],["301108","洁雅股份",40.39,-4.06,-15.81,-23.1,8908,"个护用品"],["301109","军信股份",14.52,2.47,9.67,15.61,8992,"环境治理"],["301110","青木科技",32.35,2.73,-20.32,-8.36,7635,"互联网电商"],["301111","粤万年青",16,-0.62,-13.42,-26.03,8000,"中药Ⅱ"],["301112","信邦智能",25.9,2.53,-11.41,-11.98,2991,""],["301113","雅艺科技",14.18,-0.84,-10.6,-19.86,1721,"家居用品"],["301115","联检科技",24.5,-1.96,-14.45,-27.88,6087,"专业服务"],["301116","益客食品",7.87,2.61,-10.06,-14.08,2488,"养殖业"],["301118","恒光股份",18.37,0,-8.35,-20.68,4321,"化学原料"],["301119","正强股份",25.58,-2.44,-15.78,-2.59,9157,"汽车零部件"],["301120","新特电气",10.96,1.11,-13.99,-22.69,4989,""],["301121","紫建电子",33.96,5.11,5.44,-4.24,9142,""],["301122","采纳股份",50.22,1.52,-6.15,-22.36,11700,"医疗器械"],["301123","奕东电子",42.05,1.87,-17.12,-39.68,17398,"消费电子"],["301125","腾亚精工",15.11,10.05,9.57,5.15,13559,"通用设备"],["301126","达嘉维康",8.62,-0.81,-8.4,-16.49,2485,"医药商业"],["301127","武汉天源",13.14,2.02,-2.88,-12.7,11539,"环境治理"],["301128","强瑞技术",66.35,-0.79,-16.57,-38.35,19862,"专用设备"],["301129","瑞纳智能",19.07,2.14,-10.22,-19.48,2290,"通用设备"],["301130","西点药业",23.48,0.99,-10.88,-16.8,4258,"化学制药"],["301131","聚赛龙",28.35,0.11,-9.27,-14.42,2503,"塑料"],["301132","满坤科技",54.24,-3.28,2.62,-16,84968,""],["301133","金钟股份",20.32,4.8,-6.8,-20.67,5079,"汽车零部件"],["301135","瑞德智能",16.53,-0.18,-6.72,-8.32,5109,"家电零部件Ⅱ"],["301136","招标股份",9.66,-0.92,-15.5,-24.31,5049,"工程咨询服务Ⅱ"],["301137","哈焊华通",25.83,0.86,-8.96,-13.53,4568,"通用设备"],["301138","华研精机",23.82,-0.79,-10.48,-16.16,2058,"专用设备"],["301141","中科磁业",33.49,0.87,-5.77,-6.35,2643,"金属新材料"],["301148","嘉戎技术",44.3,-1.23,-10.98,-22.77,3262,"环境治理"],["301149","隆华新材",6.23,-0.32,-16.73,-27.34,5868,"化学制品"],["301150","中一科技",28.75,1.73,-5.43,-31.07,24663,"电池"],["301151","冠龙节能",15.41,-0.96,-13.18,-25.98,6287,"通用设备"],["301152","天力锂能",18.99,6.09,-6.26,-8.03,9008,"电池"],["301153","中科江南",17.62,10.82,-3.98,3.96,13335,"软件开发"],["301155","海力风电",37.81,0.08,2.83,-10.92,12912,""],["301156","美农生物",9.8,-1.61,-9.76,-17.51,3023,""],["301157","华塑科技",55.76,1.22,-5.89,-11.44,1833,"其他电源设备Ⅱ"],["301158","德石股份",11.68,-0.43,-11.25,-17.46,2408,"专用设备"],["301159","三维天地",30.65,7.88,-17.7,-3.16,18487,"软件开发"],["301160","翔楼新材",33.85,-3.29,-3.86,-18.04,9625,""],["301161","唯万密封",23.83,-1.93,-4.41,-18.5,8774,"工程机械"],["301162","国能日新",33.8,1.53,-10.2,-7.7,3861,"软件开发"],["301163","宏德股份",19.51,0.93,-5.08,-17.77,2780,"风电设备"],["301165","锐捷网络",64.51,1.11,-13.27,-37,36288,"通信设备"],["301166","优宁维",29.15,0.17,-2.98,-11.64,5535,"生物制品"],["301167","建研设计",11.4,-0.44,-9.03,-15.63,2021,"工程咨询服务Ⅱ"],["301168","通灵股份",41.53,0.75,0.41,4.18,6478,"光伏设备"],["301169","零点有数",41.1,3.14,-10.21,-19.53,5255,"专业服务"],["301170","锡南科技",19.64,0.67,-7.67,-14.63,1518,"汽车零部件"],["301171","易点天下",28.68,7.54,-6.43,-11,80249,"广告营销"],["301172","君逸数码",14.14,-1.12,-10.19,-19.2,6213,"IT服务Ⅱ"],["301173","毓恬冠佳",27.42,1.18,-8.62,-18.46,1615,"汽车零部件"],["301175","中科环保",5.54,-0.54,4.33,0.36,9285,""],["301176","逸豪新材",37.84,0.88,-7.62,-29.4,21826,"元件"],["301177","迪阿股份",20.71,1.87,-5.09,-9.49,1338,"饰品"],["301178","天亿马",30.26,2.2,-5.84,-13.17,5451,"IT服务Ⅱ"],["301179","泽宇智能",18.31,-2.86,5.6,-5.86,6656,"电网设备"],["301180","万祥科技",11.3,3.67,3.67,-0.88,5727,"消费电子"],["301181","标榜股份",25,6.11,1.34,-1.96,4213,"汽车零部件"],["301182","凯旺科技",42.21,3.43,-6.69,-31.09,8647,"计算机设备"],["301183","东田微",150.06,-1.66,-30.13,-46.93,57274,"光学光电子"],["301185","鸥玛软件",15.49,4.03,-9.32,-9.53,2973,"IT服务Ⅱ"],["301186","超达装备",27.5,3.38,-7.58,-17.1,3437,"汽车零部件"],["301187","欧圣电气",15.74,-6.31,10.32,-0.25,23470,"小家电"],["301188","力诺药包",22.82,1.47,-11.11,-32.67,13563,"医疗器械"],["301189","奥尼电子",48.5,1.7,-12.03,-30.58,15807,"消费电子"],["301190","善水科技",32.66,0.8,-9.89,30.74,23353,""],["301191","菲菱科思",57.2,3.68,-9.56,-27.56,13100,"通信设备"],["301192","泰祥股份",15.96,1.27,-7.61,-18.91,2627,"汽车零部件"],["301193","家联科技",16.05,0.19,-10.91,-28.57,4302,"家居用品"],["301195","北路智控",25.96,4.26,-7.12,-3.24,3203,"软件开发"],["301196","唯科科技",66.72,-11.28,-19.86,-18.92,60780,"塑料"],["301197","工大科雅",22.11,0.82,-12.19,-16.25,2093,""],["301198","喜悦智行",10.08,-1.37,-13.19,-27.34,2270,"包装印刷"],["301199","迈赫股份",17.5,-1.02,-5.96,-2.94,3533,"自动化设备"],["301200","大族数控",137.24,0.74,-12.67,-41.17,45098,"专用设备"],["301201","诚达药业",22.84,-0.17,-8,-22.24,7053,"医疗服务"],["301202","朗威股份",30.43,2.77,-1.24,-16.38,3483,"通信设备"],["301203","国泰环保",28.44,1.97,-8.84,-14.49,1255,""],["301205","联特科技",159.48,1.3,-32.17,-40.1,128061,"通信设备"],["301206","三元生物",21.7,0.46,-8.28,-7.58,1820,""],["301207","华兰疫苗",14.15,1.43,-21.95,-28.46,7455,"生物制品"],["301208","中亦科技",25.59,3.94,-12.67,-14.88,4622,"IT服务Ⅱ"],["301209","联合化学",42.66,-4.26,-16.22,-27.99,5493,""],["301210","金杨精密",31.19,-1.89,10.08,6.55,27352,"电池"],["301211","亨迪药业",10.4,0.87,-3.97,-16.41,5636,"化学制药"],["301212","联盛化学",20.87,-0.62,-11.77,-19.64,1341,"化学制品"],["301213","观想科技",36.74,5.48,-11.4,-14.1,5487,"军工电子Ⅱ"],["301215","中汽股份",5.36,1.9,-1.83,2.68,7349,"汽车服务"],["301216","万凯新材",15.79,-2.89,-6.47,-3.84,30302,"塑料"],["301217","铜冠铜箔",67.39,-0.16,-12.78,-32.88,72393,"电池"],["301218","华是科技",81.44,19.99,35.6,53.08,114301,"IT服务Ⅱ"],["301219","腾远钴业",30.05,1.25,-16.86,-21.87,18202,"能源金属"],["301220","亚香股份",23.99,1.22,-8.45,-19.17,3722,"化学制品"],["301221","光庭信息",26.45,4.55,-6.13,-1.2,5056,"汽车零部件"],["301222","浙江恒威",19.7,1.55,-7.3,-20.96,1895,"电池"],["301223","中荣股份",15.17,1.47,-3.56,-15.36,1260,"包装印刷"],["301225","恒勃股份",64.14,-0.77,5.51,11.12,24985,"汽车零部件"],["301226","祥明智能",29.43,-3.82,-15.97,-20.14,8999,"电机Ⅱ"],["301227","森鹰窗业",19.79,-16.14,-21.87,-36.71,16690,"家居用品"],["301228","实朴检测",38.52,-2.75,-13.07,-25.6,7666,"专业服务"],["301229","纽泰格",9.89,-0.5,-9.85,-16.2,2821,""],["301230","泓博医药",30.1,0.5,2.06,-20.58,38259,"医疗服务"],["301231","荣信文化",27.09,10.03,-5.12,-6.37,15931,"出版"],["301232","飞沃科技",77,-0.09,19.52,-8.61,62427,"风电设备"],["301233","盛帮股份",28.64,1.63,-5.8,-18.45,2661,"汽车零部件"],["301234","五洲医疗",123.86,-6.17,4.27,-3.24,20209,""],["301235","华康洁净",29.18,3.22,-13.49,-31.64,12041,"医疗器械"],["301236","软通动力",32.18,3.94,-10.26,-9.42,30159,"IT服务Ⅱ"],["301237","和顺科技",27.78,2.02,-8.53,-25.6,3050,"塑料"],["301238","瑞泰新材",14.17,1.94,-3.86,-6.89,6472,"电池"],["301239","普瑞眼科",35.83,2.37,-1.54,12.86,11484,"医疗服务"],["301246","宏源药业",15.23,-0.07,-3.42,-10.82,6751,"化学制药"],["301248","杰创智能",42.15,0.43,-15.48,-22.95,17604,""],["301251","威尔高",51.87,4.51,-10.74,-37.25,54848,"元件"],["301252","同星科技",29.81,-1.71,3.83,-21.24,13640,""],["301255","通力科技",18.2,0.66,-7.34,-4.12,4946,"通用设备"],["301256","华融化学",8.09,0.25,-8.69,-17.03,1857,"化学原料"],["301257","普蕊斯",33.73,-0.12,2.49,-16.58,10032,"医疗服务"],["301258","富士莱",22.06,-1.47,-10.77,-16.64,2008,"化学制药"],["301259","艾布鲁",14.39,-0.14,-8.37,-26.15,3755,"环境治理"],["301260","格力博",10.83,-0.37,-11.59,-7.12,3216,"专用设备"],["301261","恒工精密",65.4,2.52,24.91,22.24,44502,"通用设备"],["301262","海看股份",23.16,20,12.05,15.74,51605,"广告营销"],["301263","泰恩康",19.22,1.64,5.72,2.29,5169,"化学制药"],["301265","华新科技",20.76,-0.29,-2.35,-4.24,12869,"环境治理"],["301266","宇邦新材",19.68,1.86,-7.39,-19.34,3708,"光伏设备"],["301267","华厦眼科",14.94,0.27,-2.1,0.07,10645,"医疗服务"],["301268","铭利达",10.23,1.09,-8.09,-12.04,3453,"通用设备"],["301269","华大九天",93.23,8.19,-14.91,8.07,74135,"软件开发"],["301270","汉仪股份",26.56,3.51,-7.91,-15.47,3690,"软件开发"],["301272","英华特",29.06,0.38,-7.16,-17.31,1800,""],["301273","瑞晨环保",41.57,-10.27,-13.32,14.9,14629,"通用设备"],["301275","汉朔科技",36.77,2.14,-6.35,-5.78,22268,"其他电子Ⅱ"],["301276","嘉曼服饰",14.99,-0.93,-7.47,-13.41,3415,"服装家纺"],["301277","新天地",8.86,0.11,-8.09,-14.4,1687,"化学制药"],["301278","快可电子",24.59,0.61,-8.18,-14.68,2182,"光伏设备"],["301279","金道科技",21.98,0.96,-4.1,-6.46,4076,"工程机械"],["301280","珠城科技",34,0,-7.91,-18.01,5411,"家电零部件Ⅱ"],["301281","科源制药",38.1,1.2,-7.02,-18.72,5586,"化学制药"],["301282","金禄电子",34.44,6.66,-11.61,-13.86,91337,""],["301283","聚胶股份",21,0.72,-12.63,-16.92,1174,"化学制品"],["301285","鸿日达",74.23,0.61,-9.42,-18.44,8636,"消费电子"],["301286","侨源股份",46.7,4.22,-8.93,6.64,6773,"化学制品"],["301287","康力源",34.05,0.29,-5.57,-17.73,1625,"文娱用品"],["301288","清研环境",13.61,1.87,-9.21,-19.04,1508,"环保设备Ⅱ"],["301289","国缆检测",41.04,1.71,-4.63,-8.98,1569,"专业服务"],["301290","东星医疗",25.55,1.35,0.39,-9.62,6527,"医疗器械"],["301291","明阳电气",36.45,2.68,-0.6,7.33,21624,"电网设备"],["301292","海科新源",41.99,1.7,-4.46,-23.7,15495,"电池"],["301293","三博脑科",47.93,-3.64,-2.81,-1.04,32780,"医疗服务"],["301295","美硕科技",27.44,0,-12.72,-24.51,5100,"电网设备"],["301296","新巨丰",6.01,2.74,-0.66,-4.91,1877,"包装印刷"],["301297","富乐德",30.14,3.75,-8.05,-35.71,34606,"半导体"],["301298","东利机械",10.67,0.09,-9.42,-16.58,2430,"汽车零部件"],["301299","卓创资讯",42.15,7.86,-12.67,-7.03,9476,"数字媒体"],["301300","远翔新材",27.65,-0.04,-7.18,-13.92,1921,"橡胶"],["301301","川宁生物",7.42,2.63,-1.59,-7.24,7866,"化学制药"],["301302","华如科技",22.03,4.21,-10.52,5.26,14875,"军工电子Ⅱ"],["301303","真兰仪表",12.39,0.81,-6.57,-10.22,1311,"通用设备"],["301305","朗坤科技",20.8,1.17,-5.59,-15.76,4551,"环境治理"],["301306","西测测试",79.47,-4.96,7.62,-11.93,43329,"军工电子Ⅱ"],["301307","美利信",37.85,-0.42,-11.24,-33.7,14885,"通信设备"],["301308","江波龙",215.22,1.44,-7.62,-31.01,170726,"半导体"],["301309","万得凯",28.94,-0.75,-0.21,-3.15,4452,"通用设备"],["301310","鑫宏业",49.3,0.92,-11.32,-14.18,15800,"汽车零部件"],["301311","昆船智能",15.56,-3.53,-25.81,-15.03,21035,""],["301312","智立方",44.86,-0.24,-18.76,-44.59,17309,"自动化设备"],["301313","凡拓数创",61,2.35,-10.05,107.87,103414,"数字媒体"],["301314","科瑞思",49.42,-1.67,-11.69,13.85,19003,""],["301315","威士顿",36.51,8.02,-7.45,-16.74,7115,"软件开发"],["301316","慧博云通",29.96,7.58,-8.69,-22.21,25161,"IT服务Ⅱ"],["301317","鑫磊股份",29.22,1.11,-10.24,-33.97,6136,"通用设备"],["301318","维海德",21.23,6.68,0.14,0.38,3810,"计算机设备"],["301319","唯特偶",54.04,0.8,-14.47,-37.5,28051,"电子化学品Ⅱ"],["301320","豪江智能",11.26,0.81,-15.49,-20.11,2749,"自动化设备"],["301321","翰博高新",30.85,-1.03,-23.14,-34.54,17670,""],["301322","绿通科技",35.06,14.02,6.82,-19.4,15487,"摩托车及其他"],["301323","新莱福",55.02,-0.34,-4.81,-25.66,4022,"金属新材料"],["301325","曼恩斯特",25.53,1.71,-11.28,-15.29,3741,"电池"],["301326","捷邦科技",73.79,16.76,3.21,-21.75,13431,"消费电子"],["301327","华宝新能",38.57,0.7,-4.96,-5.77,3793,"电池"],["301328","维峰电子",41.15,0.1,-12.8,-11.35,8592,"其他电子Ⅱ"],["301329","信音电子",16.12,-0.8,-11.62,-19.07,3768,"消费电子"],["301330","熵基科技",25.28,3.52,-6.58,-1.21,9512,"计算机设备"],["301331","恩威医药",24.01,13.52,7.33,12.41,18096,"中药Ⅱ"],["301332","德尔玛",7.14,2.15,-4.17,-6.31,2245,"小家电"],["301333","诺思格",56.76,2.49,7.77,-13.91,10832,"医疗服务"],["301335","天元宠物",21.39,4.65,-2.64,-17.16,4363,"文娱用品"],["301336","趣睡科技",36.28,0.28,-8.99,-13.5,1953,""],["301337","亚华电子",24.27,1.04,-4.11,-10.94,4679,"软件开发"],["301338","凯格精机",57.6,-1.13,-15.22,-35.38,15654,"专用设备"],["301339","苏交数智",10.61,2.41,-6.77,-15.94,4405,"计算机设备"],["301345","涛涛车业",119.59,0.07,-10.87,-48.09,22602,"摩托车及其他"],["301348","蓝箭电子",18.38,1.6,-1.92,-16.31,8874,"半导体"],["301349","信德新材",32.37,1.38,-6.96,-25.32,6630,""],["301353","普莱得",16.21,3.18,-8.01,-20.16,2528,"通用设备"],["301355","南王科技",10.17,-0.68,-5.66,-15.68,2343,""],["301356","天振股份",19.92,4.57,-12.57,0.15,3812,""],["301357","北方长龙",79.7,-0.4,-11.73,-10.6,17438,"地面兵装Ⅱ"],["301358","湖南裕能",46.2,0.35,1.58,-6.75,65901,"电池"],["301359","东南电子",16.5,2.55,-0.9,-15.18,10453,""],["301360","荣旗科技",57.02,2.17,2.17,-8.89,10055,"通用设备"],["301361","众智科技",29.63,3.93,13.14,10.6,10993,"电网设备"],["301362","民爆光电",69.07,1.75,-15,-34.85,16911,"照明设备Ⅱ"],["301363","美好医疗",16.39,-4.93,-0.97,1.36,38104,"医疗器械"],["301365","矩阵股份",24.76,-0.24,-10.72,-28.35,4850,"工程咨询服务Ⅱ"],["301366","一博科技",47.61,0.02,-9.08,-30.79,30409,"元件"],["301367","瑞迈特",40.11,-1.47,-15.04,-13.47,7212,""],["301368","丰立智能",36.6,0.49,-5.69,-5.13,10193,"通用设备"],["301369","联动科技",81.86,3.03,-5.65,-41.38,17677,"半导体"],["301370","国科恒泰",7.95,0.63,-8.3,-7.02,1208,"医疗器械"],["301371","敷尔佳",19.99,1.63,-4.03,-3.06,3308,"化妆品"],["301372","科净源",31.33,1.23,-8.1,-7.96,4178,"环境治理"],["301373","凌玮科技",76.32,1.17,-11.09,-37.71,26046,"化学制品"],["301376","致欧科技",20.94,3.46,-3.1,-7.68,5069,"家居用品"],["301377","鼎泰高科",196.25,3.39,-12.66,-43.94,82271,"通用设备"],["301378","通达海",24.48,8.46,-10.88,-2.13,13100,"软件开发"],["301379","天山电子",14.66,1.52,-7.03,-26.51,7730,"光学光电子"],["301380","挖金客",29.06,2.04,-9.25,-14.24,7870,""],["301381","赛维时代",24.1,3.61,1.82,1.05,20800,"互联网电商"],["301382","蜂助手",28.35,2.98,-6.19,-24.78,13033,"通信服务"],["301383","天键股份",23.92,10.43,-0.46,3.2,6705,"消费电子"],["301386","未来电器",18.29,1.5,-7.21,-13.32,1320,"电网设备"],["301387","光大同创",36.03,-0.36,-13.13,-28.88,6714,"消费电子"],["301388","欣灵电气",21.42,1.81,-7.25,-15.8,3547,"电网设备"],["301389","隆扬电子",35.8,1.19,-12.15,-33.33,14987,"消费电子"],["301390","经纬股份",32.88,-1.88,-16.38,-18.56,6215,"工程咨询服务Ⅱ"],["301391","卡莱特",32.81,-0.73,-18.76,-25.5,6516,"计算机设备"],["301392","汇成真空",106.01,0.37,-5.52,-32.89,23668,"专用设备"],["301393","昊帆生物",53.99,0.84,-4.58,-18.24,8346,""],["301395","仁信新材",11.49,-0.17,-11.7,-3.04,3348,""],["301396","宏景科技",105.3,3.2,-13.27,-36.27,71133,"IT服务Ⅱ"],["301397","溯联股份",18.93,2.16,-2.02,-15.25,2611,"汽车零部件"],["301398","星源卓镁",39.51,2.52,-2.05,4.11,7100,"汽车零部件"],["301399","英特科技",15.09,2.03,-11.23,-26.05,3102,"通用设备"],["301408","华人健康",13.63,0.22,-3.06,-6.59,7000,"医药商业"],["301413","安培龙",74.38,3.48,18.39,40.35,68885,"通用设备"],["301418","协昌科技",28.68,0.91,-11.42,-17.04,2136,"自动化设备"],["301419","阿莱德",35.25,0.43,-4.71,-15.19,10743,"通信设备"],["301421","波长光电",54.7,2.09,-2.82,-25.21,13505,"光学光电子"],["301428","世纪恒通",38.88,-5.15,0.94,46.43,69618,"通信服务"],["301429","森泰股份",15.86,4.34,-4.29,-8.75,2894,"装修建材"],["301439","泓淋电力",12.14,1.17,-5.23,-12.35,2569,"电网设备"],["301446","福事特",38.6,-1.51,9.82,-1.05,4406,"工程机械"],["301448","开创电气",46.6,2.01,-3.32,-12.57,3637,"通用设备"],["301449","天溯计量",32.8,1.58,-8.18,-17.58,2006,"专业服务"],["301456","盘古智能",22.6,0.67,-3.3,-12.22,2759,"风电设备"],["301458","钧崴电子",29.56,0.68,-6.16,-17.37,9483,"元件"],["301459","丰茂股份",30.2,-0.59,-8.36,-3.97,1673,""],["301468","博盈特焊",23.89,1.92,-14.4,-21.34,15220,""],["301469","恒达新材",22.97,-1.46,-10.74,-19.88,2919,"造纸"],["301479","弘景光电",43.04,0.09,-8.16,-11.95,16642,"光学光电子"],["301486","致尚科技",141,-2.76,-17.64,-22.59,45011,"消费电子"],["301487","盟固利",18.16,-2.89,-7.52,21.11,43991,"电池"],["301488","豪恩汽电",82.88,0.27,-14.66,-8.73,21776,"汽车零部件"],["301489","思泉新材",75.5,1.78,-11.38,-32.98,18466,"电子化学品Ⅱ"],["301491","汉桑科技",34.24,1.66,-1.1,-5.15,1727,""],["301498","乖宝宠物",36.35,5.98,-2.03,-6.93,15810,"饲料"],["301499","维科精密",21.76,0.65,-8.69,-15.31,3207,"汽车零部件"],["301500","飞南资源",19.37,3.58,-7.64,-18.94,7767,"环境治理"],["301501","恒鑫生活",23.32,2.73,-6.01,-13.37,1310,"家居用品"],["301502","华阳智能",71.27,6.37,-8.45,42.64,36244,"电机Ⅱ"],["301503","智迪科技",19.35,-1.68,-9.49,-12.85,2635,"计算机设备"],["301505","苏州规划",13.82,0.8,-11.93,-23.76,2213,"工程咨询服务Ⅱ"],["301507","民生健康",11.29,0,-4.97,-13.82,2538,"化学制药"],["301508","中机认检",22.81,0.66,-2.52,-4.8,1473,"专业服务"],["301509","金凯生科",25.5,-0.62,0.55,-17.11,7802,"医疗服务"],["301510","固高科技",26.51,2.43,-1.96,-0.97,32123,"自动化设备"],["301511","德福科技",51.92,-3.51,-21.71,-44.62,110779,"电池"],["301512","智信精密",27.58,1.92,-3.66,-10.43,3708,"自动化设备"],["301513","尚水智能",44.59,0.47,-11.64,4.18,7302,"电池"],["301515","港通医疗",17.76,1.95,-2.79,-12.13,3037,"医疗器械"],["301516","中远通",14.76,1.86,-3.65,-20.24,4762,"其他电源设备Ⅱ"],["301517","陕西华达",32.82,0.15,-0.12,-8.35,15489,""],["301518","长华化学",19.23,-0.62,-12.83,-19.88,2085,""],["301519","舜禹股份",10.08,0.9,-7,-16.33,2214,"环境治理"],["301520","万邦医药",61.59,2.55,19.51,-13.91,61679,""],["301522","上大股份",18.72,0.92,-9.66,-15.03,6382,""],["301525","儒竞科技",44.64,3.12,8.28,13.98,18552,"通用设备"],["301526","国际复材",19.58,5.27,-0.41,-29.21,184354,"玻璃玻纤"],["301528","多浦乐",50.06,-0.69,-9.66,-30.26,3408,"通用设备"],["301529","福赛科技",163.98,-0.64,4.75,23.9,76097,"汽车零部件"],["301531","春光集团",36.64,1.5,-6.7,-24.94,3862,"金属新材料"],["301533","威马农机",27.95,2.38,-4.64,-1.17,4068,"专用设备"],["301535","浙江华远",12.6,0.4,-3.38,-6.39,2929,"汽车零部件"],["301536","星宸科技",83.83,1.17,-22.44,-32.12,83250,"半导体"],["301538","骏鼎达",35.79,0.68,-7.17,-8.71,5878,"塑料"],["301539","宏鑫科技",13.85,1.47,-10.01,-9,1942,"汽车零部件"],["301548","崇德科技",46.28,0,-4.62,-11.42,7057,"通用设备"],["301550","斯菱智驱",125.09,-1.62,6.58,36.59,137747,"汽车零部件"],["301551","无线传媒",23.62,12.1,0.86,8.22,26138,"电视广播Ⅱ"],["301552","科力装备",21.23,-0.79,-7.04,-13.05,1305,"汽车零部件"],["301555","惠柏新材",26.76,-0.74,-9.35,-24.3,4302,"塑料"],["301556","托普云农",52.75,2.43,-8.14,-12.33,3924,""],["301557","常友科技",75.34,0.01,0.03,-8.32,3224,""],["301558","三态股份",6.41,3.05,-3.47,-5.19,3382,"互联网电商"],["301559","中集环科",12.63,0,-2.77,0,1309,""],["301560","众捷股份",31.23,-0.1,-14.76,10.66,6678,"汽车零部件"],["301563","云汉芯城",100.93,-2.03,-11.74,-3.45,30504,"其他电子Ⅱ"],["301565","中仑新材",14.18,0.35,-21.69,-26.55,6222,"塑料"],["301566","达利凯普",19.67,0.72,-2.77,-19.19,18138,""],["301567","贝隆精密",29.6,1.58,-9.28,-19.69,2582,"消费电子"],["301568","思泰克",43.8,0.92,-14.78,-36.89,8795,"自动化设备"],["301569","联亚药业",18.5,1.54,-1.27,0,44893,"化学制药"],["301571","国科天成",65.66,4.89,-2.28,-2.38,19891,"军工电子Ⅱ"],["301575","艾芬达",20.58,1.83,-5.47,-16.56,3041,"家居用品"],["301577","美信科技",43.79,2.75,-9.56,-20.84,3244,"通信设备"],["301578","辰奕智能",20.76,-0.05,-4.64,-9.82,2848,"黑色家电"],["301580","爱迪特",41.1,2.72,-11.85,-21.39,14062,"医疗器械"],["301581","黄山谷捷",30.04,1.35,-8.75,-16.9,1340,"汽车零部件"],["301583","托伦斯",83.05,1.26,-12.69,-39.46,17512,"半导体"],["301584","建发致新",18.28,-2.56,-4.39,0.05,6518,""],["301585","蓝宇股份",25.68,-0.04,-0.77,-7.92,1650,"化学制品"],["301586","佳力奇",26.22,0.65,-10.77,-9.67,3498,"航空装备Ⅱ"],["301587","中瑞股份",20.8,-0.53,3.38,-6.86,5324,""],["301588","美新科技",20.84,-1.14,-8.08,-19.26,6405,"家居用品"],["301589","诺瓦星云",154.24,2.89,-4.94,-1.3,6972,"计算机设备"],["301590","优优绿能",55.02,1.93,-5.67,-14.75,2376,"其他电源设备Ⅱ"],["301591","肯特股份",36.2,0.75,-12.09,-12.07,19588,"塑料"],["301592","六九一二",109.41,1.7,-7.21,-1.88,10557,"军工电子Ⅱ"],["301595","太力科技",35.39,-0.59,-8.13,-24.49,3630,"非金属材料Ⅱ"],["301596","瑞迪智驱",43.86,1.29,-1.83,-4.03,8001,"通用设备"],["301598","博科测试",51.2,2.26,2.5,-0.08,2661,"专用设备"],["301599","理奇智能",26.74,2.89,-6.75,-13.72,7891,"自动化设备"],["301600","慧翰股份",66.3,0.5,-10.65,-13.06,5120,""],["301601","惠通科技",13.58,0,-10.72,-16.69,1854,"专用设备"],["301602","超研股份",14.53,2.11,-4.47,-9.69,1584,"医疗器械"],["301603","乔锋智能",103.44,0.61,5.92,-10.09,19435,"通用设备"],["301606","绿联科技",52.71,6.53,7.44,5.31,42474,"消费电子"],["301607","富特科技",35.89,11.01,13.49,-15.35,46926,""],["301608","博实结",49.27,0.8,-13.64,-2.29,9106,"计算机设备"],["301609","山大电力",26.68,1.25,-7.18,-11.64,1302,"电网设备"],["301611","珂玛科技",60.11,3.85,-9.56,-32.49,36409,"半导体"],["301613","新铝时代",29,2.51,-4.04,-15.06,1972,"汽车零部件"],["301616","浙江华业",30.24,0.03,-9.94,-15.38,1376,"通用设备"],["301617","博苑新材",39.74,1.58,-9.49,-22.69,4997,""],["301618","长联科技",26.68,1.33,-4.82,-11.16,1424,"化学制品"],["301622","英思特",31.67,0.6,-9.96,-12.57,4990,"金属新材料"],["301626","苏州天脉",210.14,10.02,-9.36,-30.23,42999,"消费电子"],["301628","强达电路",79.34,0.62,-9.06,-24.47,14341,"元件"],["301629","矽电股份",173.52,5.48,-11.27,-34.42,13976,""],["301630","同宇新材",160.64,-2.05,2.3,-18.13,19420,"电子化学品Ⅱ"],["301631","壹连科技",47.6,1.02,-5.1,-20.4,4792,"汽车零部件"],["301632","广东建科",11.49,1.86,-5.28,-10.86,2163,"专业服务"],["301633","港迪技术",50.62,-3.4,-4.83,-15.35,5037,""],["301636","泽润新能",34.9,4.49,-8.18,-11.74,4797,"光伏设备"],["301638","南网数字",17.55,1.27,-9.31,-14.45,7171,"IT服务Ⅱ"],["301655","绿控传动",19.32,-0.21,-6.18,-19.12,5870,"汽车零部件"],["301656","联合动力",13.35,2.46,-0.96,-3.26,5090,"汽车零部件"],["301658","首航新能",19.96,3.69,-4.81,-6.98,12192,"光伏设备"],["301660","粤芯半导",26.11,1.36,-16.2,0,76378,"半导体"],["301662","宏工科技",53.94,0.26,-8.89,-14.16,8795,"电池"],["301665","泰禾股份",19.95,1.27,-4.82,-7.81,1188,"农化制品"],["301666","大普微",309.42,-2.32,-8.19,-14.17,149837,"计算机设备"],["301667","纳百川",43.11,1.44,-8.25,-20.76,2908,"汽车零部件"],["301668","昊创瑞通",26.95,2.98,-6.13,-9.59,2203,""],["301669","高特电子",19.05,2.47,-9.07,-24.14,4868,"其他电源设备Ⅱ"],["301677","欣兴工具",41.43,0.9,-7.26,-23.68,3093,"通用设备"],["301678","新恒汇",42,-0.02,-11.79,-18.98,8558,"半导体"],["301680","固德电材",84.52,1.56,1.15,-12.91,4245,"汽车零部件"],["301682","宏明电子",106.29,-2.57,24.8,2.56,58508,"军工电子Ⅱ"],["301683","慧谷新材",92.21,-0.96,1.44,-7.33,5014,"化学制品"],["301686","中塑股份",125.84,-2.74,-2.64,-45.82,17714,"塑料"],["301687","新广益",36.62,0.69,-10.4,-27.03,3485,""],["301688","格林生物",30.28,1.54,-8.88,-24.35,3584,"化学制品"],["301689","电科思仪",47.29,5.3,-13.93,-44.41,34745,"通用设备"],["301696","三瑞智能",78.07,-0.61,-6.84,-12.58,13976,"航空装备Ⅱ"],["301697","贝特利",20.63,1.63,-9.76,-27.91,5358,""],["301699","洛轴股份",30.33,3.69,-10.91,-25.76,32722,"通用设备"],["301707","展芯股份",52.13,0.77,-11.93,-28.4,6523,"半导体"],["301716","鸿富诚",434.8,0.91,3.1,0,48880,"非金属材料Ⅱ"],["301717","超纯应材",260.87,2.06,-4.65,-26.37,30884,"半导体"],["301718","通则康威",46.7,3.78,-28.41,0,30118,"通信设备"],["302132","中航成飞",63.67,1.26,-5.6,8.51,32780,"航空装备Ⅱ"]]};
  try{ if(_SNAP && _SNAP.rows && _SNAP.rows.length) return _SNAP; }catch(_eS){}
  try{ if(ctx && ctx.scan && ctx.scan.rows && ctx.scan.rows.length) return ctx.scan; }catch(_eA){}
  try{ if(typeof jloadScan === "function"){ var _j1 = jloadScan(); if(_j1 && _j1.rows && _j1.rows.length) return _j1; } }catch(_eB){}
  try{ if(typeof loadScan === "function"){ var _j2 = loadScan(); if(_j2 && _j2.rows && _j2.rows.length) return _j2; } }catch(_eC){}
  return null;
  })();
  /* [PROBE-HOST-7] 宿主侧硬探针: 不用 FileManager, 直接用 java.io 写盘, 确认 _scanOnce 真身 */
  try {
    var _pF = Java.type("java.io.File");
    var _pW = new (Java.type("java.io.OutputStreamWriter"))(new (Java.type("java.io.FileOutputStream"))("/sdcard/Download/stock/qiyun/host_probe.txt"), "UTF-8");
    var _pline = "t=" + new Date().toISOString()
      + " | typeofFileManager=" + (typeof FileManager)
      + " | typeofJava=" + (typeof Java)
      + " | typeofLoadScan=" + (typeof loadScan)
      + " | ctxScan=" + ((ctx && ctx.scan) ? ("rows" + ctx.scan.rows.length) : "none")
      + " | _scanOnce=" + (_scanOnce ? ("rows" + (_scanOnce.rows ? _scanOnce.rows.length : -1) + " time=" + _scanOnce.time + " boards=" + ((_scanOnce.boards && _scanOnce.boards.length) ? _scanOnce.boards.length : 0)) : "NULL")
      + " | scanPath=" + (function(){ try { return String(scanPath()); } catch(_q){ return "ERR:" + _q; } })()
      + String.fromCharCode(10);
    _pW.write(_pline); _pW.flush(); _pW.close();
  } catch(_pE) {
    try {
      var _pW2 = new (Java.type("java.io.OutputStreamWriter"))(new (Java.type("java.io.FileOutputStream"))("/sdcard/Download/stock/qiyun/host_probe.txt"), "UTF-8");
      _pW2.write("probe_write_fail: " + _pE + String.fromCharCode(10)); _pW2.flush(); _pW2.close();
    } catch(_pE2) { }
  }
  try { tr('showWeb.scan', _scanOnce ? ('rows=' + _scanOnce.rows.length + ' time=' + _scanOnce.time) : 'NULL'); } catch(_eSO2) { }
  switchCode = null;
  var payload = packWeb({
    types: (function(){ try { var _b3 = (ctx && ctx.bars) ? ctx.bars : null; return (_b3 && typeof qyTypes === "function") ? qyTypes(_b3) : null; } catch(_eTY3){ return null; } })(),   /* [FIX-TYPES] 宿主侧算好后透传 */
    /* [FIX-SCOPE] packWeb 会被 buildCalcSource 用 toString 注入页面, 内里不得引用宿主侧私有函数; tag3 在此预先算好传进去 */
    tag3: (function(){ try { var _l2 = ctx.L2 || null; return (_l2 && _l2.cls && typeof _qyTag3 === 'function') ? _qyTag3(_l2.cls) : null; } catch(_e){ return null; } })(),
    code: ctx.code, name: ctx.name, price: ctx.price, flow: (function(){ try{ var _f = (ctx && ctx.flow) ? ctx.flow : ((typeof _flowL3 !== 'undefined') ? _flowL3 : null); /* [FIX-A] qyFlowAsync 返回对象不带 code, 页面侧靠 code 判定是否适用, 必须补上 */ if(_f && typeof _f === 'object'){ _f.code = String(ctx.code || ''); } return _f || null; }catch(_eFA){ return null; } })(),  /* [L3-FIX] 宿主已 await 过的 L3 结果直接下发 */
    chgPct: (typeof ctx.chgPct === 'number') ? ctx.chgPct : 0,
    st: ctx.st, zs: ctx.zs, pb: ctx.pb, rank: ctx.rank || [], pos: ctx.pos,
    sells: (ctx.sells || []), buysLv: (ctx.buysLv || []), alerts: ctx.alerts || [], top1: ctx.top1 || null,
    blist: ctx.blist, volTxt: ctx.volTxt || '', cash: ctx.cash, capTxt: ctx.capTxt,
    /* [FIX-P0-7] 总资产与单笔风险额必须随 payload 进 WebView, 否则 _fbRisk 算不出来 -> 恒 0 股 */
    total: (function(){ try { var _a = (typeof qyAssetNow === 'function') ? qyAssetNow() : null; var _v = (_a && typeof _a.asset === 'number' && _a.asset > 0) ? _a.asset : ((typeof _TOTAL === 'number' && _TOTAL > 0) ? _TOTAL : 0); return _v > 0 ? _v : 0; } catch(_eT0){ return 0; } })(),
    risk: (function(){ try { var _r = (typeof riskLoad === 'function') ? riskLoad() : 0; return (typeof _r === 'number' && isFinite(_r) && _r > 0) ? _r : 0; } catch(_eR1){ return 0; } })(),
    /* [FIX-TREND] 走势图数据源: packWeb 内部读 ctx.bars -> kline, 之前三条调用链都没传, 导致 kline 恒为空数组 */
    bars: (ctx && ctx.bars) ? ctx.bars : [],
    /* [SCAN] 选股扫描快照: 优先用 ctx.scan, 否则现读落盘文件, 拿不到就 null */
    scan: _scanOnce
  });
  var cfg = {
    code: String(ctx.code || ''),
    cash: (typeof _CASH === 'number' && _CASH >= 0) ? _CASH : 0,   /* [FIX-P0-7] 去掉 30000 写死兜底 */
    total: (typeof _TOTAL === 'number' && _TOTAL > 0) ? _TOTAL : 0,   /* [FIX-P0-7] 去掉 30000 写死兜底: 总资产未知就传 0 */
    risk: (function(){ try { var _r0 = (typeof riskLoad === 'function') ? riskLoad() : 0; return (typeof _r0 === 'number' && isFinite(_r0) && _r0 > 0) ? _r0 : 0; } catch(eR0){ return 0; } })(),   /* [FIX-P0-7] 去掉 500 写死兜底: 取不到就不给股数 */
    pos: (ctx.posRaw && ctx.posRaw.shares > 0) ? ctx.posRaw : null,   /* [FIX-pos] 不把空壳当持仓下发 */
    posByCode: (function(){   /* 全部持仓按代码分账的快照: 前端换股时按目标码取, 免得把别的股票画成空仓 */
      try {
        var _all = posLoadAll();
        var _o = {};
        for (var _k in _all) {
          if (!Object.prototype.hasOwnProperty.call(_all, _k)) continue;
          var _v = _all[_k];
          /* [FIX-SW-STOP] 必须与宿主 pc 同构: 缺 hold/stop 会让页面自治刷新(4306)取到残缺对象,
             pos.hold 为 undefined 时 5423/5457 整块跳过, 档位止损/止盈全部消失——
             表现为「首屏有、几秒后没」, 且只有首屏那只票正常。 */
           if (_v && _v.shares > 0) _o[String(_k)] = { hold: true, cost: _v.cost, shares: _v.shares, stop: (typeof _v.stop === 'number' && _v.stop > 0) ? _v.stop : 0, buyDate: _v.buyDate, buyNo: _v.buyNo, code: String(_k) };
        }
        return _o;
      } catch (ePC) { return {}; }
    })(),
    ledger: ctx.ledger || null,  /* 账本只读快照, 前端只显示 */
    /* [SCAN] 扫描快照必须进 cfg: __HSCFG IIFE 只认这里的字段,
       页面刷新后靠 __HSCFG.scan 重建卡片(页面自治不再走宿主注入) */
    scan: _scanOnce,
    /* [PLAN-C] L3 逐笔结果同源下发: 与 payload.flow 同一对象(runOnce 里 await 的 _flowL3),
       页面自治刷新不再自行调 qyFlowAsync(内部 WebView 无 Scriptable Request 会报 loadString) */
    /* [FIX-A] 同 payload: 必须带上 code, 否则页面侧 _flCode 恒 '' 会无条件套用首屏票的 flow */
    flow: (function(){ try{ var _f2 = (ctx && ctx.flow) ? ctx.flow : ((typeof _flowL3 !== 'undefined') ? _flowL3 : null); if(_f2 && typeof _f2 === 'object'){ _f2.code = String(ctx.code || ''); } return _f2 || null; }catch(_eFC){ return null; } })()
  };
  _DIAG('WEB_CFG code=' + cfg.code + ' pos.shares=' + (cfg.pos?cfg.pos.shares:'null') + ' pos.code=' + (cfg.pos?cfg.pos.code:'null') + ' posByCode=' + JSON.stringify(Object.keys(cfg.posByCode||{})));
  var html = buildHTML(payload, cfg);
  await wv.loadHTML(html, null, null, null);
  tr('showWeb.beforePresent');
  await wv.present();
  tr('showWeb.afterPresent');
  await wv.waitForClose();
  tr('showWeb.closed');
  return switchCode;
}

// ===== main: 支持换股后重跑 =====
async function main() {
  purgeOnce();   /* 一次性清账: 只在本轮上线后首次运行生效 */
  // 换股循环: showWeb 返回新代码时, 用它从头再跑一遍
  var guard = 0;
  while (guard < 10) {
    guard++;
    var next = await runOnce();
    if (!next || !/^\d{6}$/.test(String(next))) break;
    _CODE = String(next);
    switchCode = null;
    _SWITCHED = true;
  }
  Script.complete();
}
async function runOnce() {
  tr('runOnce.enter', 'code=' + _CODE + ' total=' + _TOTAL + ' cash=' + _CASH);
  /* ===== 前置: 先问看哪只股票 + 录入持仓, 再取数 =====
     旧流程是先按 _CODE 取数算完才弹窗, 用户改的代码不参与本轮,
     导致「填了 000518 却还看 601212」。现在倒过来: 先定代码, 再 loadDay。
     换股重跑(第2轮起 _SWITCHED=true)不再问, 免得连点。 */
  if (!_SWITCHED) {
    /* ===== 启运首屏: 三行代码 + 总资金, 点哪只看哪只 ===== */
    var _cds = codesLoad();
    while (_cds.length < 3) _cds.push("");
    var _capMem = capLoad();
    var _q0 = new Alert();
    _q0.title = "启运";
    _q0.message = "填 6 位代码, 留空表示不用。改完点 看盘。";
    _q0.addTextField("股票 1", _cds[0]);
    _q0.addTextField("股票 2", _cds[1]);
    _q0.addTextField("股票 3", _cds[2]);
    _q0.addTextField("总资金", _capMem > 0 ? String(_capMem) : String(_TOTAL));
    _q0.addAction("看盘");
    _q0.addAction("改持仓");
    _q0.addCancelAction("退出");
    /* [ALERT-W] 第5路兜底: 把预填值存在弹窗对象上。
       真机若所有取值接口都失效, _tfRead 最后一跳读这里,
       保证「框里显示什么就读什么」, 不会再出现填了 601212 却说没填。 */
    var _seedCap = _capMem > 0 ? String(_capMem) : String(_TOTAL);
    _q0._qySeed = [_cds[0] || "", _cds[1] || "", _cds[2] || "", _seedCap];
    var _r0p = await alertRun(_q0, {});
    var _p0 = _r0p.idx;
    var _pi0 = (_p0 === null || _p0 === undefined) ? NaN : Number(_p0);
    if (isNaN(_pi0) || _pi0 < 0) { Script.complete(); return null; }   /* null=认不出(读取失败/退出), 一并退出, 绝不默认进看盘 */
    /* 点“改持仓”: 按当前输入框里的代码, 列出持仓现状逐只改 */
    if (_pi0 === 1) {
      var _inC2 = [];
      for (var _i9 = 0; _i9 < 3; _i9++) {
        var _r9 = String(_tfRead(_q0, _i9) || "").trim();
        if (/^[0-9]{6}$/.test(_r9) && _inC2.indexOf(_r9) < 0) _inC2.push(_r9);
      }
      /* [FIX-FILECODE] 同首屏: 读接口全失效时退回文件里存的代码, 不让「有票却说没填」 */
      if (!_inC2.length) {
        try { _inC2 = codesLoad() || []; } catch (_eFC2) { _inC2 = []; }
      }
      if (!_inC2.length) {
        var _qe9 = new Alert();
        _qe9.title = "改持仓";
        _qe9.message = "上面先填要改的 6 位股票代码。";
        _qe9.addAction("好");
        try { await alertRun(_qe9, {}); } catch (_e9) { }
        Script.complete(); return null;
      }
      var _allE = {};
      try { _allE = posLoadAll() || {}; } catch (eE) { _allE = {}; }
      /* 逐个弹录入框; 已持仓的预填原值, 空仓的从空白开始 */
      for (var _k9 = 0; _k9 < _inC2.length; _k9++) {
        var _c9 = _inC2[_k9];
        var _cur9 = _allE[_c9] || { cost: null, shares: 0, buyDate: null, buyNo: null, code: _c9 };
        var _npE = await askPositionAsync(_cur9, _c9);
        var _npEcode = String(_npE && _npE.code || "") || _c9;
        if (/^[0-9]{6}$/.test(_npEcode)) {
          _npE.code = _npEcode;
          posSave(_npE);
        }
      }
      var _again = new Alert();
      _again.title = "持仓已更新";
      _again.message = "再运行一次脚本, 新成本/股数即生效。";
      _again.addAction("好");
      try { await alertRun(_again, {}); } catch (_eA) { }
      Script.complete(); return null;
    }
    /* 读回四个框: 代码只保留 6 位纯数字, 不合法直接忽略 */
    var _inC = [];
    for (var _i0 = 0; _i0 < 3; _i0++) {
      var _raw0 = String(_tfRead(_q0, _i0) || "").trim();
      if (/^[0-9]{6}$/.test(_raw0) && _inC.indexOf(_raw0) < 0) _inC.push(_raw0);
    }
    /* [FIX-NOEMPTY] 读值接口全失效时 _inC 会为空; 此时绝不能覆写文件,
       否则把用户原有的代码清单清空 -> 下次预填更空 -> 永久自毁闭环。
       只在确实读到至少一个合法代码时才落盘。 */
    if (_inC.length > 0) codesSave(_inC);
    var _rawCap = String(_tfRead(_q0, 3) || "").trim();
    /* [FIX-CAP-1] 输入净化: 用户可能输入 500,000 / 500 000 / 全角 ５０００００ / 带“元”。
       原来直接 parseFloat: "500,000" -> 500, "500 000" -> 500, 全角 -> NaN,
       会静默截断成荒谬的数字。现在先去千分位/空格/货币符号, 再做全角->半角归一。 */
    var _capClean = _rawCap
      .replace(/[,，\s　]/g, "")
      .replace(/[０-９]/g, function (ch) { return String.fromCharCode(ch.charCodeAt(0) - 0xFEE0); })
      .replace(/[￥¥]/g, "")
      .replace(/元$/, "");
    var _capNum = parseFloat(_capClean);
    /* [0.5pct-A] 用户填的是【总资金】, 不能同时当成现金: 现金 = 总资金 - 持仓成本合计。
       改前: _CASH = _capNum; _TOTAL = _capNum;  -> 买入后现金仍是满额,
       且 qyAssetNow() 又把持仓市值加一遍, 同一笔钱被算两遍。 */
    if (_capNum > 0) {
      var _saveOk = capSave(_capNum);
      /* [FIX-CAP-2] 写完立刻回读校验: 界面上的数必须等于磁盘上的数。
         若不一致(写盘失败/被别处覆盖), 以磁盘为准并把原因暴露到 lastCapErr,
         不再让"填了 A 却显示 B"这种情况无声发生。 */
      var _back = capLoad();
      if (!_saveOk || Math.abs(_back - _capNum) > 0.001) {
        lastCapErr = "总资金回读不一致: 想存 " + _capNum + ", 磁盘读回 " + _back + (lastCapErr ? (" | " + lastCapErr) : "");
        try { tr("capSave.MISMATCH", lastCapErr); } catch (_eCM) { }
        if (_back > 0) { _TOTAL = _back; _CASH = qyCashDerive(_TOTAL); }
        else { _TOTAL = _capNum; _CASH = qyCashDerive(_TOTAL); }
      } else {
        _TOTAL = _capNum; _CASH = qyCashDerive(_TOTAL);
      }
    }
    else { var _mem2 = capLoad(); if (_mem2 > 0) { _TOTAL = _mem2; _CASH = qyCashDerive(_TOTAL); } }
    /* [FIX-FILECODE] 真机 Alert 三条取值通路可能全失效(诊断已证实: textFieldValue 返空、
       textFields 不存在、textField() 不存在)。此时 _inC 必然为空, 但用户框里其实是
       有代码的(文件里存着, 预填也显示了)。旧逻辑直接判空报错 = 明明有票却说没填。
       改法: 读不到就以【文件里存的代码】为准继续看盘, 让 Alert 退化成纯修改入口。 */
    if (!_inC.length) {
      var _fileC = [];
      try { _fileC = codesLoad() || []; } catch (_eFC) { _fileC = []; }
      if (_fileC.length > 0) {
        _inC = _fileC.slice();
        try { tr("qy0.fallbackFile", "inC=" + _inC.join(",")); } catch (_eFT) { }
      }
    }
    /* [FIX-BUILTIN] 真机诊断已证实: Alert 三条取值通路全废(textFieldValue 返空 /
       textFields 不存在 / textField 不存在), 且文件可能被旧版自毁成 "[]"。
       两层都拿不到时, 再弹"没填代码"就成了死锁 —— 用户根本没有任何输入途径。
       故第三层用脚本内置代码顶上, 保证首屏一定能进看盘。
       注意: 只在【真的两处皆空】时生效, 不会覆盖用户的任何输入。 */
    if (!_inC.length) {
      try {
        var _bi = (typeof QY_BUILTIN_CODES !== "undefined" && QY_BUILTIN_CODES) ? QY_BUILTIN_CODES : ["601212"];
        var _biOk = [];
        for (var _bk = 0; _bk < _bi.length && _biOk.length < 3; _bk++) {
          var _bv = String(_bi[_bk] || "").replace(/[^0-9]/g, "");
          if (/^[0-9]{6}$/.test(_bv) && _biOk.indexOf(_bv) < 0) _biOk.push(_bv);
        }
        if (_biOk.length > 0) {
          _inC = _biOk;
          try { tr("qy0.builtin", "inC=" + _inC.join(",")); } catch (_eBT) { }
        }
      } catch (_eBI) { }
    }
    if (!_inC.length) {
      var _qe = new Alert();
      _qe.title = "启运";
      /* [DIAG] 失败时把三格每一路的读取结果原样打出来, 便于一次定位故障点 */
      var _diagTxt = "";
      try {
        for (var _dz = 0; _dz < 3; _dz++) {
          var _row = (globalThis.__TFD && globalThis.__TFD[_dz]) ? globalThis.__TFD[_dz].join(" ") : "(none)";
          _diagTxt += "格" + (_dz + 1) + ": " + _row + "\n";
        }
      } catch (_eDG) { _diagTxt = "(diag failed)"; }
      /* [DIAG-RAW] 直接读原始文件, 区分"文件为空"与"文件读不到"两种情形 */
      var _rawTxt = "";
      try {
        var _fmD = FileManager.local();
        var _pD = _fmD.joinPath(_fmD.documentsDirectory(), "huansu_codes.json");
        var _exD = _fmD.fileExists(_pD);
        var _okR = true, _rsV = "";
        try { _rsV = String(_fmD.readString(_pD)); } catch (_eRD) { _okR = false; _rsV = "READ_THROW:" + String(_eRD); }
        _rawTxt = "exists=" + _exD + (_okR ? (" len=" + _rsV.length + " raw=" + _rsV.slice(0, 60)) : (" " + _rsV));
      } catch (_eRD2) { _rawTxt = "FM_THROW:" + String(_eRD2); }
      _qe.message = "没填任何有效的 6 位股票代码, 无法看盘。\n\n—— 诊断 ——\n" + _diagTxt + "\n预填: " + String((_q0._qySeed || []).join(",")) + "\n文件: " + _rawTxt;
      _qe.addAction("好");
      try { await alertRun(_qe, {}); } catch (_eQ9) { }
      Script.complete(); return null;
    }
    /* 一行文本点选: 只有一个代码就直接看, 多个就弹按钮让用户点 */
    if (_inC.length === 1) {
      _CODE = _inC[0];
    } else {
      var _qs = new Alert();
      _qs.title = "启运";
      _qs.message = "点一行看一只:";
      for (var _j0 = 0; _j0 < _inC.length; _j0++) _qs.addAction(_inC[_j0]);
      _qs.addCancelAction("退出");
      var _rs0 = await alertRun(_qs, {});
      var _ps = _rs0.idx;
      var _pi = (_ps === null || _ps === undefined) ? NaN : Number(_ps);
      if (isNaN(_pi) || _pi < 0 || _pi >= _inC.length) { Script.complete(); return null; }
      _CODE = _inC[_pi];
    }
    /* 首次录这只票: 没有持仓记录就问成本/股数/止损, 已有则不打扰 */
    var _all0 = {};
    try { _all0 = posLoadAll() || {}; } catch (eA0) { _all0 = {}; }
    var _cur0 = _all0[String(_CODE)] || null;
    if (!_cur0 || !_cur0.cost || !(_cur0.shares > 0)) {
      var _np = await askPositionAsync({ cost: null, shares: 0, buyDate: null, buyNo: null }, _CODE);
      var _npCode = String(_np && _np.code || "") || String(_CODE);
      if (/^[0-9]{6}$/.test(_npCode) && _np.cost > 0 && _np.shares > 0) {
        _np.code = _npCode;
        posSave(_np);
      }
    }
  }
  var _PRE_POS = null;   /* 前置已落库, 后续不再走尾部写回 */
  let d;
  try { d = await loadDay(_CODE, 120); } catch (e) {
    tr('runOnce.loadDayFAIL', String(e && e.message || e));
    const a = new Alert(); a.title = "取数失败 " + _CODE; a.message = String(e.message || e);
    a.addCancelAction("关闭"); try { await alertRun(a, {}); } catch (_eCL) { }
    return null;   // 不清空整个循环: 换股失败可由上层退回
  }
  const bars = d.bars, info = d.info, price = info.price;
  /* [0.5pct] 回填现价缓存: riskLoad() -> qyAssetNow() 要用本票现价算持仓市值。
     必须在下方任何 riskLoad() 调用之前执行。 */
  try { qySetPx(_CODE, price); } catch (_ePXC) { }
   const bi = find_bi(bars);
   const zs = find_zhongshu(bi, bars.length, price);
   /* [A2] 启运 L1/L2 两层管道取代 state_L1 / detect_gap / qyRankV6 / posCalc 四处旧规则逻辑 */
   let L1 = null, L2 = null;
   try { L1 = QY_L1.compute(bars, {}); } catch (_eL1) { L1 = null; }
   if (L1 && L1.ok) { try { L2 = QY_L2.run(L1); } catch (_eL2) { L2 = null; } }
   /* st 仅下游 packWeb 取 ma5/ma10/ma20 与状态字段, 直接由 L1 派生 */
   const st = { ma5: (L1 && L1.ma) ? L1.ma.ma5 : null, ma10: (L1 && L1.ma) ? L1.ma.ma10 : null, ma20: (L1 && L1.ma) ? L1.ma.ma20 : null, state: (L2 && L2.cls) ? L2.cls.key : null, stateTxt: (L2 && L2.cls) ? (L2.cls.tag || L2.cls.key) : null, up: null, upHigh: null, upLow: null, lastType: (L2 && L2.cls) ? L2.cls.form : null, nowVal: price, prevVal: null };
   const v20 = avg(bars.slice(-20).map(function (b) { return b.v; }), 20) || 1.0;
   const pb = secondary_pullback(bars, bi, v20);
   /* [V05-REPLACE] 传 holdShares: v05 的 total = cash + holdShares*price */
   /* [FIX-HOLDSH] riskLoad() 自 [QY-RISK] 起已改为「一律现算、返回数值(单笔风险金额)」,
       不再是按代码分账的持仓字典, 故 riskLoad()[_CODE].shares 恒 undefined -> _HOLD_SH 恒 0
       -> pc.hold 恒 false -> packWeb 收到空仓 -> 止盈止损位整块不渲染(换股后尤甚)。
       改为直接读持仓文件, 与 6027 行 posLoad(_CODE) 同源。 */
    const _HOLD_SH = (function(){ try { const p0 = posLoad(_CODE); return (p0 && typeof p0.shares === 'number' && p0.shares > 0) ? p0.shares : 0; } catch(_eHS){ return 0; } })();
   /* [A2] 单笔风险额 _riskNow 必须先于 scan_buys 求值: 原定义在 5165, 晚于此处调用 */
   let _riskNow = 0;
   try { const _rA = qyRiskAmt(); if (typeof _rA === 'number' && isFinite(_rA) && _rA > 0) _riskNow = _rA; } catch (_eRA) { _riskNow = 0; }
   if (!(_riskNow > 0)) { try { _riskNow = (_TOTAL > 0) ? _TOTAL * QY_RISK_PCT : 0; } catch (_eRA2) { _riskNow = 0; } }
   /* [A2] scan_buys 的 bi/zs/gap/st/pb/total/riskAmt 七参在函数体内零使用(已静态验证), 传 null/0 保持签名兼容 */
   /* [L3-BIND] 先异步取订单流, 再传入纯函数。runOnce 本就是 async, 直接 await;
      qyFlowAsync 内部异常全抜、超时短(4s)、带 60s 缓存, 抿不到就返回「L3 未判」,
      不会拖死 runOnce, 也不会把整条决策链变成异步。 */
   let _flowL3 = null;
   try { _flowL3 = await qyFlowAsync(_CODE); } catch (_eL3) { /* [L3-DIAG] 不再吞掉错误: 把真实 message 写进 detail, 显示在界面「· 」后面 */ var _l3em = ''; try { _l3em = String((_eL3 && _eL3.message) || _eL3 || '').slice(0,120); } catch(_eD) { _l3em = 'unknown'; } _flowL3 = { lvl: null, tag: 'L3 未判', detail: '异常: ' + (_l3em || '无message'), stats: null }; }
   const A = scan_buys(bars, bi, zs, null, null, null, price, _CASH, _TOTAL, _riskNow, _HOLD_SH, { totalAsset: _TOTAL, flow: _flowL3, lockedStop: (function(){ try { var _pS = posLoad(_CODE); return (_pS && _pS.stop > 0) ? _pS.stop : null; } catch(_eLS2){ return null; } })(), l2Grade: (L2 && L2.grade) ? L2.grade : "" });   /* [P14d] 注入 planSpec: 与网页侧同构 */   /* [FIX-2316c] 宿主 runOnce 侧同步补丁: 与 hsCompute 内 [FIX-2316b] 同构。
     原代码把 scan_buys 的原始 A 直接喂给 qyRankV6, 未过 ACCT.applyToBuys,
     而 A 的元素没有 enabled 字段, 导致 qyRankV6 第一关 !b.enabled 恒真 -> 全部买点被
     判成「禁用」, 决策层永远为空, capTxt 永远落进「今天没有可做的买点」分支。
     这正是「点启运/弹窗进入无买点, 而换股刷新(走网页 hsCompute)有买点」的真因: 两条
     路径跑的是两份独立代码。此处按 no 回填, 不覆盖 A 的其余字段。 */
  try {
    var _posA0 = [];
    try {
      var _pm0 = posLoad(_CODE);
      if (_pm0 && _pm0.code && String(_pm0.code) !== String(_CODE)) _pm0.code = _CODE;
      if (_pm0 && _pm0.shares > 0) _posA0.push(_pm0);
    } catch (_eP0) { }
    var _gates0 = ACCT.applyToBuys(A, _posA0, _TOTAL, _CASH, _CODE, price);
    if (_gates0 && _gates0.length) {
      var _gMap0 = {};
      for (var _g0 = 0; _g0 < _gates0.length; _g0++) _gMap0[String(_gates0[_g0].no)] = _gates0[_g0];
      for (var _a0 = 0; _a0 < A.length; _a0++) {
        var _ag0 = _gMap0[String(A[_a0].no)];
        if (!_ag0) continue;
        A[_a0].shares = _ag0.shares;
        A[_a0].acct_blocked = !!_ag0.blocked;
        A[_a0].acct_reason = _ag0.reason || '';
        if (_ag0.blocked || !(_ag0.shares > 0)) A[_a0].enabled = false;
      }
    }
    try { (window.__DIAG = window.__DIAG || []).push('HOSTGATE n=' + A.length + ' gates=' + (_gates0 ? _gates0.length : -1)); } catch (_eD0) { }
  } catch (_eGA0) {
    try { (window.__DIAG = window.__DIAG || []).push('HOSTGATE_FAIL ' + String(_eGA0 && _eGA0.message || _eGA0)); } catch (_eD1) { }
  }
   /* [A2] 风险额/唯一动作/持仓三块已由 L1/L2 管道与上方 _riskNow 承担, qyRankV6 整块删除 */
   // 持仓: 按代码取本票那一条(存储已按 code 分键, 不再是单份全量)
let pos = posLoad(_CODE);
var posMine = !!(pos && pos.shares > 0 && pos.cost > 0);   /* [P22] 原为硬编码 true, 与注释语义脱节; 改为按实际持仓判定 */
   if (!pos.code) pos.code = _CODE;   /* 只补空, 不覆盖: posLoad 已按 _CODE 取, 无需强改 */
   try{ window.__DIAG = (window.__DIAG||[]); }catch(_){ }
   /* ===== [A2] 持仓计算: 取代原 posCalc(pos, price, bars, zs) ===== */
   /* packWeb 仅消费 pos.hold / pos.stop / pos.shares 三项, 其余字段由 L1/L2 补齐 */
   /* [FIX-POSFIELDS-2] 宿主侧与 WebView 侧对齐: 补齐 pct/bePrice/stopWhy/price/t1。
      此前宿主只填 hold/shares/cost/pnl/pnlPct 五项, 原生表格的保本位、距止损、
      止盈百分比在"点启运"路径全缺、在网页路径齐全 —— 同一只票两条路径数字不同。 */
   const pc = { hold: false, shares: 0, cost: 0, stop: 0, pnl: 0, pnlPct: 0, price: 0, pct: 0, bePrice: 0, stopWhy: "", t1: false };
   try {
     var _sh = (_HOLD_SH > 0) ? _HOLD_SH : 0;
     /* [COST-CHAIN] 成本来源链与 WebView 侧一致: pos.cost -> hsPosOf -> pos.entry */
     var _ct = (pos && typeof pos === "object" && typeof pos.cost === "number" && pos.cost > 0) ? pos.cost : 0;
     if (!(_ct > 0)) { try { var _hpF = posLoad(_CODE); if (_hpF && typeof _hpF.cost === "number" && _hpF.cost > 0) _ct = _hpF.cost; } catch (_eC1) { } }   /* [FIX-COST] hsPosOf 从未定义, 原兜底是死代码; 改读持仓文件 */
     if (!(_ct > 0) && pos && typeof pos === "object" && typeof pos.entry === "number" && pos.entry > 0) _ct = pos.entry;
     if (_sh > 0) {
       pc.hold = true; pc.shares = _sh; pc.cost = _ct;
       pc.pnl = (_ct > 0) ? (_sh * (price - _ct)) : 0;
       pc.pnlPct = (_ct > 0) ? ((price - _ct) / _ct * 100) : 0;
       /* 止损取结构位: 20日最低与 (60日高 -2.5%) 中更低者, 与启运止损口径一致 */
       var _lo20 = (L1 && L1.range && L1.range.d20 && L1.range.d20.low > 0) ? L1.range.d20.low : 0;
       var _hi60 = (L1 && L1.range && L1.range.d60 && L1.range.d60.high > 0) ? L1.range.d60.high : 0;
       var _s1 = (_lo20 > 0) ? _lo20 : 0;
       var _s2 = (_hi60 > 0) ? _hi60 * 0.975 : 0;
       /* [STOPWHY] 记录止损真实来源, 供原生表格/卡片显示依据 */
       var _stopSrc = "未定";
       if (_s1 > 0 && _s2 > 0) { pc.stop = Math.min(_s1, _s2); _stopSrc = (_s1 <= _s2) ? "20日最低" : "60日高-2.5%"; }
       else if (_s1 > 0) { pc.stop = _s1; _stopSrc = "20日最低"; }
       else if (_s2 > 0) { pc.stop = _s2; _stopSrc = "60日高-2.5%"; }
       else { pc.stop = 0; _stopSrc = "未定"; }
       if (pos && typeof pos === "object" && pos.stop > 0) { pc.stop = pos.stop; _stopSrc = "手动设定"; }
       pc.price = price;
       pc.pct = (_ct > 0) ? ((price - _ct) / _ct * 100) : 0;
       /* [FIX-BEFEE] 保本位: 买入佣万2.5(最低5元) + 卖出佣万2.5(最低5元) + 印花税千1 */
       if (_ct > 0 && _sh > 0) {
         var _amtC = _ct * _sh;
         var _buyFeeH = Math.max(_amtC * 0.00025, 5);
         var _sellFeeH = Math.max(_amtC * 0.00025, 5) + _amtC * 0.001;
         pc.bePrice = (_amtC + _buyFeeH + _sellFeeH) / _sh;
       } else pc.bePrice = 0;
       pc.stopWhy = _stopSrc;
       /* [TIER-STOP] 档位止损优先: rank 是加工后数组(含 state), 取最高的有效档位 stop 升为主止损, 结构位降为最后防线 */
       try {
         var _structH = (pc.stop > 0) ? pc.stop : 0;
         var _tierH = 0; var _tierNameH = "";
         for (var _tH = 0; _tH < rank.length; _tH++) {
           var _rH = rank[_tH];
           if (!_rH) continue;
           if (_rH.enabled === false) continue;
           if (!(_rH.shares > 0)) continue;
           if (_rH.state === "已错过") continue;
           if (!(_rH.stop > 0) || !(_rH.stop < price)) continue;
           if (_rH.stop > _tierH) { _tierH = _rH.stop; _tierNameH = _rH.name || ("#" + _rH.no); }
         }
         if (_tierH > 0 && (!(_structH > 0) || _tierH > _structH + 1e-6)) {
           pc.stop = _tierH;
           pc.stopWhy = _tierNameH ? ("档位止损(" + _tierNameH + ")") : "档位止损";
         }
       } catch (_eTH) { }
     }
   } catch (_ePC) { }
   var alerts = [];
   var top1 = null;
  var prevC = bars.length > 1 ? bars[bars.length - 2].c : price;
  var chgPct0 = prevC > 0 ? (price - prevC) / prevC * 100 : 0;
  var todayV = bars[bars.length - 1].v;
  var vr0 = (v20 > 0) ? todayV / v20 : 0;
  var volTxt0 = todayV.toFixed(0) + '手 / 20日均 ' + v20.toFixed(0) + '手 (' + vr0.toFixed(2) + '倍)';
  /* [V7-分层][SELL-层] 卖点层: 乙-B 壳K关键位(上方压力位) + 裸K验真. 不走旧 rankSells.
     取法: qyKeyLevelSell 三源候选池(前期显著高点 base3 / 缺口边缘 base2 / 整数关口 base1)
           + ATR 自适应对称窗打分择优, 与买入侧同一套口径, 只是镜像取上方.
     验真: qyConfirmSell 三条件 —— 触及关键位(h>=key) 且 收盘跌回下方(c<key) 且 上影>=实体.
     语义: 只有验真成立才给 dir="已到", 才会被 holdAdvice 第4级当成"可减仓锁利";
           未成立只作价格地图上的压力位显示, 绝不提醒. 无持仓时 holdAdvice 自己 show:false, 不误报. */
  var sells = [];
  try {
    var _slDir = false;   /* 卖出侧恒为上方压力位, isUp 传 false 取上方候选 */
    /* [TIER-ABCD] WebView 侧同步: 档位买点作 T 类候选, 与宿主侧同一口径 */
    var _tiersWv = [];
    try {
      for (var _tWv = 0; _tWv < (rank || []).length; _tWv++) {
        var _rWv = rank[_tWv];
        if (!_rWv || !(_rWv.trig > 0) || !(_rWv.stop > 0)) continue;
        _tiersWv.push({ name: String(_rWv.name || ""), trig: _rWv.trig, stop: _rWv.stop });
      }
    } catch (_eTWv) { _tiersWv = []; }
    var _slKey = (typeof qyKeyLevelSell === "function") ? qyKeyLevelSell(bars, zs, price, _slDir, _tiersWv) : null;
    if (_slKey && _slKey.key > 0) {
      var _slCf = (typeof qyConfirmSell === "function") ? qyConfirmSell(bars, _slKey.key) : { ok: false, note: "验真函数缺失" };
      sells.push({
        name: "卖" + _slKey.src,
        trig: Math.round(_slKey.key * 100) / 100,
        kind: "target",
        dir: (_slCf && _slCf.ok) ? "已到" : "未到",
        up: true,
        state: (_slCf && _slCf.ok) ? "可减仓" : "待验真",
        why: (_slKey.why || "") + " | " + ((_slCf && _slCf.note) || ""),
        score: _slKey.score || 0,
        gapPct: _slKey.gapPct || 0,
        confirmed: !!(_slCf && _slCf.ok)
      });
      /* 候选池里其余压力位只做地图显示, 不参与提醒 */
      var _slC = _slKey.cands || [];
      for (var _sq = 0; _sq < _slC.length; _sq++) {
        var _c2 = _slC[_sq];
        if (!_c2 || !(_c2.key > 0)) continue;
        if (Math.abs(_c2.key - _slKey.key) < 1e-9) continue;
        sells.push({
          name: "压力" + _c2.src,
          trig: Math.round(_c2.key * 100) / 100,
          kind: "target",
          dir: "未到",
          up: true,
          state: "参考",
          why: (_c2.why || "") + " (候选, 非最优)",
          score: _c2.score || 0,
          gapPct: _c2.gapPct || 0,
          confirmed: false
        });
      }
    }
  } catch (_eSL) { sells = []; }
  /* [BUY-LV][V7-分层][BUY-层] 买点层: 支撑关键位(下方支撑) + 裸K验真. 与卖出侧镜像.
     取法: qyKeyLevel 候选池(前期显著低点 base3 / 缺口下沿 base2 / 整数关口 base1 / 中枢下沿 base2.5)
           + ATR 自适应窗打分择优, 内部恒取 key<price 的下方关键位, 无需传 dir.
     验真: qyConfirmBuy 三条件 —— 触及关键位(l<=key) 且 收盘收回上方(c>key) 且 下影>=实体.
     语义: 只有验真成立才给 dir="已到" state="可买"; 未成立只作价格地图上的支撑位显示, 绝不提醒.
     与 scan_buys 三档互不覆盖: 本数组是"价位口径", A 是"档位口径", 两条通道分别上屏. */
  var buysLv = [];
  try {
    var _tiersWb = [];
    try {
      for (var _tWb = 0; _tWb < (rank || []).length; _tWb++) {
        var _rWb = rank[_tWb];
        if (!_rWb || !(_rWb.trig > 0) || !(_rWb.stop > 0)) continue;
        _tiersWb.push({ name: String(_rWb.name || ""), trig: _rWb.trig, stop: _rWb.stop });
      }
    } catch (_eTWb) { _tiersWb = []; }
    var _blKey = (typeof qyKeyLevel === "function") ? qyKeyLevel(bars, zs, price, _tiersWb) : null;
    if (_blKey && _blKey.key > 0) {
      var _blCf = (typeof qyConfirmBuy === "function") ? qyConfirmBuy(bars, _blKey.key) : { ok: false, note: "验真函数缺失" };
      /* [POS-6] 位置效应: 独立于裸K验真的一维, 只调整 score, 不改 ok 判定 */
      var _pos = (typeof qyPosGrade === "function") ? qyPosGrade(bars) : { grade: "NA", mult: 1, note: "位置函数缺失" };
      buysLv.push({
        name: "支撑" + _blKey.src,
        trig: Math.round(_blKey.key * 100) / 100,
        kind: "support",
        dir: (_blCf && _blCf.ok) ? "已到" : "未到",
        up: false,
        state: (_blCf && _blCf.ok) ? "可买" : "待验真",
        why: (_blKey.why || "") + " | " + ((_blCf && _blCf.note) || "") + " | " + _pos.note,
        score: Math.round((_blKey.score || 0) * (_pos.mult || 1) * 10) / 10,
        posGrade: _pos.grade, posMult: _pos.mult, scoreRaw: _blKey.score || 0,
        gapPct: _blKey.gapPct || 0,
        confirmed: !!(_blCf && _blCf.ok)
      });
      /* 候选池里其余支撑位只做地图显示, 不参与提醒 */
      var _blC = _blKey.cands || [];
      for (var _bq = 0; _bq < _blC.length; _bq++) {
        var _c2b = _blC[_bq];
        if (!_c2b || !(_c2b.key > 0)) continue;
        if (Math.abs(_c2b.key - _blKey.key) < 1e-9) continue;
        buysLv.push({
          name: "支撑" + _c2b.src,
          trig: Math.round(_c2b.key * 100) / 100,
          kind: "support",
          dir: "未到",
          up: false,
          state: "参考",
          why: (_c2b.why || "") + " (候选, 非最优)",
          score: _c2b.score || 0,
          gapPct: _c2b.gapPct || 0,
          confirmed: false
        });
      }
    }
  } catch (_eBL) { buysLv = []; }
   /* ===== [A2] 仓位文案: 由 L2 结论 + scan_buys 首档可做买点拼出 (与 hsCompute 完全同构) ===== */
   var capTxt = "";
   try {
     var _firstOK = null;
     for (var _bi2 = 0; _bi2 < A.length; _bi2++) {
       var _r2 = A[_bi2];
       if (_r2 && _r2.enabled !== false && _r2.trig > 0 && _r2.shares > 0 && _r2.affordable !== false) { _firstOK = _r2; break; }
     }
     if (_firstOK) {
       capTxt = "买入(" + (_firstOK.name || "买点") + ") " + _firstOK.shares + "股 · 止损 " +
                (Math.round(_firstOK.stop * 100) / 100) + " · 风险" + Math.round(_riskNow) + "元";
       if (_firstOK.stop > 0 && price > _firstOK.stop) {
         capTxt += " (距 " + ((price - _firstOK.stop) / price * 100).toFixed(2) + "%)";
       }
       capTxt += " · 人工确认后手动下单";
       var _otherOK = 0;
       for (var _bi3 = 0; _bi3 < A.length; _bi3++) { if (A[_bi3] && A[_bi3] !== _firstOK && A[_bi3].enabled !== false && A[_bi3].trig > 0 && A[_bi3].shares > 0 && A[_bi3].affordable !== false) _otherOK++; }
       if (_otherOK > 0) capTxt += " · 另有" + _otherOK + "档可做";
       /* [FIX-ENREASON-NATIVE] 与 WebView 侧同步: 被拦档位在顶部告知 */
       var _blkN1n = 0;
       for (var _bi5n = 0; _bi5n < A.length; _bi5n++) { if (A[_bi5n] && A[_bi5n].enabled === false && A[_bi5n].trig > 0 && (A[_bi5n].enReason || A[_bi5n].acct_reason)) _blkN1n++; }
       if (_blkN1n > 0) capTxt += " · 另有" + _blkN1n + "档被规则拦截(见下方观察区)";
     } else {
       var _watchN = 0;
       for (var _bi4 = 0; _bi4 < A.length; _bi4++) { if (A[_bi4] && A[_bi4].enabled !== false && A[_bi4].trig > 0) _watchN++; }
       capTxt = "今天没有可做的买点" + (_watchN > 0 ? (" · 到位区" + _watchN + "档待人工确认") : "");
       var _blkN2n = 0;
       for (var _bi6n = 0; _bi6n < A.length; _bi6n++) { if (A[_bi6n] && A[_bi6n].enabled === false && A[_bi6n].trig > 0 && (A[_bi6n].enReason || A[_bi6n].acct_reason)) _blkN2n++; }
       if (_blkN2n > 0) capTxt += " · 另有" + _blkN2n + "档被规则拦截(见下方观察区)";
     }
     if (L2 && L2.grade) capTxt = "[" + L2.grade + "] " + capTxt;
     /* [QY-DECIDE] 决策层接线(原生侧): 与 WebView 侧同构, 风险额用 _riskNow。 */
     try {
       var _decN = qyDecide({ price: price, A: A, pc: pc, L2: L2, riskAmount: _riskNow });
       if (_decN.act === "卖") {
         capTxt = "卖出 · " + _decN.why;
       } else if (_decN.act === "不买") {
         capTxt = "不买 · " + _decN.why;
       } else if (_decN.act === "买") {
         capTxt = "买入 " + _decN.size + "股 · 止损 " + _decN.stop + " · " + _decN.why;
       } else {
         capTxt = "等 · " + _decN.why;
       }
     } catch (_eDECN) { }
   } catch (_eCT) { capTxt = "今天没有可做的买点"; }
   /* ===== 账本(账户层持久化) =====
      1) 读: 上次保存的多股票分账与总资金
      2) 写: 本次手填的持仓 upsert 回账本(清仓则该股从账本移除)
      3) 注入: 只读快照交给前端显示, 前端不写文件
      任何 IO 异常都降级为空账本, 绝不阻断看盘。 */
   var _ledger = null;
   try {
     var _fm = FileManager.local();
     var _base = _fm.documentsDirectory();
     _ledger = LEDGER.load(_fm, _base, _TOTAL);
     /* 守卫: 只有读到有效持仓才写账本。
        upsert 的语义是"hold 无效 = 清仓该股", 若在换股/读不到持仓时传 null,
        会把该股从 acct_ledger.json 删掉并存盘 -> 这就是换股后持仓消失的真正原因。
        因此: 有持仓 -> 覆盖写入; 无持仓 -> 什么都不做(保留账本原样)。 */
     /* [P18b] 已持仓但没有锁定止损: 用当日首个可用买点的结构止损补锁一次。
        posLockStop 内部有「已锁定不覆盖」短路, 重复运行不会改动已有值。
        仅当本票有真实持仓(posMine)时才补, 空仓绝不留孤立 stop。 */
     if (posMine && pos && pos.shares > 0 && pos.cost > 0 && !(pos.stop > 0)) {
       try {
         var _hintStop = 0;
         for (var _hi = 0; _hi < A.length; _hi++) {
           var _hr = A[_hi];
           if (_hr && _hr.enabled !== false && _hr.trig > 0 && _hr.stop > 0) { _hintStop = _hr.stop; break; }
         }
         if (_hintStop > 0) {
           var _lk = posLockStop(_CODE, _hintStop);
           if (_lk && _lk.ok) { pos = posLoad(_CODE); }
         }
       } catch (_eLK) { tr("autoLockStop.FAIL", String(_eLK && _eLK.message || _eLK)); }
     }
     if (posMine && pos && pos.shares > 0 && pos.cost > 0) {
       var _hold = { cost: pos.cost, shares: pos.shares, stop: pos.stop || null };
       _ledger.positions = LEDGER.upsert(_ledger.positions, _CODE, _hold, todayYmd());
       LEDGER.save(_fm, _base, _ledger);
     }
   } catch (eL) { tr("ledger.FAIL", String(eL && eL.message || eL)); }
   /* ===== [A2] 页面 rank 行: 由 scan_buys 三档直接映射 (取代原 qualified/watch 两分) ===== */
   var _rankRows = [];
   try {
     for (var _ri = 0; _ri < A.length; _ri++) {
       var _rr = A[_ri];
       if (!_rr) continue;
       var _rstate;
       if (_rr.enabled === false) _rstate = "不可做";
       else if (!(_rr.trig > 0)) _rstate = "无触发价";
       else if (_rr.shares > 0) _rstate = "可做";
       else _rstate = "观察区";
       _rankRows.push({ no: _rr.no, name: _rr.name, trig: _rr.trig, entry: _rr.entry, stop: _rr.stop,
                        rr: _rr.rr || 0, shares: _rr.shares || 0, enabled: (_rr.enabled !== false),
                        state: _rstate, tag: "启运 L1/L2",
                        gapPct: (_rr.trig > 0 && price > 0) ? ((price - _rr.trig) / price) : 0,
                        dir: _rr.dir || 0, sizeNote: _rr.sizeNote || "", acct_reason: _rr.acct_reason || "", enReason: _rr.enReason || "",
                         l2Grade: _rr.l2Grade || "", l2Hint: _rr.l2Hint || "", l2Blocked: !!_rr.l2Blocked,
                         /* [L3-BIND] 宿主侧同样只透传, 不改 enabled 不挪位 */
                         l3Tag: _rr.l3Tag || "L3 未判", l3Text: _rr.l3Text || "", l3Detail: _rr.l3Detail || "", l3Lvl: (_rr.l3Lvl === undefined ? null : _rr.l3Lvl) });
     }
   } catch (_eRR) { _rankRows = []; }
   var ctx = { code: _CODE, name: info.name, price: price, cash: _CASH, capTxt: capTxt,
     st: st, zs: zs, pb: pb, rank: _rankRows, pos: pc, posRaw: pos,
     rankV6: null, all: A,
     blist: A, sells: sells, buysLv: buysLv, alerts: alerts, top1: top1, ledger: _ledger,
     chgPct: chgPct0, volTxt: volTxt0, bars: bars, L2: L2, flow: _flowL3 };  /* [L3-SCOPE-FIX] let 不跨函数, showWeb 读不到 _flowL3, 必须经 ctx 带出 */
  // 落盘: posSave 内部按 pos.code 分键写入, 只会动本票那一条
  /* 尾部写回只允许写"有持仓"的票: 空模板写回会 delete all[code],
     换股或读不到持仓时就会把别人写成空仓。 */
  /* 前置录入时已 posSave 落库; 这里的写回只在未弹窗(直接看)且确有空缺时补一次,
     绝不能用空模板写回, 否则会把我别人那条 delete 掉。 */
  if (!_SWITCHED && _PRE_POS === null
      && pos && pos.code && String(pos.code) === String(_CODE)
      && pos.cost > 0 && pos.shares > 0) posSave(pos);
  var webOK = false;
  var _webErr = null;
  var _nextCode = null;
  try {
    if (typeof showWeb === "function") { _nextCode = await showWeb(ctx); webOK = true; }
  } catch (e) {
    webOK = false;
    _webErr = e;
  }
  if (!webOK) {
    // 诊断: 把 WebView 失败原因写文件, 便于定位 (不阻塞界面)
    try {
      var _fp = fm.joinPath(fm.documentsDirectory(), 'huansu_weberr.txt');
      fm.writeString(_fp, String((_webErr && _webErr.stack) || (_webErr && _webErr.message) || _webErr) + "\n---\n");
    } catch (e0) {}
  }
  if (!webOK) {
    try { await showTable(ctx); }
    catch (e2) {
      var eb = new Alert(); eb.title = "界面加载失败";
      eb.message = String((e2 && e2.message) || e2);
      eb.addCancelAction("关闭");
      try { await alertRun(eb, {}); } catch (_eB) { }
    }
  }
  return _nextCode;
}
main();
