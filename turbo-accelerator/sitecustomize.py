"""Install the local Turbo performance layer before ``main.py`` is imported."""

import os
import sys

# ``sitecustomize`` runs before Python resolves the script directory.  Add the
# pinned application's root explicitly so the installation can import its two
# patched modules during interpreter startup.
_mpt_root = os.environ.get("MPT_ROOT", "/MoneyPrinterTurbo")
if _mpt_root not in sys.path:
    sys.path.insert(0, _mpt_root)

from moneyprinter_accelerator import install

install()
