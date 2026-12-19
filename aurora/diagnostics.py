"""Read-only installed-binary diagnostics; never installs or starts a tunnel."""
import sys
import traceback
from . import __version__
from .core import choose_model
from .services import Ollama

def diagnose():
    report={'frozen':bool(getattr(sys,'frozen',False)),'python':sys.version.split()[0]}
    try:
        from PyQt6.QtCore import QT_VERSION_STR, PYQT_VERSION_STR
        report.update(qt=QT_VERSION_STR,pyqt=PYQT_VERSION_STR)
        from PyQt6 import QtNetwork, QtWidgets
        from . import ui
        report.update(version=__version__,success=True)
    except Exception:
        report.update(success=False,error=traceback.format_exc())
        return report
    # Local AI is optional, so its absence is reported but is not a failure.
    try:
        models=Ollama().models(); report.update(model_count=len(models),selected_model=choose_model(models))
    except Exception as error: report.update(model_count=0,ai_unavailable=type(error).__name__)
    return report
