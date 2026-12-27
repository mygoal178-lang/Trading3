import { useEffect, useMemo, useState } from "react";
import {
  Activity,
  AlertTriangle,
  ArrowDownRight,
  ArrowUpRight,
  Bot,
  CircleDollarSign,
  Clock3,
  Crosshair,
  Gauge,
  Radio,
  Search,
  ShieldCheck,
  Target,
  Wifi,
  WifiOff,
} from "lucide-react";
import {
  Asset,
  AgentResult,
  AgentRunResponse,
  TradePlan,
  fetchMarket,
  runAgents,
  MarketSnapshot,
  WS_URL,
} from "./api";

function money(value: number | null | undefined): string {
  if (value == null) return "-";
  return value.toLocaleString("en-US", {
    style: "currency",
    currency: "USD",
    maximumFractionDigits: value < 1 ? 6 : 2,
  });
}

function signalClass(signal: string): string {
  const s = (signal || "").toUpperCase();
  if (s === "BUY" || s === "LONG" || s === "CONSIDER_LONG") return "sig-buy";
  if (s === "SELL" || s === "SHORT" || s === "CONSIDER_SHORT") return "sig-sell";
  if (s === "NO_TRADE" || s === "INSUFFICIENT_DATA") return "sig-none";
  return "sig-hold";
}

function Sparkline({ values, positive }: { values: number[]; positive: boolean }) {
  if (!values || values.length === 0) return <span className="muted">-</span>;
  const min = Math.min(...values);
  const max = Math.max(...values);
  const points = values
    .map((v, i) => {
      const x = values.length === 1 ? 50 : (i / (values.length - 1)) * 100;
      const y = max === min ? 20 : 38 - ((v - min) / (max - min)) * 34;
      return `${x},${y}`;
    })
    .join(" ");
  return (
    <svg className="spark" viewBox="0 0 100 42" preserveAspectRatio="none">
      <polyline points={points} fill="none" stroke={positive ? "#35d49a" : "#ff647c"} strokeWidth="2.2" />
    </svg>
  );
}

const EMPTY_SNAPSHOT: MarketSnapshot = {
  assets: [],
  count: 0,
  updated_at: null,
  status: "waiting",
  error: null,
  stale: false,
};

export default function App() {
  const [snapshot, setSnapshot] = useState<MarketSnapshot>(EMPTY_SNAPSHOT);
  const [connected, setConnected] = useState(false);
  const [query, setQuery] = useState("");
  const [sort, setSort] = useState<"rank" | "change" | "volume">("rank");
  const [loading, setLoading] = useState(true);

  const [agentSymbol, setAgentSymbol] = useState("BTC");
  const [agentLoading, setAgentLoading] = useState(false);
  const [agentError, setAgentError] = useState<string | null>(null);
  const [agentRun, setAgentRun] = useState<AgentRunResponse | null>(null);

  useEffect(() => {
    let alive = true;
    let socket: WebSocket | null = null;
    let reconnectTimer: ReturnType<typeof setTimeout> | undefined;

    const load = async () => {
      try {
        const data = await fetchMarket();
        if (alive) {
          setSnapshot({
            ...data,
            assets: data.assets ?? [],
            stale: Boolean(data.stale),
          });
        }
      } catch (error) {
        if (alive) {
          setSnapshot((prev) => ({
            ...prev,
            error: error instanceof Error ? error.message : "Unable to load market data",
          }));
        }
      } finally {
        if (alive) setLoading(false);
      }
    };

    load();
    const poll = window.setInterval(load, 60_000);

    const connect = () => {
      if (!alive) return;
      try {
        socket = new WebSocket(WS_URL);
        socket.onopen = () => {
          if (alive) setConnected(true);
        };
        socket.onclose = () => {
          if (alive) {
            setConnected(false);
            reconnectTimer = setTimeout(connect, 4000);
          }
        };
        socket.onerror = () => socket?.close();
        socket.onmessage = (event) => {
          try {
            const message = JSON.parse(event.data as string) as {
              type?: string;
              data?: MarketSnapshot;
            };
            if (
              (message.type === "market_snapshot" || message.type === "market_error") &&
              message.data &&
              alive
            ) {
              setSnapshot({
                ...message.data,
                assets: message.data.assets ?? [],
                stale: Boolean(message.data.stale),
              });
            }
          } catch {
            /* ignore */
          }
        };
      } catch {
        if (alive) setConnected(false);
      }
    };
    connect();

    return () => {
      alive = false;
      window.clearInterval(poll);
      if (reconnectTimer) clearTimeout(reconnectTimer);
      socket?.close();
    };
  }, []);

  const assets = useMemo(() => {
    const list = snapshot.assets ?? [];
    const filtered = list.filter((a) =>
      `${a.name ?? ""} ${a.symbol ?? ""}`.toLowerCase().includes(query.toLowerCase())
    );
    return [...filtered].sort((a, b) => {
      if (sort === "change") return (b.change_24h_pct ?? -Infinity) - (a.change_24h_pct ?? -Infinity);
      if (sort === "volume") return (b.volume_24h_usd ?? 0) - (a.volume_24h_usd ?? 0);
      return (a.rank ?? 9999) - (b.rank ?? 9999);
    });
  }, [snapshot.assets, query, sort]);

  const topSymbols = useMemo(() => {
    return (snapshot.assets ?? []).slice(0, 15).map((a) => a.symbol).filter(Boolean);
  }, [snapshot.assets]);

  const gainers = (snapshot.assets ?? []).filter((a) => (a.change_24h_pct ?? 0) > 0).length;
  const losers = (snapshot.assets ?? []).filter((a) => (a.change_24h_pct ?? 0) < 0).length;
  const updated = snapshot.updated_at
    ? new Date(snapshot.updated_at).toLocaleTimeString()
    : "Waiting for first update";

  let feedLabel = "Waiting for data";
  if (snapshot.status === "live") feedLabel = "Feed live";
  else if (snapshot.status === "stale") feedLabel = "Feed stale";
  else if (snapshot.status === "degraded") feedLabel = "Feed degraded";
  else if (snapshot.status === "unavailable") feedLabel = "Feed unavailable";

  const onAnalyze = async () => {
    if (!agentSymbol.trim()) return;
    setAgentLoading(true);
    setAgentError(null);
    try {
      const data = await runAgents(agentSymbol.trim());
      setAgentRun(data);
    } catch (e) {
      setAgentError(e instanceof Error ? e.message : "Agent run failed");
      setAgentRun(null);
    } finally {
      setAgentLoading(false);
    }
  };

  const analyzeAsset = (symbol: string) => {
    setAgentSymbol(symbol);
    // run after state settles via direct call
    void (async () => {
      setAgentLoading(true);
      setAgentError(null);
      try {
        const data = await runAgents(symbol);
        setAgentRun(data);
      } catch (e) {
        setAgentError(e instanceof Error ? e.message : "Agent run failed");
        setAgentRun(null);
      } finally {
        setAgentLoading(false);
      }
    })();
  };

  const plan: TradePlan | null = agentRun?.trade_plan ?? agentRun?.aggregation?.trade_plan ?? null;
  const agg = agentRun?.aggregation;

  return (
    <main className="app-shell">
      <header className="topbar">
        <div className="brand">
          <div className="brand-mark">
            <Activity size={21} />
          </div>
          <div>
            <strong>
              GROKTRADE <span>AI</span>
            </strong>
            <small>CRYPTO MARKET INTELLIGENCE</small>
          </div>
        </div>
        <div className="top-actions">
          <span className="paper-pill">
            <span className="pulse-dot" /> MONITORING ONLY
          </span>
          <span className={`connection ${connected ? "online" : ""}`}>
            {connected ? <Wifi size={15} /> : <WifiOff size={15} />}
            {connected ? " WebSocket connected" : " REST fallback"}
          </span>
        </div>
      </header>

      <section className="hero">
        <div>
          <div className="eyebrow">
            <Radio size={14} /> MARKET OVERVIEW <span className="live-label">PUBLIC DATA</span>
          </div>
          <h1>
            Market intelligence, <em>without the guesswork.</em>
          </h1>
          <p>
            Top 50 assets plus a 10-agent research desk with suggested entry, stop, and take-profit
            levels. Research only — no live orders.
          </p>
        </div>
        <div className="refresh-card">
          <Clock3 size={16} />
          <div>
            <small>LAST SNAPSHOT</small>
            <strong>{updated}</strong>
          </div>
        </div>
      </section>

      <div className="notice">
        <ShieldCheck size={17} />
        <span>
          <b>No live trading.</b> Agent signals and TP/SL levels are research ideas only. You place
          any Binance order yourself. This app never sends exchange orders.
        </span>
      </div>

      <section className="stats-grid">
        <div className="stat-card">
          <div className="stat-head">
            ASSETS TRACKED <Activity size={17} />
          </div>
          <strong>
            {snapshot.count || "-"}
            <small> / 50</small>
          </strong>
          <span className="stat-foot">Ranked by market cap</span>
        </div>
        <div className="stat-card">
          <div className="stat-head">
            GAINERS <ArrowUpRight size={17} />
          </div>
          <strong className="green">{gainers}</strong>
          <span className="stat-foot">Positive 24h change</span>
        </div>
        <div className="stat-card">
          <div className="stat-head">
            LOSERS <ArrowDownRight size={17} />
          </div>
          <strong className="red">{losers}</strong>
          <span className="stat-foot">Negative 24h change</span>
        </div>
        <div className="stat-card">
          <div className="stat-head">
            AGENT SYSTEM <Bot size={17} />
          </div>
          <strong>10 agents</strong>
          <span className="stat-foot">Research desk below</span>
        </div>
      </section>

      {/* ===== AI AGENTS PANEL ===== */}
      <section className="market-panel agents-panel">
        <div className="panel-heading">
          <div>
            <div className="eyebrow">
              <Bot size={14} /> AI AGENTS
            </div>
            <h2>Research desk</h2>
          </div>
          <div className="market-status">RESEARCH ONLY · NO LIVE ORDERS</div>
        </div>

        <div className="agent-controls">
          <label className="search-box agent-symbol">
            <Crosshair size={16} />
            <input
              value={agentSymbol}
              onChange={(e) => setAgentSymbol(e.target.value.toUpperCase())}
              placeholder="Symbol e.g. BTC"
              onKeyDown={(e) => {
                if (e.key === "Enter") void onAnalyze();
              }}
            />
          </label>
          <button className="btn-primary" type="button" disabled={agentLoading} onClick={() => void onAnalyze()}>
            {agentLoading ? "Running agents…" : "Run 10 agents"}
          </button>
          <div className="chip-row">
            {topSymbols.map((s) => (
              <button key={s} type="button" className="chip" onClick={() => analyzeAsset(s)}>
                {s}
              </button>
            ))}
          </div>
        </div>

        {agentError ? (
          <div className="error-banner">
            <AlertTriangle size={16} />
            {agentError}
          </div>
        ) : null}

        {agg ? (
          <div className="consensus-row">
            <div className="consensus-card">
              <small>CONSENSUS</small>
              <strong className={signalClass(agg.signal)}>{agg.signal}</strong>
              <span>score {agg.score?.toFixed?.(3) ?? agg.score} · conf {(agg.confidence * 100).toFixed(0)}%</span>
            </div>
            <div className="consensus-card">
              <small>RISK VETO</small>
              <strong className={agg.risk_veto ? "sig-sell" : "sig-buy"}>
                {agg.risk_veto ? "BLOCKED" : "CLEAR"}
              </strong>
              <span>{agg.risk_veto ? agg.risk_explanation || "Veto active" : "Risk checks passed"}</span>
            </div>
            <div className="consensus-card">
              <small>BIAS</small>
              <strong className={signalClass(plan?.bias || "NONE")}>{plan?.bias || "NONE"}</strong>
              <span>{plan?.action || "-"}</span>
            </div>
          </div>
        ) : null}

        {plan && plan.suggested_entry != null ? (
          <div className="plan-grid">
            <div className="plan-card">
              <Target size={15} />
              <small>ENTRY</small>
              <strong>{money(plan.suggested_entry)}</strong>
            </div>
            <div className="plan-card plan-sl">
              <small>STOP LOSS</small>
              <strong>{money(plan.stop_loss)}</strong>
            </div>
            <div className="plan-card plan-tp">
              <small>TAKE PROFIT 1</small>
              <strong>{money(plan.take_profit_1)}</strong>
              <span>R:R {plan.risk_reward_1 ?? "-"}</span>
            </div>
            <div className="plan-card plan-tp">
              <small>TAKE PROFIT 2</small>
              <strong>{money(plan.take_profit_2)}</strong>
              <span>R:R {plan.risk_reward_2 ?? "-"}</span>
            </div>
            <div className="plan-card">
              <small>SUPPORT</small>
              <strong>{money(plan.support)}</strong>
            </div>
            <div className="plan-card">
              <small>RESISTANCE</small>
              <strong>{money(plan.resistance)}</strong>
            </div>
          </div>
        ) : null}

        {plan?.notes && plan.notes.length > 0 ? (
          <ul className="plan-notes">
            {plan.notes.map((n, i) => (
              <li key={i}>{n}</li>
            ))}
          </ul>
        ) : null}

        {plan?.disclaimer ? <p className="plan-disclaimer">{plan.disclaimer}</p> : null}

        {agentRun?.results ? (
          <div className="agent-grid">
            {agentRun.results.map((r: AgentResult) => (
              <div key={r.agent_id} className="agent-card">
                <div className="agent-card-top">
                  <b>{r.agent_name}</b>
                  <span className={`sig-pill ${signalClass(r.signal)}`}>{r.signal}</span>
                </div>
                <div className="agent-meta">
                  conf {(r.confidence * 100).toFixed(0)}% · {r.status}
                  {r.duration_ms != null ? ` · ${r.duration_ms.toFixed(0)}ms` : ""}
                </div>
                <p>{r.explanation}</p>
              </div>
            ))}
          </div>
        ) : (
          <div className="empty agents-empty">
            Pick a symbol and run the 10 agents to see votes and a research TP/SL plan.
          </div>
        )}
      </section>

      {/* ===== MARKET WATCH ===== */}
      <section className="market-panel" style={{ marginTop: 18 }}>
        <div className="panel-heading">
          <div>
            <div className="eyebrow">
              <Gauge size={14} /> MARKET WATCH
            </div>
            <h2>Top cryptocurrencies</h2>
          </div>
          <div className="market-status">
            <span className={`status-dot ${snapshot.status === "live" ? "ok" : ""}`} />
            {feedLabel}
          </div>
        </div>

        {snapshot.error ? (
          <div className="error-banner">
            <AlertTriangle size={16} />
            {snapshot.error}. Check backend connectivity and provider rate limits.
          </div>
        ) : null}

        {snapshot.stale && !snapshot.error ? (
          <div className="error-banner">
            <AlertTriangle size={16} />
            Market data is stale. Waiting for a successful refresh.
          </div>
        ) : null}

        <div className="toolbar">
          <label className="search-box">
            <Search size={16} />
            <input
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="Search coin or symbol..."
            />
          </label>
          <select
            value={sort}
            onChange={(e) => setSort(e.target.value as "rank" | "change" | "volume")}
          >
            <option value="rank">Market cap rank</option>
            <option value="change">24h change</option>
            <option value="volume">24h volume</option>
          </select>
        </div>

        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>ASSET</th>
                <th>PRICE</th>
                <th>24H CHANGE</th>
                <th>7D TREND</th>
                <th>MARKET CAP</th>
                <th>24H VOLUME</th>
                <th>ANALYZE</th>
              </tr>
            </thead>
            <tbody>
              {loading && assets.length === 0 ? (
                <tr>
                  <td colSpan={7} className="empty">
                    Loading live market data…
                  </td>
                </tr>
              ) : null}
              {!loading && assets.length === 0 ? (
                <tr>
                  <td colSpan={7} className="empty">
                    No matching assets found.
                  </td>
                </tr>
              ) : null}
              {assets.map((asset) => (
                <AssetRow key={asset.id} asset={asset} onAnalyze={analyzeAsset} />
              ))}
            </tbody>
          </table>
        </div>

        <div className="table-footer">
          <span>
            Showing {assets.length} of {snapshot.count} assets
          </span>
          <span>Refresh target: 60 seconds · Source: CoinGecko</span>
        </div>
      </section>

      <footer>
        <div className="footer-brand">
          <CircleDollarSign size={17} /> GROKTRADE AI
        </div>
        <span>Research only. No real-money trading is enabled in this application.</span>
        <span className="version">V1.0 · AGENTS + LEVELS</span>
      </footer>
    </main>
  );
}

function AssetRow({
  asset,
  onAnalyze,
}: {
  asset: Asset;
  onAnalyze: (symbol: string) => void;
}) {
  const change = asset.change_24h_pct;
  const positive = (change ?? 0) >= 0;
  const sparkline = asset.sparkline_7d ?? [];

  return (
    <tr>
      <td>
        <div className="asset-cell">
          <span className="rank">{asset.rank ?? "-"}</span>
          {asset.image ? (
            <img src={asset.image} alt="" />
          ) : (
            <span className="coin-placeholder">{(asset.symbol ?? "?").slice(0, 1)}</span>
          )}
          <div>
            <b>{asset.name}</b>
            <small>{asset.symbol}</small>
          </div>
        </div>
      </td>
      <td className="price">{money(asset.price_usd)}</td>
      <td>
        <span className={`change ${positive ? "green-bg" : "red-bg"}`}>
          {positive ? "+" : ""}
          {change == null ? "-" : `${change.toFixed(2)}%`}
        </span>
      </td>
      <td className="spark-cell">
        <Sparkline values={sparkline} positive={positive} />
      </td>
      <td>{money(asset.market_cap_usd)}</td>
      <td>{money(asset.volume_24h_usd)}</td>
      <td>
        <button type="button" className="chip" onClick={() => onAnalyze(asset.symbol)}>
          Agents
        </button>
      </td>
    </tr>
  );
}
