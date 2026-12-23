// Realistic traffic: each client uploads, downloads, inspects and shares its own
// 64 KB objects, checking every download's SHA-256. A few requests are deliberate
// break-in attempts, which must all be refused.
import http from "k6/http";
import crypto from "k6/crypto";
import { check, sleep } from "k6";
import { Counter } from "k6/metrics";

const baseUrl = __ENV.BASE_URL || "http://localhost:8001";
const apiKey = __ENV.S3LITE_API_KEY;
const clients = Number(__ENV.CLIENTS || 1000);
if (!apiKey) throw new Error("S3LITE_API_KEY must be set");

const corrupted = new Counter("corrupted_downloads");
const breakIns = new Counter("unauthorized_requests_accepted");
const attempts = new Counter("unauthorized_requests_sent");

export const options = {
  scenarios: {
    traffic: {
      executor: "ramping-vus",
      stages: [
        { duration: "10s", target: clients },
        { duration: "40s", target: clients },
      ],
      gracefulRampDown: "5s",
    },
  },
  thresholds: {
    http_req_failed: ["rate<0.01"],
    corrupted_downloads: ["count==0"],
    unauthorized_requests_accepted: ["count==0"],
    // Listed so the summary shows each operation on its own line.
    ...Object.fromEntries(
      ["put", "get", "head", "presign", "presigned_get", "list_buckets", "list_objects"].map(
        (name) => [`http_req_duration{name:${name}}`, ["p(95)<1000"]],
      ),
    ),
  },
};

const auth = { "X-API-Key": apiKey };
const bucket = "load-test";
const data = crypto.randomBytes(64 * 1024);
const digest = crypto.sha256(data, "hex");
const objectUrl = (n) => `${baseUrl}/buckets/${bucket}/objects/client-${__VU}/${n}`;

export function setup() {
  const params = { headers: { ...auth, "Content-Type": "application/json" } };
  params.responseCallback = http.expectedStatuses(201, 409);
  http.post(`${baseUrl}/buckets`, JSON.stringify({ name: bucket }), params);
}

function put(n) {
  const r = http.put(
    objectUrl(n),
    { file: http.file(data, "object.bin", "application/octet-stream") },
    { headers: auth, tags: { name: "put" } },
  );
  check(r, { "put ok": (res) => res.status === 200 });
  if (r.status === 200 && r.json("checksum_sha256") !== digest) corrupted.add(1);
}

function download(name, url, headers) {
  const r = http.get(url, { headers, responseType: "binary", tags: { name } });
  check(r, { [`${name} ok`]: (res) => res.status === 200 });
  if (r.status === 200 && crypto.sha256(r.body, "hex") !== digest) corrupted.add(1);
}

function presign(n) {
  const r = http.post(
    `${objectUrl(n)}/presign`,
    JSON.stringify({ method: "GET", expires_in: 60 }),
    { headers: { ...auth, "Content-Type": "application/json" }, tags: { name: "presign" } },
  );
  check(r, { "presign ok": (res) => res.status === 200 });
  if (r.status !== 200) return null;
  return Object.fromEntries(r.json("url").split("?")[1].split("&").map((p) => p.split("=")));
}

const query = (p) => `?expires=${p.expires}&sig=${p.sig}`;

function breakIn(n) {
  const signed = presign(n);
  if (!signed) return;
  const forged = { ...signed, sig: signed.sig.replace(/^./, (c) => (c === "0" ? "1" : "0")) };
  const extended = { ...signed, expires: String(Number(signed.expires) + 3600) };
  const params = (headers) => ({
    headers,
    tags: { name: "break_in" },
    responseCallback: http.expectedStatuses(401),
  });
  const replies = [
    http.get(objectUrl(n), params({})),
    http.get(objectUrl(n), params({ "X-API-Key": "wrong-key" })),
    http.get(objectUrl(n) + query(forged), params({})),
    http.get(objectUrl(n) + query(extended), params({})),
    http.del(objectUrl(n) + query(signed), null, params({})),
  ];
  attempts.add(replies.length);
  breakIns.add(replies.filter((r) => r.status >= 200 && r.status < 300).length);
}

export default function () {
  const n = Math.floor(Math.random() * 3);
  if (__ITER < 3) {
    put(__ITER);
  } else {
    const roll = Math.random() * 100;
    if (roll < 40) download("get", objectUrl(n), auth);
    else if (roll < 65) put(n);
    else if (roll < 80) {
      const r = http.head(objectUrl(n), { headers: auth, tags: { name: "head" } });
      check(r, { "head ok": (res) => res.status === 200 });
    } else if (roll < 90) {
      const signed = presign(n);
      if (signed) download("presigned_get", objectUrl(n) + query(signed), {});
    } else if (roll < 95) {
      const r = http.get(`${baseUrl}/buckets`, { headers: auth, tags: { name: "list_buckets" } });
      check(r, { "list buckets ok": (res) => res.status === 200 });
    } else if (roll < 97) {
      const url = `${baseUrl}/buckets/${bucket}/objects`;
      const r = http.get(url, { headers: auth, tags: { name: "list_objects" } });
      check(r, { "list objects ok": (res) => res.status === 200 });
    } else breakIn(n);
  }
  sleep(0.5 + Math.random());
}
