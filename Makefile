.PHONY: install seed test lint eval serve demo

install:
	pip install -e ".[dev]"

seed:
	analyst seed

test:
	pytest

lint:
	ruff check . && ruff format --check . && bandit -q -r analyst evals -ll

eval:
	python -m evals.run --perfiles economico,estandar,maximo --umbral 0.9

serve:
	analyst serve

demo: seed
	analyst ask "¿Por qué bajaron las ventas en marzo?"
