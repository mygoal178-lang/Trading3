export type Asset = {
  id: string;
  symbol: string;
  name: string;
  image: string | null;
  rank: number | null;
  price_usd: number | null;
  market_cap_usd: number | null;
  volume_24h_usd: number | null;
  change_24h_pct: number | null;
  high_24h_usd: number | null;
  low_24h_usd: number | null;
  sparkline_7d: number[];
  provider_updated_at: string | null;
};

export type MarketSnapshot = {
  assets: Asset[];
  count: number;
  updated_at: string | null;
  status: "live" | "waiting" | "stale" | "degraded" | "unavailable";
  error: string | null;
  stale?: boolean;
};

export type AgentResult = {
  agent_id: string;
  agent_name: string;
  status: string;
  signal: string;
  confidence: number;
  explanation: string;
  supporting_indicators?: Record<string, unknown>;
  duration_ms?: number;
  error?: string | null;
};

export type TradePlan = {
  bias: string;
  action: string;
  symbol?: string | null;
  reference_price?: number | null;
  suggested_entry?: number | null;
  stop_loss?: number | null;
  take_profit_1?: number | null;
  take_profit_2?: number | null;
  risk_reward_1?: number | null;
  risk_reward_2?: number | null;
  atr?: number | null;
  atr_proxy?: number | null;
  atr_source?: string | null;
  support?: number | null;
  resistance?: number | null;
  position_sizing?: {
    ok?: boolean;
    suggested_qty?: number;
    notional_usd?: number;
    risk_budget_usd?: number;
    loss_if_stopped_usd?: number;
  } | null;
  method?: string | null;
  notes?: string[];
  research_only?: boolean;
  disclaimer?: string;
};

export type AgentRunResponse = {
  mode: string;
  live_trading: boolean;
  symbol: string | null;
  reference_price: number | null;
  binance?: {
    used?: boolean;
    interval?: string;
    candles?: number;
    depth_spread_bps?: number;
    error?: string;
  };
  results: AgentResult[];
  aggregation: {
    signal: string;
    score: number;
    confidence: number;
    explanation: string;
    risk_veto: boolean;
    risk_explanation?: string | null;
    trade_plan?: TradePlan;
  };
  trade_plan: TradePlan;
};

const API_BASE = (import.meta.env.VITE_API_BASE_URL || "").replace(/\/$/, "");
export const WS_URL = import.meta.env.VITE_WS_URL || (
  typeof window !== "undefined"
    ? `${window.location.protocol === "https:" ? "wss" : "ws"}://${window.location.host}/ws/market`
    : "ws://localhost:8000/ws/market"
);

export async function fetchMarket(): Promise<MarketSnapshot> {
  const response = await fetch(`${API_BASE}/api/market/assets`);
  if (!response.ok) throw new Error(`Market API returned ${response.status}`);
  const data = (await response.json()) as MarketSnapshot;
  return {
    assets: data.assets ?? [],
    count: data.count ?? 0,
    updated_at: data.updated_at ?? null,
    status: data.status ?? "waiting",
    error: data.error ?? null,
    stale: Boolean(data.stale),
  };
}

export async function runAgents(symbol: string, interval = "1h"): Promise<AgentRunResponse> {
  const qs = new URLSearchParams({ symbol: symbol.trim(), interval });
  const response = await fetch(`${API_BASE}/api/agents/run?${qs.toString()}`, { method: "POST" });
  if (!response.ok) {
    const text = await response.text();
    throw new Error(text || `Agents API returned ${response.status}`);
  }
  return response.json() as Promise<AgentRunResponse>;
}
