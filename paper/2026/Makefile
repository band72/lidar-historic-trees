# make: figures and paper.pdf from results.json (needs matplotlib and a LaTeX installation)
PYTHON ?= python3

paper.pdf: paper.tex refs.bib numbers.tex
	pdflatex -interaction=nonstopmode -halt-on-error paper > /dev/null
	bibtex paper
	pdflatex -interaction=nonstopmode -halt-on-error paper > /dev/null
	pdflatex -interaction=nonstopmode -halt-on-error paper | grep -E "Overfull|undefined|Output" || true

numbers.tex: results.json figures.py
	$(PYTHON) figures.py
