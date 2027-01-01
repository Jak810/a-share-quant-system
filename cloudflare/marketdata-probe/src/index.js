const INSTRUMENTS = [
  { symbol: "600000", exchange: "SSE", asset_type: "stock", sina: "sh600000", tencent: "sh600000", eastmoney: "1.600000" },
  { symbol: "000001", exchange: "SZSE", asset_type: "stock", sina: "sz000001", tencent: "sz000001", eastmoney: "0.000001" },
  { symbol: "510300", exchange: "SSE", asset_type: "etf", sina: "sh510300", tencent: "sh510300", eastmoney: "1.510300" },
  { symbol: "159919", exchange: "SZSE", asset_type: "etf", sina: "sz159919", tencent: "sz159919", eastmoney: "0.159919" },
  { symbol: "920002", exchange: "BSE", asset_type: "stock", sina: "bj920002", tencent: "bj920002", eastmoney: "0.920002" }
];

const SINA_CODES = INSTRUMENTS.map(item => item.sina).join(",");
const TENCENT_CODES = INSTRUMENTS.map(item => item.tencent).join(",");
const SINA_URL = `https://hq.sinajs.cn/list=${SINA_CODES}`;
const TENCENT_URL = `https://qt.gtimg.cn/q=${TENCENT_CODES}`;

function decodeBody(bytes, charset) {
  try {
    return new TextDecoder(charset || "utf-8").decode(bytes);
  } catch {
    return new TextDecoder().decode(bytes);
  }
}

async function probe(name, url, headers, parser) {
  const started = Date.now();
  try {
    const response = await fetch(url, {
      method: "GET",
      headers,
      redirect: "follow",
      signal: AbortSignal.timeout(12000),
      cf: { cacheTtl: 0, cacheEverything: false }
    });
    const bytes = await response.arrayBuffer();
    const contentType = response.headers.get("content-type") || "";
    const charset = /charset=([^;]+)/i.exec(contentType)?.[1]?.trim();
    const body = decodeBody(bytes, charset || (name.startsWith("sina") ? "gbk" : "utf-8"));
    let parsed = null;
    let parseError = null;
    try {
      parsed = parser(body);
    } catch (error) {
      parseError = String(error?.message || error).slice(0, 200);
    }
    return {
      source: name,
      http_status: response.status,
      ok: response.ok,
      latency_ms: Date.now() - started,
      content_type: contentType,
      response_bytes: bytes.byteLength,
      parsed,
      parse_error: parseError,
      body_excerpt: parsed ? undefined : body.slice(0, 220).replace(/[\\r\\n\\t]+/g, " ")
    };
  } catch (error) {
    return {
      source: name,
      http_status: null,
      ok: false,
      latency_ms: Date.now() - started,
      error: String(error?.message || error).slice(0, 240)
    };
  }
}

function parseSina(body) {
  const quotes = [];
  for (const instrument of INSTRUMENTS) {
    const match = new RegExp(`hq_str_${instrument.sina}="([^"]*)"`).exec(body);
    if (!match) {
      quotes.push({ symbol: instrument.symbol, exchange: instrument.exchange, missing: true });
      continue;
    }
    const fields = match[1].split(",");
    if (fields.length < 6 || !fields[3]) {
      quotes.push({ symbol: instrument.symbol, exchange: instrument.exchange, invalid: true });
      continue;
    }
    quotes.push({
      symbol: instrument.symbol,
      exchange: instrument.exchange,
      name: fields[0],
      open: Number(fields[1]),
      previous_close: Number(fields[2]),
      last: Number(fields[3]),
      high: Number(fields[4]),
      low: Number(fields[5]),
      quote_date: fields[30] || null,
      quote_time: fields[31] || null
    });
  }
  return quotes;
}

function parseTencent(body) {
  const quotes = [];
  for (const instrument of INSTRUMENTS) {
    const match = new RegExp(`v_${instrument.tencent}="([^"]*)"`).exec(body);
    if (!match) {
      quotes.push({ symbol: instrument.symbol, exchange: instrument.exchange, missing: true });
      continue;
    }
    const fields = match[1].split("~");
    if (fields.length < 6 || !fields[3]) {
      quotes.push({ symbol: instrument.symbol, exchange: instrument.exchange, invalid: true });
      continue;
    }
    quotes.push({
      symbol: instrument.symbol,
      exchange: instrument.exchange,
      name: fields[1],
      last: Number(fields[3]),
      previous_close: Number(fields[4]),
      open: Number(fields[5]),
      high: fields[33] ? Number(fields[33]) : null,
      low: fields[34] ? Number(fields[34]) : null,
      quote_time: fields[30] || null
    });
  }
  return quotes;
}

function parseEastmoney(body, instrument) {
  const payload = JSON.parse(body);
  const data = payload?.data;
  if (payload?.rc !== 0 || !data || String(data.f57) !== instrument.symbol) {
    throw new Error("Eastmoney response has no matching quote data");
  }
  return [{
    symbol: instrument.symbol,
    exchange: instrument.exchange,
    name: data.f58,
    last: Number(data.f43) / (instrument.asset_type === "etf" ? 1000 : 100),
    previous_close: Number(data.f60) / (instrument.asset_type === "etf" ? 1000 : 100)
  }];
}

function compareQuotes(results) {
  const bySymbol = {};
  for (const instrument of INSTRUMENTS) {
    const observations = results.flatMap(result =>
      (result.parsed || [])
        .filter(item => item.symbol === instrument.symbol && Number.isFinite(item.last) && item.last > 0)
        .map(item => ({ source: result.source, last: item.last }))
    );
    const values = observations.map(item => item.last);
    bySymbol[instrument.symbol] = {
      exchange: instrument.exchange,
      valid_sources: observations.length,
      prices: observations,
      max_minus_min: values.length > 1 ? Math.max(...values) - Math.min(...values) : null,
      agreement: values.length > 1 ? values.every(value => value === values[0]) : null
    };
  }
  return bySymbol;
}

async function runProbe() {
  const common = {
    "User-Agent": "Mozilla/5.0 (compatible; QiyunMarketDataProbe/1.1)",
    "Accept": "*/*"
  };
  const results = [];
  results.push(await probe("sina_without_referer", SINA_URL, common, parseSina));
  await new Promise(resolve => setTimeout(resolve, 1500));
  results.push(await probe("sina_with_referer", SINA_URL, {
    ...common,
    "Referer": "https://finance.sina.com.cn/"
  }, parseSina));
  await new Promise(resolve => setTimeout(resolve, 1500));
  results.push(await probe("tencent", TENCENT_URL, common, parseTencent));
  await new Promise(resolve => setTimeout(resolve, 1500));
  for (let index = 0; index < INSTRUMENTS.length; index++) {
    const instrument = INSTRUMENTS[index];
    const url = `https://push2.eastmoney.com/api/qt/stock/get?secid=${instrument.eastmoney}&fields=f43,f57,f58,f60`;
    results.push(await probe(`eastmoney_${instrument.symbol}`, url, common, body => parseEastmoney(body, instrument)));
    if (index < INSTRUMENTS.length - 1) await new Promise(resolve => setTimeout(resolve, 1500));
  }

  const counts = Object.fromEntries(results.map(result => [
    result.source,
    (result.parsed || []).filter(item => Number.isFinite(item.last) && item.last > 0).length
  ]));
  return {
    test: "read-only-public-quote-connectivity-batch",
    instruments: INSTRUMENTS,
    tested_at: new Date().toISOString(),
    results,
    parsed_instrument_counts: counts,
    cross_source_comparison: compareQuotes(results),
    scope_limitations: [
      "Four-instrument connectivity sample only; not a full-market scan.",
      "Does not validate Beijing Stock Exchange symbols.",
      "Does not validate auction order-book completeness or official Level-2 data.",
      "Does not certify quote freshness, historical adjustment consistency, rate limits, or production availability."
    ],
    disclaimer: "Connectivity and parser smoke test only; not a market-data quality certification or trading signal."
  };
}

export default {
  async fetch(request, env) {
    const url = new URL(request.url);
    if (url.pathname !== "/probe") return new Response("Not found", { status: 404 });
    if (request.method !== "GET") return new Response("Method not allowed", { status: 405 });
    const authorization = request.headers.get("authorization") || "";
    if (!env.PROBE_TOKEN || authorization !== `Bearer ${env.PROBE_TOKEN}`) {
      return new Response("Unauthorized", { status: 401 });
    }
    const report = await runProbe();
    return new Response(JSON.stringify(report, null, 2), {
      status: 200,
      headers: { "content-type": "application/json; charset=utf-8", "cache-control": "no-store" }
    });
  }
};
