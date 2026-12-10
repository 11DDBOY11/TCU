# Contributing to TCU Pharmacy Ops

1. **Fork & Branch**: Create a feature branch from `main`.
2. **Code Standards**:
   - Backend: Python 3.11+, strict type hints (`mypy`), `ruff` (`E,F,I,B,UP,SIM,C90,N,D`), Google-style docstrings.
   - Frontend: TypeScript `strict` + `noUncheckedIndexedAccess`, ESLint (`jsx-a11y` + `react-hooks`), Prettier.
3. **Run All Checks Before Opening a PR**:
   ```bash
   make check
   ```
4. **Safety & Privacy Rules**:
   - Never commit patient identifiers, prescription IDs, API keys, or `.env` files.
   - Keep forecasting, inventory simulation, and decision rules strictly separated.
