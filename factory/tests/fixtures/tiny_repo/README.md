# tiny-repo

Minimal fixture repository used in factory pipeline tests.

Contains one intentional bug in `src/app.py`: `calculate_discount` multiplies
by `percent` directly instead of `percent / 100`.
