"""Offline test suite. Run: .venv/bin/python -m unittest discover -s tests -t . -v"""
from core.corpus_store import ensure

# Many tests skip when the database is missing, so a checkout without one must
# fail here instead of passing with fewer tests.
ensure()
