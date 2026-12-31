import http from "k6/http";
import { check } from "k6";

const TARGET_URL = __ENV.TARGET_URL || "http://127.0.0.1:8000/api/v1/sequences/search";
const MODE = __ENV.CACHE_MODE || "warm";
const VUS = Number(__ENV.VUS || 5);
const DURATION = __ENV.DURATION || "30s";

const WARM_QUERIES = [
  { query: "counter-attack through ball goal", filters: { ended_in_goal: true }, top_k: 5 },
  { query: "corner kick header goal", filters: { play_pattern: "From Corner", ended_in_goal: true }, top_k: 5 },
  { query: "high press turnover shot", filters: { ended_in_shot: true }, top_k: 5 },
  { query: "cut-back low cross right byline", filters: {}, top_k: 5 },
];

export const options = {
  vus: VUS,
  duration: DURATION,
  thresholds: {
    http_req_failed: ["rate<0.01"],
  },
};

export default function () {
  let payload;
  if (MODE === "cold") {
    // Append a unique token so Valkey misses both seq_search: and embed: keys.
    const nonce = `${__VU}-${__ITER}-${Date.now()}`;
    const base = WARM_QUERIES[(__VU + __ITER) % WARM_QUERIES.length];
    payload = { ...base, query: `${base.query} probe ${nonce}` };
  } else {
    payload = WARM_QUERIES[(__VU + __ITER) % WARM_QUERIES.length];
  }

  const res = http.post(TARGET_URL, JSON.stringify(payload), {
    headers: { "Content-Type": "application/json" },
    timeout: "10s",
  });
  check(res, {
    "status is 200": (r) => r.status === 200,
    "has datasets": (r) => {
      try {
        const ds = r.json("datasets");
        return Array.isArray(ds) && ds.length > 0;
      } catch (_err) {
        return false;
      }
    },
  });
}
