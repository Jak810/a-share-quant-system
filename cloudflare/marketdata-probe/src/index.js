const SYMBOL = "sh600000";
const SINA_URL = "https://hq.sinajs.cn/list=sh600000";
const TENCENT_URL = "https://qt.gtimg.cn/q=sh600000";
const EASTMONEY_URL = "https://push2.eastmoney.com/api/qt/stock/get?secid=1.600000&fields=f43,f57,f58,f60";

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
      signal: AbortSignal.timeout(10000),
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
      parseError = String(error?.message || error).slice(0, 160);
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
      body_excerpt: parsed ? undefined : body.slice(0, 180).replace(/[\r\n\t]+/g, " ")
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
  const match = /hq_str_sh600000="([^"]*)"/.exec(body);
  if (!match) throw new Error("Sina quote variable missing");
  const fields = match[1].split(",");
  if (fields.length < 6) throw new Error("Sina quote fields incomplete");
  return {
    symbol: "600000",
    name: fields[0],
    open: Number(fields[1]),
    previous_close: Number(fields[2]),
    last: Number(fields[3]),
    high: Number(fields[4]),
    low: Number(fields[5])
  };
}

function parseTencent(body) {
  const match = /v_sh600000="([^"]*)"/.exec(body);
  if (!match) throw new Error("Tencent quote variable missing");
  const fields = match[1].split("~");
  if (fields.length < 6) throw new Error("Tencent quote fields incomplete");
  return {
    symbol: fields[2],
    name: fields[1],
    last: Number(fields[3]),
    previous_close: Number(fields[4]),
    open: Number(fields[5]),
    quote_time: fields[30] || null
  };
}

function parseEastmoney(body) {
  const payload = JSON.parse(body);
  if (!payload || payload.rc !== 0 || !payload.data) {
    throw new Error("Eastmoney response has no quote data");
  }
  const data = payload.data;
  return {
    symbol: data.f57,
    name: data.f58,
    last: Number(data.f43) / 100,
    previous_close: Number(data.f60) / 100
  };
}

async function runProbe() {
  const common = {
    "User-Agent": "Mozilla/5.0 (compatible; QiyunMarketDataProbe/1.0)",
    "Accept": "*/*"
  };
  const results = [];
  results.push(await probe("sina_without_referer", SINA_URL, common, parseSina));
  await new Promise(resolve => setTimeout(resolve, 1200));
  results.push(await probe("sina_with_referer", SINA_URL, {
    ...common,
    "Referer": "https://finance.sina.com.cn/"
  }, parseSina));
  await new Promise(resolve => setTimeout(resolve, 1200));
  results.push(await probe("tencent", TENCENT_URL, common, parseTencent));
  await new Promise(resolve => setTimeout(resolve, 1200));
  results.push(await probe("eastmoney", EASTMONEY_URL, common, parseEastmoney));

  const validPrices = results
    .filter(item => item.parsed && Number.isFinite(item.parsed.last) && item.parsed.last > 0)
    .map(item => ({ source: item.source, last: item.parsed.last }));
  return {
    test: "read-only-public-quote-connectivity",
    symbol: "600000",
    exchange: "SSE",
    tested_at: new Date().toISOString(),
    results,
    cross_source_price_check: {
      valid_sources: validPrices.length,
      prices: validPrices,
      max_minus_min: validPrices.length > 1
        ? Math.max(...validPrices.map(item => item.last)) - Math.min(...validPrices.map(item => item.last))
        : null
    },
    disclaimer: "Connectivity smoke test only; not a market-data quality certification or trading signal."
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
