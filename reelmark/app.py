"""Application entry point."""

import os
import sys

from PySide6 import QtCore, QtWidgets

from reelmark.constants import APP_NAME, ORG_NAME
from reelmark.theme import STYLESHEET
from reelmark.window.main_window import MainWindow


def main(argv=None) -> int:
    argv = list(sys.argv if argv is None else argv)

    application = QtWidgets.QApplication(argv)
    application.setApplicationName(APP_NAME)
    application.setOrganizationName(ORG_NAME)
    application.setStyle("Fusion")
    application.setStyleSheet(STYLESHEET)

    paths = [path for path in argv[1:] if os.path.exists(path)]
    window = MainWindow(paths)
    window.show()
    # Asked after the window is up, so the dialog has something to sit on.
    QtCore.QTimer.singleShot(0, window.ensure_user)
    return application.exec()


if __name__ == "__main__":
    sys.exit(main())
