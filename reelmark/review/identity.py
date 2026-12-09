"""Reviewer identity stored in settings and stamped on notes."""

from dataclasses import dataclass

from PySide6 import QtCore, QtWidgets

from reelmark.constants import APP_NAME

SETTINGS_ORGANISATION = "Reelmark"


SETTINGS_APPLICATION = "Reelmark"


# The roles that actually sign off on a shot, offered as a starting point.
# The field stays editable, because every studio names these differently.
REVIEW_ROLES = (
    "VFX Supervisor",
    "VFX Producer",
    "CG Supervisor",
    "Compositing Supervisor",
    "Animation Supervisor",
    "Lead Artist",
    "Artist",
    "Director",
    "Producer",
    "Editor",
    "Client",
)


@dataclass
class ReviewUser:
    """Who is giving the feedback."""

    name: str = ""
    role: str = ""
    studio: str = ""

    @property
    def valid(self) -> bool:
        return bool(self.name.strip())

    def label(self) -> str:
        """One line for the interface and the page headers."""
        if not self.valid:
            return "Not signed in"
        if self.role.strip():
            return f"{self.name.strip()}  ·  {self.role.strip()}"
        return self.name.strip()

    def full_label(self) -> str:
        """Same, with the studio when there is one."""
        label = self.label()
        if self.studio.strip():
            return f"{label}  ·  {self.studio.strip()}"
        return label

    def to_dict(self) -> dict:
        return {"name": self.name, "role": self.role, "studio": self.studio}

    @staticmethod
    def from_dict(data: dict) -> "ReviewUser":
        data = data or {}
        return ReviewUser(
            name=str(data.get("name", "")),
            role=str(data.get("role", "")),
            studio=str(data.get("studio", "")),
        )

    @staticmethod
    def load() -> "ReviewUser":
        """Read whoever signed in last. Kept in QSettings, not a file."""
        settings = QtCore.QSettings(SETTINGS_ORGANISATION, SETTINGS_APPLICATION)
        return ReviewUser(
            name=str(settings.value("reviewer/name", "") or ""),
            role=str(settings.value("reviewer/role", "") or ""),
            studio=str(settings.value("reviewer/studio", "") or ""),
        )

    def save(self) -> None:
        settings = QtCore.QSettings(SETTINGS_ORGANISATION, SETTINGS_APPLICATION)
        settings.setValue("reviewer/name", self.name)
        settings.setValue("reviewer/role", self.role)
        settings.setValue("reviewer/studio", self.studio)
        settings.sync()

    @staticmethod
    def clear() -> None:
        settings = QtCore.QSettings(SETTINGS_ORGANISATION, SETTINGS_APPLICATION)
        settings.remove("reviewer")
        settings.sync()


class ReviewUserDialog(QtWidgets.QDialog):
    """Asked once, then remembered until somebody signs out."""

    def __init__(self, user: ReviewUser, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Who is reviewing?")
        self.setMinimumWidth(420)

        layout = QtWidgets.QVBoxLayout(self)
        layout.setSpacing(10)

        blurb = QtWidgets.QLabel(
            "Your name goes on every note you write and on the review PDF, so "
            "the artist can see who the feedback came from."
        )
        blurb.setWordWrap(True)
        blurb.setObjectName("Dim")
        layout.addWidget(blurb)

        form = QtWidgets.QFormLayout()
        form.setSpacing(8)

        self.name_edit = QtWidgets.QLineEdit(user.name)
        self.name_edit.setPlaceholderText("Victor Rivas")
        form.addRow("Name", self.name_edit)

        self.role_combo = QtWidgets.QComboBox()
        self.role_combo.setEditable(True)
        self.role_combo.addItems(REVIEW_ROLES)
        self.role_combo.setCurrentText(user.role or "VFX Supervisor")
        form.addRow("Role", self.role_combo)

        self.studio_edit = QtWidgets.QLineEdit(user.studio)
        self.studio_edit.setPlaceholderText("Studio name  (optional)")
        form.addRow("Studio", self.studio_edit)

        layout.addLayout(form)

        buttons = QtWidgets.QDialogButtonBox(
            QtWidgets.QDialogButtonBox.StandardButton.Ok | QtWidgets.QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self._accept_if_named)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

        self.name_edit.setFocus()

    def _accept_if_named(self) -> None:
        if not self.name_edit.text().strip():
            QtWidgets.QMessageBox.information(
                self, APP_NAME, "Please enter a name so your notes can be attributed."
            )
            self.name_edit.setFocus()
            return
        self.accept()

    def user(self) -> ReviewUser:
        return ReviewUser(
            name=self.name_edit.text().strip(),
            role=self.role_combo.currentText().strip(),
            studio=self.studio_edit.text().strip(),
        )
