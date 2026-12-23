# Афиша фестиваля короткометражного кино

Единый зачётный проект по курсу «Облачные технологии» (части 1–3).
Стек поднимается одной командой, принимает заявки через Nginx, хранит записи в PostgreSQL и файлы в MinIO, обрабатывает афиши в фоне через Redis.

## Что закрывает курс

- Конфигурация только из окружения (`.env`), секреты не коммитятся.
- Общая сеть Compose: сервисы ходят друг к другу по имени (`api-1`, `db`, `minio`, `redis`).
- PostgreSQL на именованном томе `pg_data`: данные живут после пересоздания контейнера.
- Загрузка афиши в бакет MinIO и запись метаданных в БД.
- Две реплики API за Nginx (round-robin) и отдельный воркер очереди Redis.
- JSON-логи в stdout, healthcheck, пользователь `appuser` (uid 10001), `cap_drop: ALL`.
- GitHub Actions проверяет Compose и собирает образ.
- Манифест Kubernetes: Deployment на 2 реплики, Service, ConfigMap, probes.

## Запуск

```powershell
copy .env.example .env
docker compose up -d --build
docker compose ps
```

API: http://localhost:8080  
Консоль хранилища: http://localhost:9001 (`minioadmin` / `minioadmin123`)

Официальные образы `minio/minio` и `minio/mc` удалены с Docker Hub. Стек использует совместимый образ `pgsty/silo` с тем же S3 API, консолью и клиентом `mc`.

## Сценарий демонстрации

Чередование реплик:

```powershell
curl http://localhost:8080/health
curl http://localhost:8080/health
```

В ответах по очереди `api-1` и `api-2`. Заголовок `X-Upstream` показывает адрес реплики. У Nginx один worker: при `worker_processes auto` каждый процесс ведёт свой счётчик round-robin и с новой машины кажется, что запросы всегда попадают в первую реплику.

Загрузка афиши и фоновая задача:

```powershell
"poster" | Out-File -Encoding ascii sample-poster.jpg
curl -F "title=Солнечный берег" -F "poster=@sample-poster.jpg" http://localhost:8080/entries
docker compose logs --tail=20 poster-worker
```

Файл виден в бакете `posters` (консоль MinIO или `docker compose logs api-checker`).

Сохранность БД:

```powershell
curl http://localhost:8080/entries
docker compose restart db
curl http://localhost:8080/entries
```

Запись остаётся. Пользователь контейнера:

```powershell
docker compose exec api-1 id
docker compose logs api-1
```

`uid=10001(appuser)`, логи — JSON без паролей.

Внутренняя сеть (часть 1): `api-checker` ходит на `http://api-1:8000` и `http://api-2:8000` по имени сервиса.

```powershell
docker compose logs api-checker
```

## Kubernetes

Нужен локальный кластер (Docker Desktop Kubernetes, kind или minikube) и образ `festival-api:ci` внутри него.

```powershell
docker build -t festival-api:ci ./app
kubectl apply -f k8s/deployment-and-service.yaml
kubectl get deploy,pods,svc
```

Deployment держит 2 реплики и сам поднимает Pod вместо ручного `api-1` / `api-2`. Service `festival-api-svc` даёт стабильное имя и балансирует трафик. ConfigMap хранит несекретные параметры. В манифесте курса нет отдельных Pod для PostgreSQL и MinIO, поэтому readiness `/health` станет зелёным только когда эти зависимости доступны по именам из окружения.
