# Test layers and their commands: docs/specs/testing-strategy.md §2.
# Every PR: `make ci` locally (CI runs `make ci-remote`: everything except Playwright).
# Gates and demos: `make gate`.

.PHONY: e2e-relay e2e-relay-live dev demo dev-backend dev-frontend hosted-up hosted-update hosted-logs hosted-down hosted-config \
	check check-be check-fe lint \
	test test-be test-fe test-agent golden \
	e2e e2e-fe e2e-int e2e-nov18 e2e-qa e2e-qa-live e2e-demo e2e-demo-headed e2e-demo-step e2e-demo-stack e2e-live e2e-report eval-live \
	ci ci-remote gate

SLOW_MO ?= 800
DEMO_PAUSE ?= 2500

# ---- Run ---------------------------------------------------------------

dev:
	docker compose up --build

# Every persona and dev tool on; open http://localhost:5173/dev.
demo:
	docker compose -f docker-compose.yml -f docker-compose.demo.yml up --build

# ---- Hosted POC for developers and QA (MS5): deploy/hosted/README.md --------
# Run on the VM, from the repo root, with deploy/hosted/.env filled in.
HOSTED = docker compose -f deploy/hosted/docker-compose.yml

hosted-up:
	$(HOSTED) up -d --build

hosted-update:
	git pull --ff-only && $(HOSTED) up -d --build

hosted-logs:
	$(HOSTED) logs -f --tail=200 $(ARGS)

hosted-down:
	$(HOSTED) down

# Prints the resolved compose file: checks deploy/hosted/.env without starting anything.
hosted-config:
	$(HOSTED) config --quiet && echo "deploy/hosted: config OK"

dev-backend:
	cd backend && uv run uvicorn app.main:app --reload --host 0.0.0.0 --port 8000

dev-frontend:
	cd frontend && npm run dev

# ---- BE and FE checks ----------------------------------------------------

# BE: ruff (lint + format) and mypy --strict on app, tests, and scripts/.
check-be:
	cd backend && uv run ruff check app tests scripts && uv run ruff format --check app tests scripts && uv run mypy app scripts

# FE: ESLint, tsc, Prettier.
check-fe:
	cd frontend && npm run lint && npx tsc -b --noEmit && npm run format

check: check-be check-fe

lint: check

# ---- Tests ---------------------------------------------------------------

# BE: the whole pytest suite (includes AGENT-DET).
test-be:
	cd backend && uv run pytest --cov=app --cov-report=term-missing:skip-covered && \
	uv run coverage report --include='app/agent/*' --fail-under=85 && \
	uv run coverage report --fail-under=85

# FE: Vitest.
test-fe:
	cd frontend && npm test

test: test-be test-fe

# AGENT-DET: tools, guard, actions, bundles and scenario scripts, scripted model only.
# Moves to `pytest -m agent` when step 11d registers the markers (B1).
test-agent:
	cd backend && uv run pytest -m "agent and not sandbox and not live"

# Regenerate parity goldens and matching frontend mock scenarios (deliberate commit).
golden:
	cd backend && uv run python scripts/record_goldens.py && uv run python scripts/export_fe_fixtures.py
	cd frontend && npx prettier --write src/mocks/scenarios/parity

# Playwright runs locally before every PR (not in CI on PRs; testing strategy §6).
# Deps install only when missing; pass Playwright flags with ARGS, e.g.
#   make e2e-int ARGS='-g "13 wrong files" --project=mobile'
E2E_DEPS = cd e2e && ([ -d node_modules ] || npm ci) && npx playwright install chromium webkit

# FE: Playwright, frontend only (VITE_MOCK=1, @fe suites).
e2e-fe:
	$(E2E_DEPS) && CI=1 npm run test:fe -- $(ARGS)

# INT: Playwright, real frontend + backend, scripted agent (@scripted suites).
e2e-int:
	$(E2E_DEPS) && CI=1 npm run test:scripted -- $(ARGS)

# 18 Nov demo stories NV01–NV11 (@demo-18nov; docs/specs/demo-18nov-feedback.md §5). They
# are also @scripted, so e2e-int runs them too; this runs them alone. Passes with no tests
# until the first stories land (MS6).
e2e-nov18:
	$(E2E_DEPS) && CI=1 npm run test:demo-18nov -- $(ARGS)

# Relay evaluation (spec §18): the Relay stories and the flow v2 catalogue with every chat's typed
# messages through a Relay gateway + the SIA bridge (scripted model). Needs RELAY_GATEWAY_BIN (a
# relay-gateway with relay-sia-bridge installed). Not part of e2e-int.
e2e-relay:
	cd e2e && ([ -d node_modules ] || npm ci) && CI=1 npx playwright test --config=playwright.relay.config.ts $(ARGS)

# The same through Relay with the real model: the @live flow v2 stories (model settings from
# backend/.env or the environment, as e2e-live).
e2e-relay-live:
	$(LOAD_ENV); cd e2e && ([ -d node_modules ] || npm ci) && CI=1 E2E_LIVE=1 npx playwright test --config=playwright.relay.config.ts --grep @live $(ARGS)

# Full demo-script rehearsal (@demo; desktop only; not part of e2e-int).
e2e-demo:
	$(E2E_DEPS) && CI=1 npm run test:demo -- $(ARGS)

e2e-demo-headed:
	$(E2E_DEPS) && CI=1 E2E_SLOW_MO=$(SLOW_MO) E2E_DEMO_PAUSE_MS=$(DEMO_PAUSE) npm run test:demo -- --headed $(ARGS)

e2e-demo-step:
	$(E2E_DEPS) && CI=1 E2E_SLOW_MO=$(SLOW_MO) E2E_DEMO_PAUSE_MS=$(DEMO_PAUSE) E2E_DEMO_STEP=1 npm run test:demo -- --headed $(ARGS)

# The restart beat on Postgres: `make demo` in another terminal first (D10).
e2e-demo-stack:
	$(E2E_DEPS) && CI=1 E2E_DEMO_STACK=1 npm run test:demo -- $(ARGS)

# docs/scenario-queries.md, automated the way a tester works through it (@qa-scripted;
# desktop only; not part of e2e-int). The live run is `make e2e-qa-live` below.
e2e-qa:
	$(E2E_DEPS) && CI=1 npm run test:qa -- $(ARGS)

e2e: e2e-int

# ---- Live layers (need an LLM provider: OpenAI or Azure) --------------------

# AGENT-LIVE: live evaluation. Groups (GROUP=intake, arabic, …) and repeats arrive in step 11d (B1).
eval-live:
	$(LOAD_ENV); cd backend && GROUP=$(GROUP) EVAL_REPEATS=$(EVAL_REPEATS) EVAL_TOLERANCE=$(EVAL_TOLERANCE) uv run python scripts/eval_live.py

# Live targets export backend/.env first, so LLM env vars reach the Playwright process too
# (the backend reads .env itself; the tests need a key in the shell).
LOAD_ENV = if [ -f backend/.env ]; then set -a; . ./backend/.env; set +a; fi

# E2E-LIVE: Playwright with the real model (@live suites).
e2e-live:
	$(LOAD_ENV); $(E2E_DEPS) && CI=1 E2E_LIVE=1 npm run test:live -- $(ARGS)

# The same scenario queries with the real model (@qa-live), agent replies checked too.
e2e-qa-live:
	$(LOAD_ENV); $(E2E_DEPS) && CI=1 E2E_LIVE=1 npm run test:qa-live -- $(ARGS)

e2e-report:
	cd e2e && npx playwright show-report

# ---- Bundles ---------------------------------------------------------------

# Everything a PR needs, run locally. CI runs `check` and `test`; the Playwright part
# Playwright (`e2e-fe`, `e2e-int`) runs locally; report in the PR Testing table.
ci: check test e2e-fe e2e-int

# What CI runs on every PR (no browsers needed).
ci-remote: check test

# Every layer, at gates and before demos.
gate: ci eval-live e2e-live
