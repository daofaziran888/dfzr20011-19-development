.PHONY: install backend frontend test scenario scenario-http typecheck build-frontend

install:
	cd backend && python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
	cd frontend && npm ci

backend:
	cd backend && ./run.sh

frontend:
	cd frontend && npm run dev

test:
	cd backend && .venv/bin/python -m unittest discover -s tests -v

scenario:
	cd backend && .venv/bin/python scripts/run_scenario.py

# 先启动后端（make backend），再在另一个终端运行：
scenario-http:
	cd backend && .venv/bin/python scripts/run_scenario_http.py

typecheck:
	cd frontend && npm run typecheck

build-frontend:
	cd frontend && npm run build
