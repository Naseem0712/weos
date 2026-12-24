"""Dedicated fixed-glass glazing profiles, not structural rectangular tube stock.

Owner-confirmed nominal dimensions/origins and maximum glass thickness only.
These profiles have no verified cutting, stock, mass or supplier-price rules yet.
Never pass these identities through the casement or rectangular joining tube
cost/cut formulas.
"""
from copy import deepcopy
from functools import lru_cache
import json
from pathlib import Path


@lru_cache(maxsize=1)
def _rows():
    path = Path(__file__).resolve().parents[1] / "seed_data" / "fixed_glazing_profiles.json"
    return json.loads(path.read_text(encoding="utf-8"))["profiles"]


def fixed_glazing_profiles():
    return deepcopy(_rows())


def fixed_glazing_profile(profile_id):
    return next((deepcopy(row) for row in _rows() if row["id"] == profile_id), None)
