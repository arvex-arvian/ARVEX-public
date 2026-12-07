"""The office manager's code, one module per group (see docs/engineering-handbook.md).

scripts/office_manager.py is the entry point and re-exports every name from here."""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))  # scripts/, for office_bots
