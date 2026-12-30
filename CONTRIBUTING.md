# Contributing to QuoteXPro

Thank you for your interest in contributing to **QuoteXPro**!

## Getting Started

1. Fork the repository and create a feature branch:
   ```bash
   git checkout -b feat/your-feature
   ```
2. Set up Python 3.12 and install dependencies:
   ```bash
   uv venv --python 3.12 .venv
   uv pip install -r requirements.txt pytest pytest-asyncio ruff
   ```
3. Run the linter and test suite before opening a PR:
   ```bash
   .venv/bin/ruff check app tests
   .venv/bin/pytest -v
   ```

## Adding a New Font

1. Drop a `.ttf` or `.otf` font file into `assets/fonts/` (for example, `Poppins-Regular.ttf` and optionally `Poppins-Bold.ttf`, `Poppins-Italic.ttf`).
2. `FontRegistry` scans `assets/fonts/` at boot — your font will automatically appear in `/q font` and in the rendered font catalog sticker.
3. Run `PYTHONPATH=. .venv/bin/python scripts/render_sample.py` to visually verify the rendered catalog.

## Adding a New Theme

Add a `ThemePalette` entry to `THEMES` in `app/render/themes.py` and verify it passes `tests/test_renderer.py`.
