# CrawlerPlatform

[![CI](https://github.com/zhang1836956487/CrawlerPlatform/actions/workflows/ci.yml/badge.svg)](https://github.com/zhang1836956487/CrawlerPlatform/actions/workflows/ci.yml)
![Python 3.12](https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white)
![Scrapy-Redis](https://img.shields.io/badge/Scrapy--Redis-Distributed-60A839)
![FastAPI](https://img.shields.io/badge/FastAPI-Control%20Plane-009688?logo=fastapi&logoColor=white)
![PostgreSQL 16](https://img.shields.io/badge/PostgreSQL-16-4169E1?logo=postgresql&logoColor=white)
![Docker Compose](https://img.shields.io/badge/Docker-Compose-2496ED?logo=docker&logoColor=white)
![License: MIT-NC](https://img.shields.io/badge/License-MIT--NC%20(非商用)-orange)

[English](./README.md) | **简体中文**

一套基于 **Scrapy-Redis + Redis 7 + PostgreSQL 16 + FastAPI + Docker Compose** 构建的生产级**分布式多源名表数据采集与行情变更监控平台**。

> **演进背景**：由 2025 年单机名表采集脚本（`watch_scraper` 系列）重构升级而来，补齐分布式任务调度、指数退避延迟重试、死信队列、三层数据建模、数据契约测试、Prometheus 可观测性与轻量化容器部署闭环。

---

## 核心工程亮点

- **双范式合规采集（100% 遵守 `robots.txt`）**
  - **REST JSON API 源（`nashville_watch`）**：消费 WooCommerce Store API 分页（`X-WP-TotalPages`），直接结构化提取价格、库存与图集 URL，替代早期重型浏览器渲染。
  - **HTML / XPath 源（`wind_vintage`）**：解析 Squarespace 列表卡与详情页报价、商家编号及图集链接。
  - 框架层强制 `ROBOTSTXT_OBEY = True`、`AutoThrottle` 动态限速、低并发礼貌抓取；仅保存图片外链与公开商品字段，零 PII、零登录态绕过。
- **分布式调度与高可用容错**
  - **Scrapy-Redis 共享调度**：多 Worker 节点共享 Redis 请求队列与 `RFPDupeFilter` 请求指纹去重（`SCHEDULER_PERSIST = True`），支持断点续采与横向扩容。
  - **Redis ZSet 指数退避延迟重试 + 死信队列（DLQ）**：自定义 `DelayedRetryAndDLQMiddleware`，遇 `429/5xx` 或网络超时按 `30s → 60s → 120s` 写入 `cp:retry:zset` 异步重试不阻塞进程；超限请求自动转入 `cp:dlq`，支持 FastAPI 一键重放补采。
  - **无中心化节点心跳**：Worker 每 15s 刷新带 `TTL=35s` 的 Redis 心跳键（`cp:heartbeat:{worker_id}`），异常掉线自动感知。
- **PostgreSQL 三层数据建模（SQLAlchemy 2.0 + Alembic）**
  1. `raw_snapshots`（原始审计层）：仅在原始载荷 SHA-256 `payload_hash` 发生变化时追加写入，杜绝重复快照撑爆磁盘。
  2. `watch_listings`（标准化主表）：经 Pydantic v2 强类型契约校验与实体归一化（品牌中英文映射、系列、`Ref.` 型号、表径、年份、附件），以 `(source, external_id)` 联合唯一索引实现幂等 Upsert。
  3. `listing_events`（行情变更雷达）：同事务对比新旧记录，自动捕获 `LISTED`、`PRICE_DROP`、`PRICE_UP`、`SOLD_OUT`、`RELISTED` 事件（线上已实测捕获单表直降 `$10,000 / -5.59%` 的真实调价事件）。
- **控制面与可观测性**
  - FastAPI 提供任务下发（`/api/v1/jobs/trigger`）、集群与队列监控（`/api/v1/cluster/status`）、DLQ 重放（`/api/v1/dlq/replay`）、行情与变更查询接口。
  - 集成 `structlog` 结构化 JSON 日志、`/healthz` 就绪探针与 Prometheus `/metrics` 指标暴露。
- **2C2G 极限调优与欧标工程质量**
  - 多阶段 Docker 构建 + 非 root 运行用户，5 容器（PG / Redis / API / 双 Worker）均设硬性 `mem_limit`，在 **2 vCPU / 2 GiB RAM** 云主机上连续稳定运行，**实测集群常驻内存仅 ~360–400 MB**。
  - GitHub Actions CI 全量校验：`ruff` 代码检查与格式化 + `mypy` 静态类型检查 + `pytest`（单元测试与离线解析契约测试）+ Docker 镜像构建验证。

---

## 系统架构

```mermaid
flowchart LR
    API["FastAPI 控制面\n/healthz · /metrics · /api/v1/*"] -->|LPUSH 种子| REDIS["Redis 7\n共享队列 · 指纹去重 · ZSet延迟重试 · DLQ · 心跳"]
    REDIS <--> W1["Scrapy-Redis Worker 1\n(nashville_watch)"]
    REDIS <--> W2["Scrapy-Redis Worker 2\n(wind_vintage)"]
    W1 -->|校验 → 归一化 → Diff| PG["PostgreSQL 16\nraw_snapshots · watch_listings · listing_events"]
    W2 -->|校验 → 归一化 → Diff| PG
    API -->|查询行情与变更事件| PG
```

---

## 脱敏实跑样本

查看 `docs/samples/` 可直接预览线上实跑导出的脱敏数据（含真实捕获的 `$10,000` 降价 `PRICE_DROP` 事件）：
- [标准化表款样本 (`listings_sample.json`)](./docs/samples/listings_sample.json)
- [行情变更事件样本 (`events_sample.json`)](./docs/samples/events_sample.json)

---

## 快速启动

### 本地开发与测试
```bash
uv sync --group dev
uv run ruff check src tests
uv run mypy src
uv run pytest -v
```

### Docker Compose 一键部署
```bash
cp .env.example .env
# 在 .env 中配置高强度数据库密码
docker compose up -d --build

# 健康检查与集群状态
curl http://127.0.0.1:8000/healthz
curl http://127.0.0.1:8000/api/v1/cluster/status

# 触发一次礼貌采集
curl -X POST http://127.0.0.1:8000/api/v1/jobs/trigger \
  -H "Content-Type: application/json" \
  -d '{"spider": "nashville_watch", "max_pages": 2}'
```

---

## 开源协议

本项目采用 **MIT Non-Commercial License（MIT-NC，非商用协议）**，详见 [LICENSE](./LICENSE)。允许个人学习、研究与面试技术评估免费使用和修改；未经作者书面授权，禁止用于任何商业用途。
