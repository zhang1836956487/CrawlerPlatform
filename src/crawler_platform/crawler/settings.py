"""Scrapy & Scrapy-Redis production settings."""

from crawler_platform.config import get_settings

_cfg = get_settings()

BOT_NAME = "crawler_platform"
SPIDER_MODULES = ["crawler_platform.crawler.spiders"]
NEWSPIDER_MODULE = "crawler_platform.crawler.spiders"

# Compliance & politeness (strictly enforced)
ROBOTSTXT_OBEY = True
USER_AGENT = _cfg.crawler_user_agent
DOWNLOAD_DELAY = _cfg.crawler_download_delay
RANDOMIZE_DOWNLOAD_DELAY = True
CONCURRENT_REQUESTS = 4
CONCURRENT_REQUESTS_PER_DOMAIN = _cfg.crawler_concurrent_requests_per_domain
DOWNLOAD_TIMEOUT = 25

AUTOTHROTTLE_ENABLED = True
AUTOTHROTTLE_START_DELAY = 2.0
AUTOTHROTTLE_MAX_DELAY = 20.0
AUTOTHROTTLE_TARGET_CONCURRENCY = 1.5

# Scrapy-Redis distributed scheduling
SCHEDULER = "scrapy_redis.scheduler.Scheduler"
DUPEFILTER_CLASS = "scrapy_redis.dupefilter.RFPDupeFilter"
SCHEDULER_PERSIST = True
SCHEDULER_QUEUE_CLASS = "scrapy_redis.queue.PriorityQueue"
REDIS_URL = _cfg.redis_url
REDIS_START_URLS_AS_SET = False

# Retry handled by our custom ZSet delayed retry & DLQ middleware
RETRY_ENABLED = False
MAX_DELAYED_RETRIES = _cfg.crawler_max_retries

DOWNLOADER_MIDDLEWARES = {
    "scrapy.downloadermiddlewares.retry.RetryMiddleware": None,
    "crawler_platform.crawler.middlewares.DelayedRetryAndDLQMiddleware": 550,
}

ITEM_PIPELINES = {
    "crawler_platform.crawler.pipelines.ContractValidationPipeline": 100,
    "crawler_platform.crawler.pipelines.NormalizationAndPersistencePipeline": 200,
}

EXTENSIONS = {
    "crawler_platform.crawler.extensions.WorkerTelemetryExtension": 500,
}

LOG_LEVEL = _cfg.log_level
TELNETCONSOLE_ENABLED = False
COOKIES_ENABLED = False
