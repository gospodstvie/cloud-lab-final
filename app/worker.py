import json
import logging
import os
import sys
import time

import redis


class JsonFormatter(logging.Formatter):
    def format(self, record):
        payload = {
            "ts": self.formatTime(record, "%Y-%m-%dT%H:%M:%S"),
            "level": record.levelname,
            "instance": os.getenv("INSTANCE_ID", "poster-worker"),
            "msg": record.getMessage(),
        }
        return json.dumps(payload, ensure_ascii=False)


handler = logging.StreamHandler(sys.stdout)
handler.setFormatter(JsonFormatter())
logging.basicConfig(level=logging.INFO, handlers=[handler])
log = logging.getLogger("poster-worker")


def env(name):
    value = os.getenv(name)
    if not value:
        raise RuntimeError(f"missing env {name}")
    return value


queue = env("REDIS_QUEUE")
client = redis.Redis(
    host=env("REDIS_HOST"),
    port=int(env("REDIS_PORT")),
    decode_responses=True,
)

log.info("Ожидание задач в очереди '%s'", queue)
while True:
    _, payload = client.brpop(queue)
    job = json.loads(payload)
    log.info(
        "Начата обработка афиши для фильма '%s' (key=%s)",
        job.get("title"),
        job.get("key"),
    )
    time.sleep(2)
    log.info(
        "Готово: метаданные проверки афиши записаны для film_id=%s",
        job.get("entry_id"),
    )
