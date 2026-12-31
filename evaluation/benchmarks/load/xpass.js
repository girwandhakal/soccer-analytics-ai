import http from "k6/http";
import { check } from "k6";

const TARGET_URL = __ENV.TARGET_URL || "http://127.0.0.1:3003/v1/predict";
const ALIAS = __ENV.MODEL_ALIAS || "champion";
const VUS = Number(__ENV.VUS || 10);
const DURATION = __ENV.DURATION || "30s";
const PROFILE = __ENV.PROFILE || "steady";

// Varied valid pitch geometry so requests exercise counterfactual perturbations realistically.
const PAYLOADS = [
  { start_x: 60.0, start_y: 40.0, end_x: 78.0, end_y: 44.0, under_pressure: false, height_name: "Ground Pass", is_cross: false },
  { start_x: 42.0, start_y: 22.0, end_x: 68.0, end_y: 34.0, under_pressure: true, height_name: "Low Pass", is_cross: false },
  { start_x: 96.0, start_y: 10.0, end_x: 112.0, end_y: 38.0, under_pressure: true, height_name: "High Pass", is_cross: true },
  { start_x: 28.0, start_y: 55.0, end_x: 52.0, end_y: 62.0, under_pressure: false, height_name: "Ground Pass", is_cross: false },
  { start_x: 75.0, start_y: 65.0, end_x: 102.0, end_y: 45.0, under_pressure: false, height_name: "Low Pass", is_cross: false },
];

export const options =
  PROFILE === "ramp"
    ? {
        stages: [
          { duration: "10s", target: 1 },
          { duration: "20s", target: 5 },
          { duration: "20s", target: 10 },
          { duration: "20s", target: 25 },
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
  const sample = PAYLOADS[(__VU + __ITER) % PAYLOADS.length];
  const body = JSON.stringify({ ...sample, model_alias: ALIAS });
  const res = http.post(TARGET_URL, body, {
    headers: { "Content-Type": "application/json" },
    timeout: "5s",
  });
  check(res, {
    "status is 200": (r) => r.status === 200,
    "alias matches": (r) => {
      try {
        return r.json("model_alias") === ALIAS;
      } catch (_err) {
        return false;
      }
    },
  });
}
