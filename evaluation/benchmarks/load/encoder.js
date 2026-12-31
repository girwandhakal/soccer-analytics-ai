import http from "k6/http";
import { check } from "k6";

const TARGET_URL = __ENV.TARGET_URL || "http://127.0.0.1:3001/v1/embed";
const BATCH_SIZE = Number(__ENV.BATCH_SIZE || 1);
const IS_QUERY = (__ENV.IS_QUERY || (BATCH_SIZE === 1 ? "true" : "false")) === "true";
const VUS = Number(__ENV.VUS || 4);
const DURATION = __ENV.DURATION || "30s";
const PROFILE = __ENV.PROFILE || "steady";

const TEXT_POOL = [
  "Argentina counter-attack through ball goal in the Final",
  "high press turnover immediate shot after interception",
  "cut-back low cross from the right byline ending in a goal",
  "corner kick aerial header into crowded penalty area",
  "long diagonal switch from goalkeeper goal kick under pressure",
  "slow patient build-up sideways against a compact low block",
  "quick throw-in combination play into the penalty box",
  "indirect free kick floated toward the far post",
];

function buildBatch(size, seed) {
  const texts = [];
  for (let i = 0; i < size; i += 1) {
    texts.push(TEXT_POOL[(seed + i) % TEXT_POOL.length]);
  }
  return texts;
}

export const options =
  PROFILE === "ramp"
    ? {
        stages: [
          { duration: "10s", target: 1 },
          { duration: "20s", target: 4 },
          { duration: "20s", target: 8 },
          { duration: "10s", target: 0 },
        ],
        thresholds: {
          http_req_failed: ["rate<0.01"],
        },
      }
    : {
        vus: VUS,
        duration: DURATION,
        thresholds: {
          http_req_failed: ["rate<0.01"],
        },
      };

export default function () {
  const body = JSON.stringify({
    texts: buildBatch(BATCH_SIZE, __VU + __ITER),
    is_query: IS_QUERY,
    normalize: true,
  });
  const res = http.post(TARGET_URL, body, {
    headers: { "Content-Type": "application/json" },
    timeout: "10s",
  });
  check(res, {
    "status is 200": (r) => r.status === 200,
    "batch length matches": (r) => {
      try {
        const embeddings = r.json("embeddings");
        return Array.isArray(embeddings) && embeddings.length === BATCH_SIZE;
      } catch (_err) {
        return false;
      }
    },
  });
}
