"""Agent-based model of nuraghe construction (repast4py, MPI).

See docs/MODEL.md (ODD description) and docs/MODEL_CHOICES.md.
"""

# C37 (memory): repast4py imports torch (~470 MB resident per process) for its value layers and for
# torch.manual_seed in repast4py.random.init. This model uses neither (all draws are numpy default_rng
# streams; no value layers), so a stub module stands in for torch unless torch is already imported or
# NURAGHE_REAL_TORCH=1. Any other use of torch fails loudly instead of silently.
import os as _os
import sys as _sys
import types as _types

if "torch" not in _sys.modules and _os.environ.get("NURAGHE_REAL_TORCH") != "1":
    _t = _types.ModuleType("torch", "stub installed by model/__init__.py (C37): torch is not used by this model")
    _t.float64 = "torch.float64 (stub)"
    _t.manual_seed = lambda seed: None

    def _missing(name):
        raise AttributeError(f"torch.{name}: torch is stubbed by model/__init__.py (C37); set NURAGHE_REAL_TORCH=1")

    _t.__getattr__ = _missing
    _sys.modules["torch"] = _t
