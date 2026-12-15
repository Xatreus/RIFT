# Contributing to RIFT

Start from a Python 3.12 checkout. Install uv and Node 24. Use a disposable database for tests. Keep service credentials and model caches outside the repository.

~~~sh
uv sync --frozen --extra cluster
uv run --frozen --extra cluster ruff format --check src tests benchmarks examples
uv run --frozen --extra cluster ruff check src tests benchmarks examples
uv run --frozen --extra cluster mypy src
uv run --frozen --extra cluster pytest -q
~~~

For cluster tests, provision disposable pgvector and Redis services, set the URLs described in [Deployment](docs/deployment.md), run migrations, and pass **tests/cluster_smoke.py** explicitly to pytest. The regular suite uses temporary SQLite files.

~~~sh
cd apps/web
npm ci
npm run typecheck
npm run build
npx playwright install chromium --only-shell
npm start
~~~

With the API running on loopback port 8000 and the web app on port 3000, run **npm test** from apps/web in another terminal. The browser test indexes fictional notes in a unique namespace. Use a development database.

Keep API changes paired with Pydantic contracts, SDK methods, tests and examples. For schema changes, preserve **schema_v1.py** as the frozen migration baseline, add an Alembic revision and update the expected head. Exercise old data and fresh installs. Include benchmark inputs, exact model revisions and raw measurements with performance claims. Document untested paths in BUILD_STATUS.md.
