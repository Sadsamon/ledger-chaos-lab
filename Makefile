.PHONY: up down reset test demo logs bench chaos

up:
	@test -f .env || cp .env.example .env
	docker compose up -d --build --wait postgres redis api relay worker provider prometheus grafana

down:
	docker compose down

reset:
	docker compose down -v

# Live relay and worker would race the tests, so stop them first.
test:
	docker compose stop relay worker
	docker compose run --rm --build api pytest -q -p no:cacheprovider

demo: up
	docker compose exec api python chaos-lab/demo.py

logs:
	docker compose logs -f api relay worker

bench:
	bash chaos-lab/bench.sh

chaos:
	bash chaos-lab/chaos.sh
