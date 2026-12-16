.PHONY: up down reset test logs

up:
	@test -f .env || cp .env.example .env
	docker compose up -d --build --wait postgres redis api

down:
	docker compose down

reset:
	docker compose down -v

test:
	docker compose run --rm --build api pytest -q -p no:cacheprovider

logs:
	docker compose logs -f api
