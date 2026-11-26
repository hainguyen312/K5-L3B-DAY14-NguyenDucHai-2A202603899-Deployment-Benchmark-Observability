# Day 14 Lab — Mission Answers

> Môi trường chạy: Windows 11 + WSL2 (Ubuntu, Python 3.12 venv) + Docker Desktop 29.3.0.
> Mọi output dưới đây copy từ lệnh đã chạy ngày 2026-11-26.

---

## Part 1: Localhost vs Production

### Exercise 1.1: Anti-patterns trong `01-localhost-vs-production/develop/app.py`

| # | Anti-pattern | Dòng code | Hậu quả |
|---|---|---|---|
| 1 | Hardcode secret | `OPENAI_API_KEY = "sk-hardcoded-fake-key-never-do-this"`, `DATABASE_URL = "postgresql://admin:password123@..."` | Push lên GitHub là lộ key + mật khẩu DB, phải revoke |
| 2 | Log ra secret | `print(f"[DEBUG] Using key: {OPENAI_API_KEY}")` | Key nằm trong log của platform / log aggregator |
| 3 | `print()` thay vì logging có cấu trúc | `print(f"[DEBUG] Got question: ...")` | Không có level, timestamp, không parse/lọc được |
| 4 | Config cứng, không đọc env | `DEBUG = True`, `MAX_TOKENS = 500` | Đổi môi trường phải sửa code, build lại |
| 5 | Không có health check | không có `/health`, `/ready` | Platform không biết agent chết để restart / ngừng route traffic |
| 6 | Bind `localhost` | `host="localhost"` | Trong container, bên ngoài không gọi vào được |
| 7 | Port cố định | `port=8000` | Railway/Render cấp `PORT` qua env → app không nghe đúng cổng |
| 8 | `reload=True` | `uvicorn.run(..., reload=True)` | Chế độ dev: tốn tài nguyên, chạy thêm process watcher trong production |
| 9 | Không xử lý shutdown | không có lifespan / SIGTERM | Deploy mới cắt ngang request đang chạy |

### Exercise 1.2: Chạy bản develop

```text
$ curl -s -X POST "http://localhost:8000/ask?question=Hello"
{"answer":"Tôi là AI agent được deploy lên cloud. Câu hỏi của bạn đã được nhận."}
$ curl -s -o /dev/null -w "%{http_code}\n" http://localhost:8000/health
404
```

Log server (thấy rõ secret bị in ra):

```text
INFO:     Uvicorn running on http://localhost:8000 (Press CTRL+C to quit)
INFO:     Started reloader process [97144] using WatchFiles
[DEBUG] Got question: Hello
[DEBUG] Using key: sk-hardcoded-fake-key-never-do-this
```

Nó chạy, nhưng không production-ready: không có `/health` (404), secret lộ trong log, chỉ nghe trên localhost.

### Exercise 1.3: So sánh develop vs production

Bản production chạy được:

```text
$ curl -s -X POST http://localhost:8000/ask -H 'Content-Type: application/json' -d '{"question": "Hello"}'
{"question":"Hello","answer":"Agent đang hoạt động tốt! (mock response) Hỏi thêm câu hỏi đi nhé.","model":"gpt-4o-mini"}
$ curl -s http://localhost:8000/health
{"status":"ok","uptime_seconds":0.4,"version":"1.0.0","environment":"development","timestamp":"2026-11-26T10:35:29.637883+00:00"}
$ curl -s -i http://localhost:8000/ready | head -1
HTTP/1.1 200 OK
# kill -TERM:
INFO:     Shutting down
INFO:     Waiting for application shutdown.
INFO:     Application shutdown complete.
```

| Feature | Develop | Production | Tại sao quan trọng? |
|---|---|---|---|
| Config | Hardcode trong code (`DEBUG = True`, key) | `config.py` đọc env (`os.getenv`), có `validate()` fail-fast | Cùng 1 image chạy dev/staging/prod; secret không nằm trong git |
| Secrets | `sk-...`, `password123` trong code và in ra log | Đọc từ env, không log secret (chỉ log `question_length`) | Lộ key = mất tiền, phải revoke; log thường được nhiều người đọc |
| Health check | Không có (404) | `/health` (liveness) + `/ready` (readiness) | Platform tự restart khi chết, LB chỉ route vào instance sẵn sàng |
| Logging | `print()` | JSON qua `logging` | Log aggregator (Loki, Datadog) parse/lọc/đếm được |
| Shutdown | Đột ngột | Graceful qua `lifespan` (uvicorn chờ request xong) | Rolling deploy không làm rớt request của user |
| Host/Port | `localhost:8000` cố định | `0.0.0.0` + `PORT` từ env | Chạy được trong container và trên PaaS cấp port động |
| Reload | `reload=True` | Không reload | Reload chỉ dành cho dev |
| CORS | Không cấu hình | `ALLOWED_ORIGINS` từ env | Giới hạn origin gọi API từ trình duyệt |

---

## Part 2: Docker

### Exercise 2.1: Câu hỏi về `02-docker/develop/Dockerfile`

1. **Base image:** `python:3.11` — bản full (Debian + toolchain), rất nặng.
2. **Working directory:** `/app` (`WORKDIR /app`).
3. **Vì sao COPY requirements.txt trước:** Docker cache theo layer. Requirements ít đổi, code đổi liên tục → để `COPY requirements.txt` + `pip install` trước `COPY app.py` thì sửa code chỉ build lại layer cuối, không phải cài lại toàn bộ dependencies.
4. **CMD vs ENTRYPOINT:** `ENTRYPOINT` là chương trình cố định của container; `CMD` là lệnh/tham số mặc định, bị thay thế khi gõ `docker run image <lệnh khác>`. Khi có cả hai, `CMD` thành tham số cho `ENTRYPOINT`. Dạng exec (`["python","app.py"]`) giúp process là PID 1 và nhận được SIGTERM.

### Exercise 2.2: Build và run bản develop

```text
$ docker build -f 02-docker/develop/Dockerfile -t my-agent:develop .
$ docker run -p 8000:8000 my-agent:develop
$ curl -X POST "http://localhost:8000/ask?question=What%20is%20Docker?"
{"answer":"Container là cách đóng gói app để chạy ở mọi nơi. Build once, run anywhere!"}
$ curl http://localhost:8000/health
{"status":"ok","uptime_seconds":3.9,"container":true}
```

### Exercise 2.3: Multi-stage build + so sánh kích thước

- **Stage 1 (builder):** `python:3.11-slim` + `gcc`, `libpq-dev`, `pip install --user -r requirements.txt` vào `/root/.local`. Image này không deploy.
- **Stage 2 (runtime):** `python:3.11-slim` sạch, tạo user `appuser`, chỉ `COPY --from=builder /root/.local`, copy `main.py` + `utils/`, `USER appuser`, có `HEALTHCHECK`, chạy uvicorn 2 workers.
- **Vì sao nhỏ hơn:** base slim thay vì full (~1 GB), compiler/apt cache/pip cache nằm lại ở stage builder, runtime chỉ có site-packages + code.

```text
$ docker images my-agent
IMAGE               ID             DISK USAGE   CONTENT SIZE
my-agent:advanced   1559e5789653        240MB         57.4MB
my-agent:develop    17311c04cd67       1.67GB          426MB

$ curl -X POST http://localhost:8000/ask -H 'Content-Type: application/json' -d '{"question": "What is Docker?"}'   # my-agent:advanced
{"answer":"Container là cách đóng gói app để chạy ở mọi nơi. Build once, run anywhere!"}
$ docker exec p2-adv whoami
appuser
```

- Develop: **1670 MB** (disk usage), production: **240 MB**
- Chênh lệch: (1670 − 240) / 1670 = **85.6 % nhỏ hơn** (content size nén: 426 MB → 57.4 MB, giảm 86.5 %)

### Exercise 2.4: Docker Compose stack

```text
                 :80 / :443
   client ───────▶ nginx (reverse proxy, rate limit 10r/s, security headers)
                     │ proxy_pass http://agent_backend (agent:8000)
                     ▼
                   agent (FastAPI, multi-stage image, healthcheck)
                   │                        │
       redis://redis:6379/0        http://qdrant:6333
                   ▼                        ▼
            redis:7-alpine           qdrant/qdrant:v1.9.0
            (session, rate limit)    (vector DB cho RAG)
   Tất cả nằm trong network bridge "internal"; chỉ nginx publish port ra host.
   agent depends_on redis + qdrant (condition: service_healthy).
```

```text
$ docker compose -p k5-day14-docker ps
SERVICE   IMAGE                   STATUS                    PORTS
agent     k5-day14-docker-agent   Up 15 seconds (healthy)   8000/tcp
nginx     nginx:alpine            Up 15 seconds             0.0.0.0:80->80/tcp, 0.0.0.0:443->443/tcp
qdrant    qdrant/qdrant:v1.9.0    Up 26 seconds (healthy)   6333-6334/tcp
redis     redis:7-alpine          Up 26 seconds (healthy)   6379/tcp

$ curl http://localhost/health
{"status":"ok","uptime_seconds":26.3,"version":"2.0.0","timestamp":"2026-11-26T10:34:44.669241"}
$ curl -i -X POST http://localhost/ask -H 'Content-Type: application/json' -d '{"question": "Explain microservices"}'
HTTP/1.1 200 OK
Server: nginx
X-Frame-Options: DENY
X-Content-Type-Options: nosniff
X-XSS-Protection: 1; mode=block

{"answer":"Tôi là AI agent được deploy lên cloud. Câu hỏi của bạn đã được nhận."}
```

Services start: redis, qdrant (chờ healthy) → agent → nginx. Chúng giao tiếp qua DNS nội bộ của Docker network (`redis`, `qdrant`, `agent` là hostname). Response có header bảo mật do Nginx thêm và `Server: nginx` → request thật sự đi qua proxy.

---

## Part 3: Cloud Deployment

> Lớp K5 deploy chính agent Part 6 (`06-lab-complete/`) — xem [DEPLOYMENT.md](DEPLOYMENT.md).

### Exercise 3.1 / 3.2: Deploy

- Nền tảng chính: Railway (`06-lab-complete/railway.toml`), Redis là service Redis trên Railway, `REDIS_URL` + `AGENT_API_KEY` đặt trong *Variables*.
- URL public: **https://agent-production-39c5d3d8.up.railway.app**
- 4 lệnh tự kiểm CP6: `/health` **200**, `/ready` **200**, `/ask` không key **401**, `/ask` có key **200**; vượt 10 req/phút → **429** (chi tiết trong `DEPLOYMENT.md`)
- Ảnh: `screenshots/dashboard.png`, `screenshots/running.png`, `screenshots/test.png`

### So sánh `railway.toml` với `render.yaml`

| | `railway.toml` | `render.yaml` |
|---|---|---|
| Định dạng | TOML, cấu hình **1 service** (thư mục đang `railway up`) | YAML Blueprint, khai báo **nhiều service** trong 1 file (web + Key Value Redis) |
| Build | `builder = "DOCKERFILE"`, `dockerfilePath` | `runtime: docker`, `rootDir: 06-lab-complete`, `dockerfilePath` |
| Health check | `healthcheckPath = "/health"`, `healthcheckTimeout` | `healthCheckPath: /health` |
| Restart | `restartPolicyType = "ON_FAILURE"`, số lần retry | Render tự quản lý, không cấu hình trong file |
| Biến môi trường | Không có trong file — đặt bằng `railway variables set` / dashboard | Khai báo ngay trong file: giá trị thường (`value`), secret `sync: false` (nhập trên dashboard), `REDIS_URL` lấy bằng `fromService` (connection string của Redis) |
| Redis | Tạo riêng trên dashboard rồi gắn biến | Khai báo luôn service `type: keyvalue` trong Blueprint |
| Region / plan | Chọn trên dashboard | `region: singapore`, `plan: free` trong file |

Vì sao khác: Railway hướng tới "deploy thư mục hiện tại bằng CLI", file chỉ mô tả build/deploy của một service, phần còn lại (biến, plugin Redis) cấu hình qua CLI/dashboard. Render Blueprint là Infrastructure-as-Code: cả hạ tầng (web, Redis, biến, liên kết giữa service) được tạo từ một file trong git, nên phải có cơ chế đánh dấu secret (`sync: false` / `generateValue`) để không ghi giá trị thật vào repo.

### Exercise 3.3: Pipeline CI/CD Cloud Run (`cloudbuild.yaml` + `service.yaml`)

1. **test:** Cloud Build chạy container `python:3.11-slim`, `pip install -r requirements.txt pytest` rồi `pytest tests/` — test fail thì dừng pipeline.
2. **build:** `docker build` image, gắn 2 tag `gcr.io/$PROJECT_ID/ai-agent:$COMMIT_SHA` và `:latest`, dùng `--cache-from :latest` để tận dụng layer cache.
3. **push:** đẩy mọi tag lên Container Registry.
4. **deploy:** `gcloud run deploy ai-agent` với image theo `$COMMIT_SHA` (truy vết/rollback được), region `asia-southeast1`, min 1 / max 10 instance, 512Mi / 1 CPU, timeout 60s, env `ENVIRONMENT=production`, secret `OPENAI_API_KEY` lấy từ Secret Manager.
5. `service.yaml` là khai báo Knative tương ứng: `containerConcurrency: 80`, autoscale theo target 80 request đồng thời, `livenessProbe` gọi `/health`, `startupProbe` gọi `/ready`, `AGENT_API_KEY`/`OPENAI_API_KEY` qua `secretKeyRef`.

---

## Part 4: API Security

### Exercise 4.1: API key (`04-api-gateway/develop`, chạy với `AGENT_API_KEY=secret-key-123`)

- **Check ở đâu:** dependency `verify_api_key()` đọc header `X-API-Key` qua `APIKeyHeader`, gắn vào `/ask` bằng `Depends(verify_api_key)`.
- **Sai key:** thiếu key → 401, sai key → 403 (bản Part 6 của em gộp cả hai thành 401 theo hợp đồng).
- **Rotate key:** key đọc từ env `AGENT_API_KEY` → đổi biến trên platform rồi restart/redeploy. Muốn không downtime thì hỗ trợ 2 key song song (cũ + mới) trong một khoảng thời gian, client chuyển dần sang key mới rồi bỏ key cũ.

```text
$ curl -s -i -X POST http://localhost:8000/ask -H 'Content-Type: application/json' -d '{"question": "Hello"}'
HTTP/1.1 401 Unauthorized
{"detail":"Missing API key. Include header: X-API-Key: <your-key>"}

$ curl -s -i -X POST http://localhost:8000/ask -H 'X-API-Key: wrong-key' -H 'Content-Type: application/json' -d '{"question": "Hello"}'
HTTP/1.1 403 Forbidden
{"detail":"Invalid API key."}

$ curl -s -i -X POST http://localhost:8000/ask -H 'X-API-Key: secret-key-123' -H 'Content-Type: application/json' -d '{"question": "Hello"}'
HTTP/1.1 200 OK
{"question":"Hello","answer":"Đây là câu trả lời từ AI agent (mock). Trong production, đây sẽ là response từ OpenAI/Anthropic."}
```

### Exercise 4.2: JWT (`04-api-gateway/production`, tài khoản `student` / `demo123`)

Flow: `POST /auth/token` kiểm username/password → `create_token()` ký JWT HS256 chứa `sub`, `role`, `iat`, `exp` (60 phút) → client gửi `Authorization: Bearer <token>` → `verify_token()` kiểm chữ ký + hạn, lấy `username`/`role` mà không cần tra DB.

```text
$ curl -i -X POST http://localhost:8000/auth/token -d '{"username":"student","password":"demo123"}'
HTTP/1.1 200 OK
{"access_token":"<TOKEN-REDACTED>","token_type":"bearer","expires_in_minutes":60,"hint":"Include in header: Authorization: Bearer <TOKEN-REDACTED>"}

$ curl -i -X POST http://localhost:8000/ask  (không có token)
HTTP/1.1 401 Unauthorized
www-authenticate: Bearer
{"detail":"Authentication required. Include: Authorization: Bearer <token>"}

$ curl -i -X POST http://localhost:8000/ask -H "Authorization: Bearer $TOKEN" -d '{"question":"Explain JWT"}'
HTTP/1.1 200 OK
{"question":"Explain JWT","answer":"Đây là câu trả lời từ AI agent (mock). ...","usage":{"requests_remaining":9,"budget_remaining_usd":2.1e-05}}
```

### Exercise 4.3: Rate limiting

- **Thuật toán:** sliding window log — mỗi user một `deque` timestamp, bỏ timestamp cũ hơn 60s rồi đếm.
- **Giới hạn:** user 10 req/phút (`rate_limiter_user`), admin 100 req/phút (`rate_limiter_admin`).
- **Bypass cho admin:** không bypass hoàn toàn mà chọn limiter theo `role` từ JWT: `limiter = rate_limiter_admin if role == "admin" else rate_limiter_user` (tài khoản `teacher` là admin).
- Hạn chế: state nằm trong RAM của process → nhiều worker/instance mỗi nơi đếm riêng, restart là mất. Bản Part 6 của em chuyển sang Redis sorted set.

Vòng lặp 20 request với cùng token (request "Explain JWT" ở trên đã dùng 1 lượt nên lượt 10 bị chặn):

```text
1:200 2:200 3:200 4:200 5:200 6:200 7:200 8:200 9:200 10:429 11:429 12:429 13:429 14:429 15:429 16:429 17:429 18:429 19:429 20:429

$ curl -i (request thứ 21)
HTTP/1.1 429 Too Many Requests
x-ratelimit-limit: 10
x-ratelimit-remaining: 0
retry-after: 59
{"detail":{"error":"Rate limit exceeded","limit":10,"window_seconds":60,"retry_after_seconds":59}}

$ curl /me/usage
{"user_id":"student","date":"2026-11-26","requests":10,"input_tokens":40,"output_tokens":312,"cost_usd":0.000193,"budget_usd":1.0,"budget_remaining_usd":0.999807,"budget_used_pct":0.0}
```

### Exercise 4.4: Cost guard

Bản mẫu (`04-api-gateway/production/cost_guard.py`) lưu usage trong RAM theo user/ngày, chặn 402 khi user vượt $1/ngày và 503 khi tổng vượt $10/ngày.

Cách em làm trong Part 6 (`06-lab-complete/app/cost_guard.py`):

```python
def check_budget() -> None:          # gọi TRƯỚC khi gọi LLM
    daily, monthly = r.mget(f"cost:daily:{YYYY-MM-DD}", f"cost:monthly:{YYYY-MM}")
    if float(daily or 0) >= DAILY_BUDGET_USD:     raise HTTPException(402, "Daily budget exceeded")
    if float(monthly or 0) >= MONTHLY_BUDGET_USD: raise HTTPException(402, "Monthly budget exceeded")

def record_cost(input_tokens, output_tokens) -> float:   # gọi SAU khi gọi LLM
    cost = input_tokens/1000*0.00015 + output_tokens/1000*0.0006
    pipeline: INCRBYFLOAT daily_key cost; EXPIRE 2 ngày; INCRBYFLOAT monthly_key cost; EXPIRE 32 ngày
```

- State nằm trong **Redis** → mọi worker/instance dùng chung tổng chi phí, restart không mất.
- Key theo ngày/tháng UTC + TTL → **tự reset** đầu ngày/đầu tháng, không cần cron.
- `INCRBYFLOAT` là atomic nên nhiều request song song không ghi đè lẫn nhau.
- Kiểm tra trước, cộng sau: request cuối cùng có thể vượt budget một chút (bằng chi phí 1 request), đổi lại không phải đoán trước số token output.
- Ngưỡng đọc từ env `DAILY_BUDGET_USD`, `MONTHLY_BUDGET_USD` (mặc định $1/ngày, $10/tháng).

Rate limit bảo vệ **tốc độ** (một client spam nhiều request/phút), cost guard bảo vệ **tiền** (tổng chi phí kể cả khi mỗi client đều gọi trong giới hạn, hoặc prompt rất dài). Cần cả hai.

---

## Part 5: Scaling & Reliability

### Exercise 5.1: Health checks (`05-scaling-reliability/develop`)

```text
$ curl -s http://localhost:8000/health
{"status":"ok","uptime_seconds":0.3,"version":"1.0.0","environment":"development","timestamp":"2026-11-26T10:35:37.592423+00:00","checks":{"memory":{"status":"ok","used_percent":33.0}}}
$ curl -s http://localhost:8000/ready
{"ready":true,"in_flight_requests":1}
```

- **Liveness** `/health`**:** process còn sống không. Fail → platform **restart** container. Không được phụ thuộc Redis/DB, nếu không Redis chết một chút là cả cụm bị restart liên hoàn.
- **Readiness** `/ready`**:** instance có sẵn sàng nhận traffic không (đã load xong, Redis kết nối được, chưa bắt đầu tắt). Fail → LB **ngừng route** tới instance đó nhưng không restart.

### Exercise 5.2: Graceful shutdown

```text
$ curl -X POST "http://localhost:8000/ask?question=Long%20task" &  ; kill -TERM $PID
{"answer":"Đây là câu trả lời từ AI agent (mock). ..."}  -> HTTP 200
process còn sống? no
--- server log ---
INFO:     Shutting down
INFO:     127.0.0.1:47910 - "POST /ask?question=Long%20task HTTP/1.1" 200 OK
INFO:     Waiting for application shutdown.
2026-11-26 17:35:40,732 INFO 🔄 Graceful shutdown initiated...
2026-11-26 17:35:40,733 INFO ✅ Shutdown complete
INFO:     Application shutdown complete.
INFO:     Finished server process [97306]
```

Request gửi ngay trước SIGTERM vẫn trả 200, rồi process tự thoát. Thứ tự: uvicorn nhận SIGTERM → ngừng nhận kết nối mới ("Shutting down") → chờ request đang chạy xong → chạy phần sau `yield` của lifespan → thoát. Lưu ý: nếu tự `signal.signal(SIGTERM, ...)` mà không gọi lại handler của uvicorn thì process không bao giờ tắt; trong bài này uvicorn đăng ký handler của nó lúc khởi động server nên vẫn tắt được.

### Exercise 5.3: Stateless design

`05-scaling-reliability/production/app.py` lưu session/history trong Redis (`session:{id}` với TTL), không dùng dict trong RAM. Lý do: mỗi instance có memory riêng; nếu history nằm trong RAM thì request sau rơi vào instance khác sẽ không thấy history, và instance restart/scale-down là mất dữ liệu.

### Exercise 5.4: Load balancing (`docker compose -p k5-day14-scaling up -d --build --scale agent=3`)

```text
NAME                       STATUS                    PORTS
k5-day14-scaling-agent-1   Up 20 seconds (healthy)   8000/tcp
k5-day14-scaling-agent-2   Up 21 seconds (healthy)   8000/tcp
k5-day14-scaling-agent-3   Up 20 seconds (healthy)   8000/tcp
k5-day14-scaling-nginx-1   Up 20 seconds             0.0.0.0:8080->80/tcp
k5-day14-scaling-redis-1   Up 31 seconds (healthy)   6379/tcp

--- 10 requests POST /chat qua Nginx :8080 ---
req 1 served_by instance-faae7f storage redis
req 2 served_by instance-0b91a3 storage redis
req 3 served_by instance-b027f1 storage redis
req 4 served_by instance-faae7f storage redis
...
req 10 served_by instance-faae7f storage redis
# docker compose logs agent | grep "POST /chat" (cả test_stateless + 10 request):
      4 agent-1
      5 agent-2
      6 agent-3
```

Nginx chia round-robin đều cho 3 instance.

### Exercise 5.5: Test stateless (`python test_stateless.py`)

```text
Session ID: 21c1b15c-89b5-4942-aa03-10fa72b1e5c3
Request 1: [instance-faae7f]   Q: What is Docker?
Request 2: [instance-0b91a3]   Q: Why do we need containers?
Request 3: [instance-b027f1]   Q: What is Kubernetes?
Request 4: [instance-faae7f]   Q: How does load balancing work?
Request 5: [instance-0b91a3]   Q: What is Redis used for?
Total requests: 5
Instances used: {'instance-0b91a3', 'instance-b027f1', 'instance-faae7f'}
✅ All requests served despite different instances!
--- Conversation History ---
Total messages: 10
✅ Session history preserved across all instances via Redis!
```

Giải thích: 5 câu trong cùng session được 3 instance khác nhau phục vụ, nhưng history vẫn đủ 10 message (5 user + 5 assistant) vì mọi instance đọc/ghi cùng key `session:<id>` trong Redis.

Thử thêm (script không tự tắt instance): `docker stop k5-day14-scaling-agent-1` giữa chừng một session:

```text
turn 2 -> HTTP 200
turn 3 -> HTTP 200
turn 4 -> HTTP 200
turn 5 -> HTTP 200
history messages: 10  (5 câu hỏi + 5 câu trả lời, không mất turn nào)
```

---

## Part 6: Final Project — output `check_production_ready.py`

Chạy trong WSL2 (`os.name == posix`), Docker Desktop đang chạy, chế độ đầy đủ:

```text
================================================================
  📋 Checklist Deliverable
     ✅ Dockerfile (multi-stage, < 500 MB)
     ✅ docker-compose.yml (agent + redis)
     ✅ .dockerignore
     ✅ Health check endpoint (GET /health)
     ✅ Readiness endpoint (GET /ready)
     ✅ API Key authentication
     ✅ Rate limiting
     ✅ Cost guard
     ✅ Config từ environment variables
     ✅ Structured logging
     ✅ Graceful shutdown
     ✅ Public URL ready (Railway / Render config)
----------------------------------------------------------------
  Result: 12/12 tiêu chí đạt · 43/43 checks passed
  🎉 PASS 12/12 — PRODUCTION READY! Deploy nào!
================================================================
```

Chi tiết đáng chú ý trong output: image **63 MB**, `docker stop` thoát **exit code 0 sau 0.8s**, 429 sau đúng 5 request (`RATE_LIMIT_PER_MINUTE=5`), restart agent vẫn 429 (state trong Redis), Redis mất → `/ready` 503 còn `/health` 200, budget 0.000001 USD → 402.

Tóm tắt thiết kế `06-lab-complete/app/`:

| File | Nội dung |
|---|---|
| `config.py` | Dataclass đọc mọi biến từ env (`PORT`, `ENVIRONMENT`, `AGENT_API_KEY`, `REDIS_URL`, `RATE_LIMIT_PER_MINUTE`, `DAILY_BUDGET_USD`, `MONTHLY_BUDGET_USD`, `LOG_LEVEL`); key mặc định rỗng → từ chối mọi request |
| `auth.py` | `APIKeyHeader("X-API-Key")`, so sánh bằng `hmac.compare_digest`, thiếu/sai → 401 |
| `redis_client.py` | Client tạo lười (không ping lúc import), `socket_connect_timeout=1` để `/ready` trả 503 nhanh |
| `rate_limiter.py` | Sliding window bằng Redis sorted set, chạy nguyên tử bằng Lua (ZREMRANGEBYSCORE → ZCARD → ZADD → EXPIRE), key = sha256(API key), 429 + `Retry-After` |
| `cost_guard.py` | Tổng chi phí ngày/tháng trong Redis (`INCRBYFLOAT` + TTL), vượt → 402 |
| `main.py` | `JsonFormatter` (mỗi dòng log 1 JSON), middleware log request, `/health`, `/ready`, `/ask` (auth → rate limit → budget → LLM → ghi cost), handler lỗi không lộ stack trace (422 / 503 khi Redis lỗi / 500), `lifespan` để dọn dẹp khi SIGTERM |
| `Dockerfile` | 2 stage `python:3.11-slim`, venv `/opt/venv`, user `app`, `HEALTHCHECK`, `CMD sh -c "exec uvicorn ... --port ${PORT:-8000} --workers 2"` |

---

## AI log

Toàn bộ bài lab này được làm cùng **Claude Code (Claude Opus 5.5)** chạy trong terminal của repo:

| Hỏi / yêu cầu                                   | AI làm gì                                                                                                                                                                                                                | Em tự kiểm tra thế nào                                                                                                  |
| ----------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ | ----------------------------------------------------------------------------------------------------------------------- |
| "Đọc các file md và hoàn thành yêu cầu bài Lab" | Đọc README, RULES, CHECKPOINTS, RUBRIC, `check_production_ready.py`; viết toàn bộ TODO của `06-lab-complete/`                                                                                                            | Chạy `check_production_ready.py` bản đầy đủ trong WSL2 → `PASS 12/12` (output ở trên)                                   |
| Chạy Part 1, 2, 4, 5                            | Chạy app mẫu, curl, build image, compose; ghi lại output thật                                                                                                                                                            | Output trong file này copy từ terminal; số MB lấy từ `docker images`                                                    |

