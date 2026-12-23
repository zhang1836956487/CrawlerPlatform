# CrawlerPlatform

[![CI](https://github.com/zhang1836956487/CrawlerPlatform/actions/workflows/ci.yml/badge.svg)](https://github.com/zhang1836956487/CrawlerPlatform/actions/workflows/ci.yml)
![Python 3.12](https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white)
![Scrapy-Redis](https://img.shields.io/badge/Scrapy--Redis-Distributed-60A839)
![FastAPI](https://img.shields.io/badge/FastAPI-Control%20Plane-009688?logo=fastapi&logoColor=white)
![PostgreSQL 16](https://img.shields.io/badge/PostgreSQL-16-4169E1?logo=postgresql&logoColor=white)
![Docker Compose](https://img.shields.io/badge/Docker-Compose-2496ED?logo=docker&logoColor=white)
![License: MIT-NC](https://img.shields.io/badge/License-MIT--NC%20(Non--Commercial)-orange)

**English** | [简体中文](./README.zh-CN.md)

<details>
<summary><strong>中文核心亮点速览（30 秒速读 / 点击展开）</strong></summary>

- **双源合规分布式采集**：基于 `Scrapy-Redis` 同时承载 REST JSON API（WooCommerce）与 HTML/XPath（Squarespace）双范式，`ROBOTSTXT_OBEY = True` 礼貌抓取，多 Worker 共享 Redis 队列与指纹去重。
- **生产级容错机制**：自定义下载中间件实现 `429/5xx` 指数退避 + **Redis ZSet 延迟重试队列** + **死信队列（DLQ）API 一键重放** + **Redis TTL 节点心跳监控**。
- **PostgreSQL 三层数据建模**：`raw_snapshots`（SHA-256 哈希去重防膨胀）→ `watch_listings`（Pydantic v2 契约校验 + 联合唯一索引幂等 Upsert + 品牌/Ref./年份归一化）→ `listing_events`（新上架/降价/涨价/售罄变更雷达，线上已实测捕获单表直降 `$10,000` 调价事件）。
- **2C2G 极限调优实测**：Docker 多阶段构建 + 5 容器硬性内存限额，在 2 vCPU / 2 GiB 云主机上**常驻仅 ~360–400 MB** 长期稳定运行；完整接入 `structlog`、Prometheus `/metrics` 与 GitHub Actions CI（`ruff` + `mypy` + `pytest` 契约测试）。
- 完整中文说明请查看：[README.zh-CN.md](./README.zh-CN.md)

</details>

A production-grade, distributed luxury watch data ingestion and price-monitoring platform built with **Scrapy-Redis**, **Redis**, **PostgreSQL**, **FastAPI**, and **Docker Compose**.

> **Background & Evolution**: Architecturally refactored from earlier single-machine watch collection scripts (`watch_scraper`, 2025) into a containerized, observable, multi-source distributed data engineering pipeline with strict data contracts, entity normalization, and price/availability change detection.

---

## Key Engineering Highlights

- **Dual Ingestion Paradigms (100% `robots.txt` Compliant)**:
  - **REST JSON API (`nashville_watch`)**: Consumes WooCommerce Store API pagination with `X-WP-TotalPages` and structured pricing/stock fields.
  - **HTML / XPath (`wind_vintage`)**: Parses Squarespace listing cards and detail pages for pricing, dealer item codes, and gallery URLs.
  - Strictly enforces `ROBOTSTXT_OBEY = True`, `AutoThrottle`, low per-domain concurrency, and polite delays. Stores image URLs only (no bulk image downloads) and zero PII.
- **Distributed Scheduling & Fault Tolerance**:
  - Shared **Scrapy-Redis** request queues and fingerprint deduplication (`RFPDupeFilter`) across horizontally scalable workers.
  - Custom `DelayedRetryAndDLQMiddleware`: routes HTTP `429/5xx` and transient network failures into a Redis **ZSet** with exponential backoff (`30s → 120s → 600s`), promoting exhausted requests to a **Dead Letter Queue (`cp:dlq`)** with one-click replay via API.
  - Live worker heartbeats (`TTL=35s`) and `crawl_runs` telemetry.
- **3-Layer PostgreSQL Data Model (SQLAlchemy 2.0 + Alembic)**:
  1. `raw_snapshots`: Append-only raw payload audit log written only when SHA-256 `payload_hash` changes.
  2. `watch_listings`: Normalized current catalog (`brand`, bilingual `brand_zh`, `series`, `reference_no`, `case_size_mm`, `production_year`, `condition`, `has_box_papers`, `price_amount`, `status`, `image_urls`).
  3. `listing_events`: Immutable change radar (`LISTED`, `PRICE_DROP`, `PRICE_UP`, `SOLD_OUT`, `RELISTED`).
- **Control Plane & Observability**:
  - **FastAPI** endpoints for triggering jobs, inspecting cluster/worker/queue status, replaying DLQ items, and querying normalized listings & change events.
  - Structured JSON logs (`structlog`), `/healthz` readiness probe, and Prometheus `/metrics` exporter.
- **Engineering Rigor & CI**:
  - Strict typing (`mypy`), linting/formatting (`ruff`), offline parser contract tests + repository/API tests (`pytest`), and GitHub Actions CI.
  - Memory-tuned Docker Compose deployment designed to run reliably within a **2 vCPU / 2 GiB RAM** cloud host (`~365 MB` steady state).

---

## Architecture

```mermaid
flowchart LR
    API["FastAPI Control Plane\n/healthz · /metrics · /api/v1/*"] -->|LPUSH seeds| REDIS["Redis 7\nQueues · Dupefilter · ZSet Retry · DLQ · Heartbeats"]
    REDIS <--> W1["Scrapy-Redis Worker 1\n(nashville_watch)"]
    REDIS <--> W2["Scrapy-Redis Worker 2\n(wind_vintage)"]
    W1 -->|Validate → Normalize → Diff| PG["PostgreSQL 16\nraw_snapshots · watch_listings · listing_events"]
    W2 -->|Validate → Normalize → Diff| PG
    API -->|Query listings & events| PG
```

---

## Quickstart (Local Development)

```bash
# Install dependencies (Python 3.12+ & uv)
uv sync --group dev

# Run quality gates
uv run ruff check src tests
uv run mypy src
uv run pytest -v
```

## Quickstart (Docker Compose)

```bash
cp .env.example .env
# Edit .env with strong database credentials
docker compose up -d --build

# Verify health & cluster status
curl http://127.0.0.1:8000/healthz
curl http://127.0.0.1:8000/api/v1/cluster/status

# Trigger a polite sample crawl
curl -X POST http://127.0.0.1:8000/api/v1/jobs/trigger \
  -H "Content-Type: application/json" \
  -d '{"spider": "nashville_watch", "max_pages": 2}'
```

## Sanitized Sample Outputs

See `docs/samples/` for sanitized normalized listing and change-event samples generated from live runs.

---

## License

This project is licensed under the **MIT Non-Commercial License (MIT-NC)** — see [LICENSE](./LICENSE) for details. Free for personal, educational, research, and technical evaluation use; commercial use requires prior written permission from the author.
