.PHONY: install run test eval check
install:
	python -m pip install -r requirements.lock
	python -m pip install --no-deps -e .
run:
	threadline serve
test:
	pytest -q
eval:
	python evals/evaluate.py --check
check:
	ruff check src tests evals
	ruff format --check src tests evals
	pytest -q
	python evals/evaluate.py --check

