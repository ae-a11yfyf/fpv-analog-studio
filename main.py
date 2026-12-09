"""Point d'entrée de FPV Analog Studio (utilisé aussi par PyInstaller)."""

import sys

from fpv_studio.app import run

if __name__ == "__main__":
    sys.exit(run())
