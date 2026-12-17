#!/usr/bin/env python3
"""Entry point for the HarmonyOS accessibility audit engine.

Usage:
  python3 scripts/a11y_audit.py <profile|scan|capture|analyze|fix|verify|report> --project <dir> [options]
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from a11y_engine.cli import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
