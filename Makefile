PYTHON ?= python3

.PHONY: test lint clean

test:
	PYTHONPATH=tools $(PYTHON) -m unittest discover -s tests -v

lint:
	$(PYTHON) -m py_compile tools/tp_isa.py tools/tpasm.py tools/golden.py

clean:
	rm -rf __pycache__ tools/__pycache__ tests/__pycache__ obj_dir sim/build
