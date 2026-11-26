# Benchmark & Observability Report — Day 14

> Mọi con số lấy từ `reports/*.json`, `benchmark-results/*.csv`, `reports/chaos_experiments.log` và screenshot trong `screenshots/`.

**Họ tên:** Nguyen Duc Hai — 2A202603899
**Ngày chạy:** 2026-11-26
**Môi trường:** Windows 11 Pro + WSL2 Ubuntu (Python 3.12 venv cho Bước 1), Docker Desktop 29.3.0 (12 CPU / 23.5 GB RAM cấp cho Docker). Load generator và agent chạy cùng một máy.

> Ghi chú: cổng 8001 trên máy đã bị một ứng dụng khác chiếm nên agent v1 chạy ở cổng **8011** (v2 vẫn ở 8002). Kết quả không bị ảnh hưởng.

---

## 1. SLO của agent

| SLI | SLO | Lý do chọn ngưỡng này |
|---|---|---|
| p95 latency `/ask` | < 500 ms | LLM mock mất ~150–220 ms/call; 500 ms chừa chỗ cho retrieval + mạng mà người dùng vẫn thấy "tức thì". Đặt theo p95 để bắt tail latency mà trung bình che mất. Alert đặt lỏng hơn (p95 > 1 s trong 2 phút) để tránh báo động vì spike ngắn |
| Error rate `/ask` | < 2 % | Upstream LLM tự lỗi ~1 % (`MOCK_ERROR_RATE=0.01`), nên 2 % là error budget gấp đôi mức nền; alert ở 5 % trong 1 phút |
| Accuracy trên golden dataset | ≥ 85 % (gate CI), mục tiêu 100 % | v1 chỉ đạt 4.3 %, v2 sau khi sửa KB đạt 100 %; gate 85 % chặn được mọi bản tệ đi rõ rệt, cộng thêm điều kiện "không regression" so với baseline |

---

## 2. Benchmark hiệu năng (develop, `load_test.py`)

### 2.1 Concurrency vs latency (agent v2, 300 request mỗi mức)

| Concurrency | RPS | p50 (ms) | p95 (ms) | p99 (ms) | Error rate | SLO |
|---|---|---|---|---|---|---|
| 1 | 3.72 | 189.5 | 1660.9 | 1696.1 | 1.00 % | ❌ (p95) |
| 10 | 36.38 | 188.1 | 219.9 | 1697.2 | 0.33 % | ✅ |
| 50 | 108.78 | 192.0 | 232.6 | 1673.9 | 0.67 % | ✅ |
| 100 | 93.35 | 271.1 | 1971.7 | 2194.6 | 0.33 % | ❌ (p95) |

(File: `reports/load_v2_c1.json`, `load_v2_c10.json`, `load_v2_c50.json`, `load_v2_c100.json`.)

**Nhận xét:** RPS tăng gần tuyến tính từ 1 → 10 (×9.8) vì mỗi request chủ yếu là *chờ* LLM (`asyncio.sleep`), agent async xử lý song song được, p50 giữ nguyên ~190 ms. Từ 10 → 50 chỉ tăng ×3 và từ 50 → 100 RPS **giảm** (108.8 → 93.4) trong khi p50 tăng 192 → 271 ms và p95 vọt lên ~2 s: một process uvicorn (1 event loop, 1 core) bắt đầu bão hoà CPU ở phần không phải chờ (parse JSON, middleware, metrics, retrieval), request phải xếp hàng → latency tăng, throughput không tăng nữa. Đó là điểm bão hoà (theo Little's law: concurrency = RPS × latency; khi latency tăng theo concurrency thì RPS đứng yên). Mức c=1 fail SLO p95 chỉ do may rủi mẫu: với 300 request và `MOCK_SLOW_RATE=0.03`, lần chạy này có > 5 % request rơi vào nhánh chậm (~1.7 s) nên p95 rơi đúng vào nhóm chậm — p95 rất nhạy khi tỉ lệ chậm sát 5 %.

### 2.2 Tail latency (v2, `--requests 300 --concurrency 20`)

| `MOCK_SLOW_RATE` | avg (ms) | p95 (ms) | p99 (ms) |
|---|---|---|---|
| 0 | 187.8 | 216.9 | 226.4 |
| 0.03 (mặc định) | 276.6 | 1668.5 | 1711.8 |
| 0.1 | 369.1 | 1689.8 | 1712.5 |

(File: `reports/load_v2_slow_0.json`, `load_v2_slow_0.03.json`, `load_v2_slow_0.1.json`.)

**Nhận xét:** p99 nhạy nhất: chỉ 3 % request chậm đã đẩy p99 từ 226 → 1712 ms (×7.6), trong khi avg chỉ tăng 188 → 277 ms (+47 %). Ở 3 % lẽ ra p95 vẫn nhanh, nhưng mẫu 300 request có dao động nên p95 cũng rơi vào nhóm chậm; ở 10 % thì cả p90 (1669 ms) cũng chậm. Average trộn 97 request nhanh với 3 request rất chậm thành một con số "trông ổn" (277 ms) mà không người dùng nào thực sự trải nghiệm — nó che đúng phần người dùng thấy khó chịu nhất. Vì vậy SLO đặt theo p95/p99: nói thẳng "95 %/99 % người dùng chờ dưới X ms".

---

## 3. Benchmark chất lượng (develop, `eval/run_eval.py`)

| Chỉ số | Agent v1 | Agent v2 | Agent v2 (sau khi sửa KB) |
|---|---|---|---|
| Accuracy | 4.3 % (1/23) | 91.3 % (21/23) | 100 % (23/23) |
| Avg tokens / câu | 56.7 | 109.0 | 117.2 |
| Tổng cost (USD) | 0.000398 | 0.000760 | 0.000822 |
| Cost / câu đúng (USD) | 0.00039795 | 0.00003619 | 0.00003572 |
| Quality gate | FAIL (accuracy < 80 %) | PASS (≥ 80 %, 0 regression so với v1) | PASS (`--min-accuracy 1.0`, 0 regression so với v2) |

(File: `reports/eval_v1.json`, `eval_v2.json`, `eval_v2_fixed.json`.)

**Những câu v2 trả lời sai ban đầu và cách sửa:**

| ID | Keyword bị thiếu | Bạn đã sửa gì |
|---|---|---|
| `security-02` ("JWT khác gì API key?") | `token`, `hết hạn`, `chữ ký` | Retrieval không có tài liệu nào về JWT nên agent trả câu generic. Thêm entry `(["jwt", "api key"], "API key là chuỗi bí mật cố định ... JWT là token ... chữ ký số ... thời gian hết hạn (exp) ...")` vào `KNOWLEDGE_BASE` |
| `scaling-03` ("Kubernetes HPA scale dựa trên chỉ số nào?") | `cpu`, `memory`, `custom metrics` | Thêm entry `(["hpa", "kubernetes", "autoscal"], "Kubernetes HPA ... dựa trên mức dùng CPU, memory hoặc custom metrics ...")` |

Từ khoá kích hoạt chọn hẹp (`jwt`, `hpa`, `kubernetes`) để không "cướp" câu hỏi khác → eval lại với `--baseline reports/eval_v2.json`: 2 câu cải thiện, **0 regression**, `Quality gate (accuracy ≥ 100%, không regression): ✅ PASS`. Bản sửa cũng được chép sang `production/utils/mock_llm.py`.

**Quality gate trong CI:** `run_eval.py` trả exit code 1 khi accuracy < `--min-accuracy` hoặc có regression. Thử chạy v1 với `--baseline reports/eval_v2.json`: 20 câu regression, exit code **1**. Bước GitHub Actions:

```yaml
# .github/workflows/eval.yml
name: quality-gate
on: [pull_request]
jobs:
  eval:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-python@v5
        with: { python-version: "3.11" }
      - name: Run agent + eval
        working-directory: 06-lab-complete/benchmark-observability/develop
        run: |
          pip install -r requirements.txt
          AGENT_VERSION=v2 MOCK_ERROR_RATE=0 python app.py &
          sleep 3
          python eval/run_eval.py --url http://localhost:8000 --min-accuracy 0.85 \
                 --baseline reports/eval_v2_fixed.json
```

Exit code 1 → job đỏ → branch protection (required status check) chặn merge.

**Trade-off v1 vs v2:** v2 tốn gần gấp đôi token/câu (56.7 → 109, vì prompt kèm context) và tổng cost gấp ~1.9 lần, latency eval p50 cao hơn một chút (thêm bước retrieval ~20 ms). Nhưng accuracy tăng 4.3 % → 91.3 % (→ 100 % sau sửa KB), nên **cost cho mỗi câu đúng rẻ hơn ~11 lần** (0.000398 → 0.0000357 USD). So bằng "cost / câu" thì v1 rẻ hơn, nhưng một câu trả lời sai là vô giá trị — "cost / câu đúng" mới phản ánh đúng giá của giá trị tạo ra.

---

## 4. Observability stack (production)

### 4.1 Screenshot

- [x] Dashboard Grafana khi đang có tải — [`screenshots/grafana-dashboard.png`](screenshots/grafana-dashboard.png)
- [x] Một trace chậm trong Jaeger — [`screenshots/jaeger-slow-trace.png`](screenshots/jaeger-slow-trace.png)
- [x] Một trace lỗi trong Jaeger (có event `exception`) — [`screenshots/jaeger-error-trace.png`](screenshots/jaeger-error-trace.png)
- [x] Trang Alerts của Prometheus với 2 alert đang **firing** (`AgentHighErrorRate`, `AgentHighLatencyP95`) — [`screenshots/prometheus-alert-firing.png`](screenshots/prometheus-alert-firing.png)

Stack bật bằng `docker compose -p k5-day14-observability up -d --build`. Unit test alert rules: `promtool test rules` → `SUCCESS` (`reports/promtool_test.log`).

> Sửa lỗi của đề: image agent trong `production/Dockerfile` crash `No module named 'uvicorn'` vì user `agent` có HOME `/app` nên Python tìm user-site ở `/app/.local`, trong khi packages được copy vào `/home/agent/.local`. Thêm `ENV PYTHONUSERBASE=/home/agent/.local` là chạy.

**Exercise 7.4 — đọc dashboard (30 user Locust, 2 instance, lúc 17:46):**

1. p95 = **293 ms**, avg = **234 ms** (PromQL trên `http_request_duration_seconds`). Khoảng cách nhỏ ở cửa sổ 1 phút này; nhưng panel p99 nằm ở ~1.7 s suốt thời gian chạy → tail latency do ~3 % request LLM chậm, avg/p95 không thấy.
2. Requests/s theo instance: **9.43** vs **9.58 req/s** → Nginx chia gần như đều (round-robin).
3. Input tokens/s (**1508**) > output tokens/s (**806**) vì input = system prompt + context retrieval + câu hỏi, còn output chỉ là câu trả lời ngắn (đó cũng là lý do RAG làm tăng cost).
4. `curl http://localhost:8080/metrics` → **404**: Nginx chặn `/metrics` từ bên ngoài; chỉ Prometheus trong network nội bộ scrape trực tiếp từng agent (tránh lộ thông tin nội bộ và tránh ai đó spam endpoint metrics).

### 4.2 Thí nghiệm "phá hệ thống" (Locust headless 30 user chạy suốt, 2 instance)

Thời gian đo bằng script poll `GET /api/v1/alerts` mỗi 5 s kể từ lúc chạy lệnh thay đổi (đã gồm ~25 s recreate container). Log đầy đủ: `reports/chaos_experiments.log`.

| # | Thay đổi | Alert nào firing | Thời gian từ lúc đổi → firing | Panel nào phản ánh rõ nhất |
|---|---|---|---|---|
| A | `MOCK_ERROR_RATE=0.2` | `AgentHighErrorRate` (giá trị 20.0 %) | pending +28 s → **firing +90 s** | Error rate (stat đỏ), Requests/s theo status (503 tăng), LLM calls error |
| B | `MOCK_SLOW_RATE=0.3` (giữ A) | `AgentHighLatencyP95` (p95 = 1.89 s) | pending +28 s → **firing +153 s** | Latency p50/p95/p99 — p95 & p99 vọt lên, p50 gần như không đổi |
| C | `LLM_MODEL=mock-llm-large` (trả A, B về mặc định) | `LLMCostBurnRateHigh` (cost 1 phút ≈ **$36/giờ**) | pending +28 s → **firing +147 s** | Cost burn rate (USD/giờ), LLM latency p95 theo model |
| D | `docker pause k5-day14-observability-agent-1` | `AgentInstanceDown` | pending +16 s → **firing +47 s** | Instances up 2 → 1; Requests/s theo instance mất 1 đường. Nginx log 27 lỗi **504** nhưng error rate của agent chỉ 0.28 % (xanh) |
| E | `AGENT_VERSION=v1` | **Không có** alert mới (quan sát 185 s) | — | Bảng "Phiên bản đang chạy" → v1; tokens/s input 1508 → 690; Retrieval hit ratio mất; error rate 0.6 %, p95 199 ms vẫn xanh |

Ghi chú trung thực: `LLMCostBurnRateHigh` (ngưỡng $2/giờ) đã **firing ngay ở baseline** — 30 user × model small ≈ $5.4/giờ (đo lúc 17:46) đã vượt $2, cộng với dư âm của lần chạy Locust 100 user trước đó. Trong B nó tự hết vì lỗi + chậm làm throughput giảm; trong C nó pending lại sau 28 s và firing sau 147 s (= `for: 2m` + thời gian recreate). Với tải này ngưỡng $2/giờ quá thấp → alert fatigue, nên đặt theo budget thật (vd budget ngày / 24 × hệ số burn-rate).

**Thí nghiệm E không làm alert nào firing. Bạn sẽ phát hiện loại sự cố này trong production bằng cách nào?**

Hạ tầng vẫn khoẻ (latency, error rate đều xanh) — chỉ có *chất lượng* câu trả lời giảm. Cách bắt:
1. **Eval trong CI/CD** (quality gate ở mục 3) chặn trước khi deploy: v1 so với baseline v2 có 20 regression → exit code 1.
2. **Online eval / canary:** chạy golden dataset định kỳ (synthetic probe) vào production và export `eval_accuracy` thành metric + alert khi giảm; deploy canary và so accuracy giữa 2 version trước khi tăng traffic.
3. **Metric proxy cho chất lượng:** `retrieval hit ratio` (rớt từ 100 % về 0 khi chuyển v1) → alert khi < ngưỡng; tỉ lệ câu trả lời "generic"/fallback; tokens/request thay đổi đột ngột.
4. **Tín hiệu từ người dùng:** thumbs up/down, tỉ lệ hỏi lại, LLM-as-judge chấm mẫu ngẫu nhiên log production.
5. Alert khi `agent_info{version}` thay đổi ngoài lịch deploy.

### 4.3 Debug bằng trace

Trace chậm nhất trong cửa sổ log 4 phút gần nhất (lấy bằng cách lọc log JSON `http_request` có `ms` lớn nhất, rồi mở trace trong Jaeger):

- `trace_id`: `0039499ddeb82f57af5214008d83adbc`
- Tổng thời gian: **1722 ms** (span `POST /ask`)
- Span chiếm nhiều thời gian nhất: `chat mock-llm-small` (**1693.8 ms, 98.4 %**); `agent.retrieve_context` chỉ 26.4 ms → chậm do LLM upstream (nhánh "slow" của mock), không phải code của agent
- Dòng log tương ứng (grep theo `trace_id`):

```json
{"ts": "2026-11-26T10:44:34.436979+00:00", "level": "INFO", "service": "observable-agent", "instance": "5a3ca2462e61", "event": "llm_call", "trace_id": "0039499ddeb82f57af5214008d83adbc", "span_id": "03678a9c2affa720", "request_id": "2824383412c0", "model": "mock-llm-small", "agent_version": "v2", "input_tokens": 84, "output_tokens": 47, "cost_usd": 4.1e-05, "llm_ms": 1693.2}
{"ts": "2026-11-26T10:44:34.437340+00:00", "level": "INFO", "service": "observable-agent", "instance": "5a3ca2462e61", "event": "http_request", "trace_id": "0039499ddeb82f57af5214008d83adbc", "span_id": "03678a9c2affa720", "request_id": "2824383412c0", "method": "POST", "route": "/ask", "status": 200, "ms": 1721.5}
```

Trace lỗi (`screenshots/jaeger-error-trace.png`): `trace_id` `a675559a9f109017b54ae684b6281725`, `POST /ask` 503 trong 115 ms; span `chat mock-llm-small` (86.5 ms) và `agent.run` có status error + event `exception`: `LLMError: Upstream LLM error: 503 Service Unavailable (mock)`, attribute `error.type = upstream_unavailable`. Log tương ứng:

```json
{"ts": "2026-11-26T10:47:05.544134+00:00", "level": "INFO", "service": "observable-agent", "instance": "bdbcb1e770c2", "event": "llm_error", "trace_id": "a675559a9f109017b54ae684b6281725", "span_id": "97084966b2c9b713", "request_id": "e09b2f8ec2f4", "error": "Upstream LLM error: 503 Service Unavailable (mock)"}
```

---

## 5. Benchmark scaling (production, Locust headless, 100 users, ramp 10/s, 2 phút)

Số liệu dòng `Aggregated` trong `benchmark-results/scale_1_stats.csv` và `scale_3_stats.csv`:

| Số instance | RPS | p50 (ms) | p95 (ms) | p99 (ms) | Failures |
|---|---|---|---|---|---|
| 1 | 66.44 | 190 | 220 | 1700 | 70 / 7894 (0.89 %) |
| 3 | 66.50 | 190 | 220 | 1700 | 64 / 7883 (0.81 %) |

**Giải thích kết quả:** Scale 1 → 3 instance **không** cải thiện gì: RPS, p50, p95, p99 gần như trùng nhau. Lý do:
1. **Tải bị giới hạn ở phía client, không phải server.** 100 user, mỗi user nghỉ 0.5–2 s (trung bình 1.25 s) + ~0.2 s chờ response → trần ≈ 100 / 1.45 ≈ 69 req/s. Đo được 66.5 req/s, tức là hệ thống đã phục vụ hết lượng tải sinh ra; 1 instance chưa hề bão hoà (p50 vẫn 190 ms như khi không tải).
2. **Nút thắt của latency là LLM upstream**, không phải CPU của agent: trace cho thấy span `chat mock-llm-*` chiếm ~98 % thời gian; panel LLM latency p95 ~198 ms đứng yên. Thêm instance không làm LLM trả lời nhanh hơn, và p99 = 1700 ms vẫn do ~3 % request chậm của upstream.
3. Failures ~0.85 % ở cả hai = lỗi 503 ngẫu nhiên của mock LLM (`MOCK_ERROR_RATE=0.01`), không liên quan số instance.

Scale ngang chỉ có ích khi instance bão hoà (CPU, event loop, connection) — như ở load test develop c=100 (1 process, RPS giảm, p95 ~2 s). Muốn thấy hiệu ứng scale phải tăng tải tới mức đó (nhiều user hơn hoặc `wait_time` ngắn hơn); còn muốn giảm p95/p99 thì phải xử lý phía LLM: timeout + retry/hedging, cache, model nhanh hơn, streaming.

---

## 6. Kết luận

- 3 điều học được về benchmark & observability:
  1. **Average nói dối, percentile thì không:** 3 % request chậm làm p99 tăng ×7.6 nhưng avg chỉ +47 %. SLO và alert phải theo p95/p99, và phải đo bằng load test đủ mẫu (eval 23 câu không đủ để kết luận latency).
  2. **Hạ tầng xanh ≠ sản phẩm đúng:** đổi sang v1 hay pause một instance (504 ở Nginx) đều không làm metric của agent đỏ. Cần eval/quality gate, synthetic check và giám sát ở tầng load balancer, vì metric chỉ phản ánh những gì *chính service đó* nhìn thấy.
  3. **Metrics → traces → logs nối với nhau bằng `trace_id`:** dashboard báo p95 tăng, Jaeger chỉ ra span LLM chiếm 98 %, log JSON cùng `trace_id` cho model/token/cost của đúng request đó — debug trong vài phút thay vì đoán.
- Nếu đưa agent này lên production thật, bạn sẽ thêm metric / alert nào nữa?
  - Metric chất lượng: `eval_accuracy` từ online eval định kỳ, `agent_retrieval_total{result}` + alert hit ratio < 80 %, tỉ lệ fallback/generic answer, feedback người dùng.
  - Alert **burn-rate SLO đa cửa sổ** (1 h + 6 h) thay cho ngưỡng tức thời, để vừa nhanh vừa ít báo động giả.
  - Giám sát tầng Nginx/LB (`nginx_upstream` 5xx/504, latency từ phía client) + synthetic probe từ bên ngoài — để bắt trường hợp như thí nghiệm D.
  - Cost alert theo budget thật (ngày/tháng) và cost theo `model`/`version`, không phải ngưỡng $2/giờ cố định.
  - Saturation: CPU/memory container, event-loop lag, độ dài hàng đợi, Redis latency/kết nối; alert khi `/ready` của instance fail kéo dài.
  - Upstream LLM: rate 429/503 theo provider, timeout, token/request p95.
