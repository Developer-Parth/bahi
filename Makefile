.PHONY: up down test lint model seed verify

up:
	docker compose up --build

down:
	docker compose down -v

test:
	cd api && python -m pytest -q

model:
	cd model && python train.py

verify:
	cd api && python -m app.cli verify-all && python -m app.cli recompute-check

seed:
	cd api && python -m app.seed
