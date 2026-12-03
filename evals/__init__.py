"""Fixed eval cases and scoring. Always runs offline: `uv run python -m evals`.

  deterministic.py  filter cases on recorded SAM.gov notices (no model)
  model_cases.py    profile extraction + fit ranking + prompt-injection cases (needs a model)
  pipeline_cases.py one full pipeline run: citation validity + review approval (needs a model)
  cases/            the capabilities statements the model cases read
  fixed.py          shared fixed inputs (NOW, the Acme profile)
  __main__.py       thresholds, scorecard, results JSON (evals/results/, gitignored), exit code
"""
