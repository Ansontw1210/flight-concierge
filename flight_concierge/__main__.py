"""Allow running `python -m flight_concierge <command>`."""

import sys
from .cli import main

if __name__ == "__main__":
    sys.exit(main())
