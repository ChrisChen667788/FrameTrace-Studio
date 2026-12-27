"""Manually reviewed training actions. Examples contain only independently invented data."""

from .cases_bank import ACTIONS as BANK
from .cases_power import ACTIONS as POWER

ACTIONS = {**POWER, **BANK}
