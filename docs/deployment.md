# Deployment and operations

Use the Python 3.12 lock and Node 24 package lock from the same checkout. Run commands from the repository root unless a command changes directories. The console proxies requests to the URL set by **RIFT_URL** at build or dev-server startup. Keep the backend private behind the same trusted network.

## Single-host production profile

This profile runs the API, isolated ingestion worker, PostgreSQL with pgvector, password-protected Redis and an optional Next.js console. Use a recent Docker Compose v2 or v5 with support for **!reset**. The test deployment used Compose v5.8.1. Start from a trusted checkout on a private host. Use an empty project name and a shell without conflicting RIFT or database variables. This example uses **rift-prod**.

~~~sh
python scripts/production_env.py
docker compose -p rift-prod --env-file .env.production -f docker-compose.yml -f compose.cluster.yml -f compose.production.yml --profile web up --build -d --wait --wait-timeout 180
~~~

The generator creates **.env.production** exclusively and refuses to overwrite existing credentials. It assigns random keys to two example namespaces, **demo** and **other**. Replace the namespace map with your real tenant mapping before rollout. Do not commit or share the file. On shared hosts use platform secrets and restrict access to the deployment account. Store credentials with your encrypted database backup. Independent database and Redis passwords must be URL-safe.

- The API listens on [loopback port 18160](http://127.0.0.1:18160/ready) and the optional console on [18161](http://127.0.0.1:18161). Set **RIFT_PORT** and **RIFT_WEB_PORT** to change the published ports. Internal ports stay fixed.
- Open the namespace control and enter the name and corresponding RIFT namespace key. The initial unconfigured request is denied by design. In Python, pass the same secret as the **key** argument of Client. The CLI reads **RIFT_API_KEY** in a separate client shell. Do not set a shared key in the server environment.
- Production mode requires PostgreSQL, Redis, a separate worker and distinct namespace keys of at least 32 characters. API schema pages are disabled. Health checks expose only status. Metrics require the separate **RIFT_METRICS_KEY** or remain unavailable. Use a private scraper with bearer authorization.
- Default limits are 120 data requests per namespace per 60-second Redis window, 16 concurrent requests per API process, 100 pending ingestion jobs per namespace, 12 MB per request and a 15-second body read deadline. Requests over the shared rate limit return HTTP 429 with **Retry-After**. Queue pressure also returns 429. Admission fails closed when Redis is unavailable. Size these controls and storage to your workload.
- Answer caching is off in this profile by default. Set **RIFT_CACHE_SECONDS** only if the data retention policy permits it. The API and worker use read-only root filesystems and bounded temporary space. Each worker renews active job leases and reports its heartbeat through **rift worker-health**.
- Before opening a service to external traffic, configure TLS and trusted proxy handling, edge limits, database backups, capacity alerts and a tested restore procedure. The Compose network assumes a trusted single host. Multi-host traffic needs private encrypted connections.

To stop the stack while preserving data, use the same Compose arguments with **down**. For upgrades, back up PostgreSQL, test the image and migration against a restored copy, then deploy an immutable image. Verify **/ready**, worker health and a known source before switching traffic. Recover from an incompatible migration by restoring the backup and deploying the previous image.

## Local profiles

The base Compose file uses SQLite, a named data volume and an inline worker. It binds published ports to loopback. The web and observability services are opt-in. The latter provisions Prometheus on 9090 and a read-only Grafana viewer on 3001. These endpoints are for local use.

~~~sh
docker compose --profile web --profile observability up --build
~~~

For PostgreSQL, pgvector, Redis and an independent worker, set **POSTGRES_PASSWORD** in the environment to a random URL-safe secret. The following launches a separate Compose project so local SQLite and cluster data are independent. Stop the local profile first to free ports.

~~~sh
docker compose -p rift-cluster -f docker-compose.yml -f compose.cluster.yml --profile web up --build
~~~

For a non-container cluster deployment, install the cluster extra, set **RIFT_DATABASE_URL** to a postgresql+asyncpg URL, **RIFT_REDIS_URL** to a redis or rediss URL and **RIFT_INLINE_WORKER=false**. The migration creates the vector extension and 384-dimensional cosine HNSW index. Provision the extension separately if your migration account lacks permission. Use pgvector 0.8 or later. Start the API and worker in separate terminals.

~~~sh
uv sync --frozen --extra cluster
uv run --frozen --extra cluster rift migrate
uv run --frozen --extra cluster rift serve
uv run --frozen --extra cluster rift worker
~~~

Use the same database, encoder, revision and dimensionality in every writer and reader. Apply migrations once per database. **/ready** verifies the database and configured Redis. It does not load model weights. **/health** reports process liveness. For OTLP export, install the cluster extra and provide the full HTTP traces endpoint in **RIFT_OTLP_ENDPOINT**.

## Neural CPU and GPU

Install the neural extra and set the following variables in a local .env file for the tested CPU pair. The first run needs access to the model repository. Keep the cache between restarts. Use a fresh index or re-ingest when switching encoders.

~~~dotenv
RIFT_EMBEDDING=sentence-transformers/all-MiniLM-L6-v2
RIFT_EMBEDDING_REVISION=1110a243fdf4706b3f48f1d95db1a4f5529b4d41
RIFT_CROSS_ENCODER=cross-encoder/ms-marco-MiniLM-L-6-v2
RIFT_CROSS_REVISION=233902d25c440f23af6f7d6e94d2946bac0bee0a
RIFT_DEVICE=cpu
~~~

~~~sh
uv sync --frozen --extra neural
uv run --frozen --extra neural rift migrate
uv run --frozen --extra neural rift serve
~~~

The optional GPU overlay requests an NVIDIA device for encoding and reranking. It uses SQLite and the inline worker. Use a host with compatible drivers and a configured container runtime. This overlay is independent of the cluster overlay.

~~~sh
docker compose -p rift-gpu -f docker-compose.yml -f compose.gpu.yml up --build
~~~

For a combined cluster and neural deployment, build an image with both extras and assign resources to all encoder processes. Specify each extra when running uv commands so the environment stays synchronized.

## Upgrading to 0.3

Upgrade the API, SDK, MCP server and web console together. No SQL schema change is required from 0.2. Remove previous text generation endpoints, model settings and credentials from deployment files and secret stores. Revoke unused credentials at their issuer. Leave RIFT namespace, metrics, storage and optional local encoder settings in place. Existing hosted routes are rejected. Update clients as described in [the API guide](integration.md#picking-an-inference-path).

The default strategy uses query terms to select single or multi-passage extraction. The engine ignores older routing artifacts. Retrain on the new labels before promotion. For offline neural scoring, prefetch both pinned models and set **HF_HUB_OFFLINE=1**. The default hash encoder and byte counter require no model or vocabulary downloads.

## Inference and lifecycle

| Setting | Behavior |
| --- | --- |
| RIFT_CACHE_SECONDS | TTL in seconds. Zero disables caching |
| RIFT_CACHE_THRESHOLD | Set to 1 for exact reuse. Production requires 1. In development, values from 0.9 to below 1 allow similar queries in the same context scope |

The registry holds a small logistic classifier. It chooses single-passage extraction or multi-passage fusion. Both run locally. The dataset in **ml/routing.jsonl** is a ten-row fictional development fixture. Replace it with labeled queries and validate separately before promoting. Training accuracy is an in-sample diagnostic.

~~~sh
uv run --frozen rift train ml/routing.jsonl
uv run --frozen rift models --samples ml/routing.jsonl
~~~

Training prints a content-derived digest. Use **rift promote DIGEST** to make that candidate active. The next automatic inference reads the shared registry. **rift rollback** restores the previous active model after at least two distinct promotions. **rift models --samples FILE** compares batch feature means with the training distribution in standard deviation units, using a 0.05 floor. Use labeled JSONL with query and boolean fusion fields. The optional **--mlflow** flag logs the dataset digest, training metric and router artifact to **MLFLOW_TRACKING_URI** when installed with **uv run --frozen --extra tracking rift train ml/routing.jsonl --mlflow**. The local file-store smoke test used an explicit file URI with **MLFLOW_ALLOW_FILE_STORE=true**.

## Kubernetes and Terraform

Build and publish an immutable image to your own registry through your normal release process. For the cluster image, pass **--build-arg "EXTRAS=--extra cluster"** to docker build. Create a namespace and a **rift-runtime** Secret in advance using your secret manager. Include **RIFT_DATABASE_URL**, **RIFT_REDIS_URL** and **RIFT_NAMESPACE_KEYS**. The chart enables production mode. Set **RIFT_METRICS_KEY** to expose protected metrics. A pre-install or pre-upgrade Job runs migrations. The chart deploys a ClusterIP API and separate workers.

~~~sh
helm lint infrastructure/helm
helm template rift infrastructure/helm --namespace rift
helm upgrade --install rift infrastructure/helm --namespace rift --set-string image="$RIFT_IMAGE" --atomic
~~~

The Terraform module manages the same Helm release in an existing Kubernetes context. Choose one release owner. Supply the image and context variables explicitly. Review the plan before applying it.

~~~sh
terraform -chdir=infrastructure/terraform init -backend=false
terraform -chdir=infrastructure/terraform validate
terraform -chdir=infrastructure/terraform plan -var="image=$RIFT_IMAGE" -var="context=$KUBE_CONTEXT"
~~~

## Operational boundaries

- Without API keys every reachable caller can use every namespace. A shared key gates the API but still allows all namespaces. For separate tenants use **RIFT_NAMESPACE_KEYS**, a JSON object mapping each allowed namespace to an independent secret of at least 16 characters. Unknown namespaces are denied. Rotate keys through your secret manager.
- Place TLS, request size limits, rate limiting and network access controls at the ingress. Keep diagnostics and API schemas private. The anonymous Grafana profile is for local development only.
- Run ingestion workers with memory and CPU limits. Treat supplied PDFs and HTML as untrusted. There is no OCR. Keep large documents in external storage and split them before indexing. Version retention and backup policy are operator responsibilities.
- Memory TTL is logical expiration. SQL cleanup occurs on subsequent writes. Backups and previously cached answers may outlive a row until their own expiry. Disable caching for sensitive data. Protect the database and Redis in transit and at rest.
- Back up the database before changes. Restore into a fresh environment, run **rift migrate**, verify **/ready**, then check a known source and graph revision. Router rollback only switches the classifier. It does not reverse a database migration.
