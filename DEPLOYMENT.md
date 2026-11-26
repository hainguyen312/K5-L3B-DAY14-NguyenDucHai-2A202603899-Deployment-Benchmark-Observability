# Deployment Information

> Agent được deploy là agent Part 6 trong `06-lab-complete/` (bản đạt `PASS 12/12`).

## Public URL

https://agent-production-39c5d3d8.up.railway.app

Deploy ngày 2026-11-26 lên Railway (project `k5-day14-agent`, environment `production`, region `iad`): service `agent` (Dockerfile) + service `Redis` (`redis:8.2`, có volume).

## Platform

Railway — build bằng `06-lab-complete/Dockerfile` theo `06-lab-complete/railway.toml`
(`builder = "DOCKERFILE"`, `healthcheckPath = "/health"`), Redis là một service Redis trong cùng project Railway.

(Phương án thay thế: Render Blueprint `06-lab-complete/render.yaml` — web service Docker + Key Value Redis, `AGENT_API_KEY` khai báo `sync: false`.)

## Cách deploy (Railway)

```bash
npm i -g @railway/cli
railway login
cd 06-lab-complete
railway init                       # tạo project
railway add --database redis       # thêm Redis vào project
railway variables --set "AGENT_API_KEY=<key-bí-mật-tự-sinh>" \
                  --set "ENVIRONMENT=production" \
                  --set 'REDIS_URL=${{Redis.REDIS_URL}}'
railway up                         # build Dockerfile + deploy
railway domain                     # cấp public URL
```

## Test Commands

Đặt `BASE` là URL public và `AGENT_API_KEY` là key đã đặt trên Railway (không ghi key vào file này):

```bash
curl -sS -o /dev/null -w '%{http_code}\n' "$BASE/health"     # 200
curl -sS -o /dev/null -w '%{http_code}\n' "$BASE/ready"      # 200
curl -sS -o /dev/null -w '%{http_code}\n' -X POST "$BASE/ask" -H 'Content-Type: application/json' -d '{"question":"Hello"}'   # 401
curl -sS -o /dev/null -w '%{http_code}\n' -X POST "$BASE/ask" -H 'Content-Type: application/json' -H "X-API-Key: $AGENT_API_KEY" -d '{"question":"Hello"}'   # 200
```

Kết quả:

```text
$ curl -sS -o /dev/null -w '%{http_code}\n' "$BASE/health"
200
$ curl -sS -o /dev/null -w '%{http_code}\n' "$BASE/ready"
200
$ curl -sS -o /dev/null -w '%{http_code}\n' -X POST "$BASE/ask" -H 'Content-Type: application/json' -d '{"question":"Hello"}'
401
$ curl -sS -o /dev/null -w '%{http_code}\n' -X POST "$BASE/ask" -H 'Content-Type: application/json' -H "X-API-Key: $AGENT_API_KEY" -d '{"question":"Hello"}'
200
```

Nội dung response:

```text
$ curl -s "$BASE/health"
{"status":"ok","environment":"production"}
$ curl -s "$BASE/ready"
{"status":"ready","redis":"ok"}
$ curl -s -X POST "$BASE/ask" -H 'Content-Type: application/json' -H "X-API-Key: $AGENT_API_KEY" -d '{"question":"What is deployment?"}'
{"question":"What is deployment?","answer":"Deployment là quá trình đưa code từ máy bạn lên server để người khác dùng được.","usage":{"input_tokens":4,"output_tokens":19,"cost_usd":1.2e-05}}
```

Rate limit trên cloud (12 request liên tiếp, đã dùng 2 lượt ở trên, giới hạn 10/phút):

```text
200 200 200 200 200 200 200 200 429 429 429 429
```

Kiểm tra thêm bằng script chấm:

```text
$ python check_production_ready.py --static-only --public-url https://agent-production-39c5d3d8.up.railway.app
✅ 12. Public URL ready (Railway / Render config)
     ✅ railway.toml: builder + healthcheckPath = "/health"
     ✅ App lắng nghe theo biến PORT do platform cấp
     ✅ Public URL: GET https://agent-production-39c5d3d8.up.railway.app/health → 200
```

## Environment Variables Set (trên Railway → Variables, không ghi trong code)

| Biến | Giá trị |
|---|---|
| `AGENT_API_KEY` | secret, sinh ngẫu nhiên (vd `openssl rand -hex 24`) |
| `REDIS_URL` | tham chiếu `${{Redis.REDIS_URL}}` của service Redis |
| `ENVIRONMENT` | `production` |
| `PORT` | do Railway tự cấp, `CMD` của Dockerfile đọc `${PORT:-8000}` |
| `RATE_LIMIT_PER_MINUTE` | mặc định 10 (không đặt) |
| `DAILY_BUDGET_USD` / `MONTHLY_BUDGET_USD` | mặc định 1.0 / 10.0 (không đặt) |
| `LOG_LEVEL` | mặc định `INFO` |

## Screenshots

- [Deployment dashboard](screenshots/dashboard.png) — chụp trang project trên railway.com (agent + Redis đều Online)
- [Service running](screenshots/running.png) — `GET /ready` trên URL public trả `{"status":"ready","redis":"ok"}`
- [Test results](screenshots/test.png) — 4 lệnh tự kiểm CP6: 200 / 200 / 401 / 200
