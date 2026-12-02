"""Ponto de entrada para hospedagens que executam um arquivo (Discloud: `MAIN=main.py`).

Faz o mesmo que `python -m bot`.
"""

import sys

from bot.__main__ import main

if __name__ == "__main__":
    sys.exit(main())
