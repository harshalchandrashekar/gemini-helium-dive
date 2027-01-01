"""Accounts & API Keys management tab (multiple Helium/Gemini API key profiles)."""

from __future__ import annotations

import threading
from typing import Callable

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ..config import AppSettings
from ..key_store import AccountProfile, KeyStore


class ProfileDialog(QDialog):
    """Modal dialog for adding or editing a named Gemini API key profile."""

    def __init__(self, parent: QWidget | None = None, profile: AccountProfile | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Edit API Key Profile" if profile else "Add Gemini API Key Profile")
        self.setMinimumWidth(460)
        self._editing = profile is not None

        layout = QVBoxLayout(self)
        form = QFormLayout()

        self.label_edit = QLineEdit(profile.label if profile else "")
        self.label_edit.setPlaceholderText("e.g., Personal Free, Backup Key, Work Paid")
        form.addRow("Account label:", self.label_edit)

        key_row = QHBoxLayout()
        self.key_edit = QLineEdit()
        self.key_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.key_edit.setPlaceholderText(
            "Leave blank to keep existing key" if profile else "Paste Gemini API key from Google AI Studio"
        )
        self.show_btn = QPushButton("Show")
        self.show_btn.setCheckable(True)
        self.show_btn.toggled.connect(
            lambda checked: self.key_edit.setEchoMode(
                QLineEdit.EchoMode.Normal if checked else QLineEdit.EchoMode.Password
            )
        )
        key_row.addWidget(self.key_edit, 1)
        key_row.addWidget(self.show_btn)
        form.addRow("API key:", key_row)

        self.tier_combo = QComboBox()
        self.tier_combo.addItem("Free Tier", "free")
        self.tier_combo.addItem("Paid / Pay-As-You-Go", "paid")
        if profile:
            idx = 1 if profile.tier == "paid" else 0
            self.tier_combo.setCurrentIndex(idx)
        form.addRow("Plan tier:", self.tier_combo)

        self.limit_spin = QSpinBox()
        self.limit_spin.setRange(1, 100000)
        self.limit_spin.setValue(profile.daily_limit_hint if profile else 20)
        form.addRow("Daily Helium hint:", self.limit_spin)

        self.notes_edit = QLineEdit(profile.notes if profile else "")
        self.notes_edit.setPlaceholderText("Optional notes (e.g., Google project name)")
        form.addRow("Notes:", self.notes_edit)

        layout.addLayout(form)

        note = QLabel(
            "Stored securely in Windows Credential Manager — never saved as plaintext in settings files."
        )
        note.setWordWrap(True)
        note.setStyleSheet("color: #94a3b8; font-size: 11px; margin-top: 6px;")
        layout.addWidget(note)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self._on_accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _on_accept(self) -> None:
        if not self.label_edit.text().strip():
            QMessageBox.warning(self, "Missing Label", "Please enter a name for this account profile.")
            return
        if not self._editing and not self.key_edit.text().strip():
            QMessageBox.warning(self, "Missing API Key", "Please paste your Gemini API key from Google AI Studio.")
            return
        self.accept()

    def values(self) -> dict:
        return {
            "label": self.label_edit.text().strip(),
            "api_key": self.key_edit.text().strip(),
            "tier": self.tier_combo.currentData(),
            "daily_limit_hint": int(self.limit_spin.value()),
            "notes": self.notes_edit.text().strip(),
        }


class AccountsTab(QWidget):
    """UI panel to manage and switch Gemini API key profiles."""

    active_account_changed = Signal()
    _test_result = Signal(str, bool, str)

    def __init__(
        self,
        key_store: KeyStore,
        get_settings: Callable[[], AppSettings],
        save_settings: Callable[[], None],
    ) -> None:
        super().__init__()
        self.key_store = key_store
        self.get_settings = get_settings
        self.save_settings = save_settings
        self._test_result.connect(self._on_test_result)

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 16, 16, 16)
        root.setSpacing(12)

        header = QFrame()
        header.setObjectName("Card")
        hl = QVBoxLayout(header)
        title = QLabel("Gemini Accounts & API Key Profiles")
        title.setObjectName("Title")
        hl.addWidget(title)
        sub = QLabel(
            "Add multiple Google AI Studio API keys (e.g., separate projects or Personal/Work accounts) "
            "and switch between them anytime with one click. Keys are encrypted by Windows Credential Manager."
        )
        sub.setWordWrap(True)
        sub.setObjectName("Subtitle")
        hl.addWidget(sub)
        privacy = QLabel(
            "Privacy & Terms note: On Google AI Studio's Free Tier, screenshots/audio may be used by Google "
            "to improve models—avoid sharing sensitive passwords or banking screens. Please follow Google's API Terms of Service."
        )
        privacy.setWordWrap(True)
        privacy.setStyleSheet("color: #fbbf24; font-size: 11px; margin-top: 4px;")
        hl.addWidget(privacy)
        root.addWidget(header)

        # Failover toggle card
        opts = QHBoxLayout()
        self.failover_chk = QCheckBox(
            "Auto-switch to next enabled healthy profile when a key hits HTTP 429 / quota limit"
        )
        self.failover_chk.setChecked(self.get_settings().auto_failover_on_429)
        self.failover_chk.toggled.connect(self._on_failover_toggled)
        opts.addWidget(self.failover_chk)
        opts.addStretch(1)
        root.addLayout(opts)

        # Profiles table
        self.table = QTableWidget(0, 7)
        self.table.setHorizontalHeaderLabels(
            ["Active", "Label", "Tier", "Key", "Helium Today", "Live Today", "Status"]
        )
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.verticalHeader().setVisible(False)
        hdr = self.table.horizontalHeader()
        hdr.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        hdr.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(4, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(5, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(6, QHeaderView.ResizeMode.ResizeToContents)
        self.table.cellDoubleClicked.connect(lambda _r, _c: self._activate_selected())
        root.addWidget(self.table, 1)

        # Action buttons
        btns = QHBoxLayout()
        self.add_btn = QPushButton("+ Add API Key")
        self.add_btn.setObjectName("Primary")
        self.add_btn.clicked.connect(self._add_profile)
        btns.addWidget(self.add_btn)

        self.use_btn = QPushButton("Set Active")
        self.use_btn.setObjectName("Success")
        self.use_btn.clicked.connect(self._activate_selected)
        btns.addWidget(self.use_btn)

        self.edit_btn = QPushButton("Edit")
        self.edit_btn.clicked.connect(self._edit_selected)
        btns.addWidget(self.edit_btn)

        self.test_btn = QPushButton("Test Key")
        self.test_btn.clicked.connect(self._test_selected)
        btns.addWidget(self.test_btn)

        self.reset_btn = QPushButton("Reset Counter")
        self.reset_btn.clicked.connect(self._reset_selected)
        btns.addWidget(self.reset_btn)

        self.delete_btn = QPushButton("Delete")
        self.delete_btn.setObjectName("Danger")
        self.delete_btn.clicked.connect(self._delete_selected)
        btns.addWidget(self.delete_btn)
        root.addLayout(btns)

        self.status_label = QLabel("Tip: Get a free API key at https://aistudio.google.com/apikey")
        self.status_label.setOpenExternalLinks(True)
        self.status_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextBrowserInteraction)
        self.status_label.setStyleSheet("color: #94a3b8; font-size: 12px;")
        root.addWidget(self.status_label)

        self.refresh()

    def _on_failover_toggled(self, checked: bool) -> None:
        self.get_settings().auto_failover_on_429 = checked
        self.save_settings()

    def refresh(self) -> None:
        self.key_store.load()
        active_id = self.key_store.active_profile_id
        self.table.setRowCount(len(self.key_store.profiles))
        for row, prof in enumerate(self.key_store.profiles):
            is_active = prof.id == active_id
            items = [
                QTableWidgetItem("★ ACTIVE" if is_active else ""),
                QTableWidgetItem(prof.label),
                QTableWidgetItem(prof.tier.upper()),
                QTableWidgetItem(prof.key_hint),
                QTableWidgetItem(f"{prof.requests_today} / {prof.daily_limit_hint}" if prof.tier == "free" else str(prof.requests_today)),
                QTableWidgetItem(str(prof.live_sessions_today)),
                QTableWidgetItem(prof.status_label()),
            ]
            for col, item in enumerate(items):
                item.setData(Qt.ItemDataRole.UserRole, prof.id)
                if col in (0, 2, 3, 4, 5, 6):
                    item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                self.table.setItem(row, col, item)
        self.failover_chk.setChecked(self.get_settings().auto_failover_on_429)

    def _selected_id(self) -> str | None:
        row = self.table.currentRow()
        if row < 0:
            return None
        item = self.table.item(row, 0)
        return item.data(Qt.ItemDataRole.UserRole) if item else None

    def _add_profile(self) -> None:
        dlg = ProfileDialog(self)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        vals = dlg.values()
        try:
            prof = self.key_store.add_profile(
                label=vals["label"],
                api_key=vals["api_key"],
                tier=vals["tier"],
                daily_limit_hint=vals["daily_limit_hint"],
                notes=vals["notes"],
                set_active=True,
            )
            self.status_label.setText(f"Added and activated '{prof.label}'.")
            self.refresh()
            self.active_account_changed.emit()
        except Exception as exc:
            QMessageBox.critical(self, "Failed to Save Key", str(exc))

    def _edit_selected(self) -> None:
        pid = self._selected_id()
        prof = self.key_store.get_profile(pid)
        if prof is None:
            return
        dlg = ProfileDialog(self, profile=prof)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        vals = dlg.values()
        try:
            self.key_store.update_profile(
                prof.id,
                label=vals["label"],
                api_key=vals["api_key"] or None,
                tier=vals["tier"],
                daily_limit_hint=vals["daily_limit_hint"],
                notes=vals["notes"],
            )
            self.status_label.setText(f"Updated '{vals['label']}'.")
            self.refresh()
            self.active_account_changed.emit()
        except Exception as exc:
            QMessageBox.critical(self, "Failed to Update Profile", str(exc))

    def _activate_selected(self) -> None:
        pid = self._selected_id()
        if not pid:
            return
        prof = self.key_store.set_active_profile(pid)
        self.status_label.setText(f"Active account switched to '{prof.label}'.")
        self.refresh()
        self.active_account_changed.emit()

    def _reset_selected(self) -> None:
        pid = self._selected_id()
        if not pid:
            return
        self.key_store.reset_counters(pid)
        self.status_label.setText("Daily request counters and cooldown reset.")
        self.refresh()

    def _delete_selected(self) -> None:
        pid = self._selected_id()
        prof = self.key_store.get_profile(pid)
        if prof is None:
            return
        resp = QMessageBox.question(
            self,
            "Delete Account Profile",
            f"Remove '{prof.label}' and delete its key from Windows Credential Manager?",
        )
        if resp != QMessageBox.StandardButton.Yes:
            return
        self.key_store.delete_profile(pid)
        self.status_label.setText(f"Deleted '{prof.label}'.")
        self.refresh()
        self.active_account_changed.emit()

    def _test_selected(self) -> None:
        pid = self._selected_id() or self.key_store.active_profile_id
        prof = self.key_store.get_profile(pid)
        if prof is None:
            QMessageBox.information(self, "No Account", "Add an API key profile first.")
            return
        api_key = self.key_store.get_api_key(prof.id)
        if not api_key:
            QMessageBox.warning(self, "Missing Key", f"No API key found in Windows Credential Manager for '{prof.label}'.")
            return
        self.test_btn.setEnabled(False)
        self.status_label.setText(f"Testing '{prof.label}' against Gemini API...")

        def worker() -> None:
            try:
                from google import genai  # noqa: PLC0415

                client = genai.Client(api_key=api_key, http_options={"api_version": "v1beta"})
                models = list(client.models.list())
                count = len(models)
                self._test_result.emit(prof.id, True, f"Valid key! Listed {count} accessible Gemini model(s).")
            except Exception as exc:
                self._test_result.emit(prof.id, False, f"Test failed: {exc}")

        threading.Thread(target=worker, daemon=True).start()

    def _on_test_result(self, profile_id: str, ok: bool, message: str) -> None:
        self.test_btn.setEnabled(True)
        prof = self.key_store.get_profile(profile_id)
        name = prof.label if prof else profile_id
        if ok:
            self.status_label.setText(f"[{name}] {message}")
            QMessageBox.information(self, "API Key Test Passed", f"{name}\n\n{message}")
        else:
            if prof:
                self.key_store.record_error(prof.id, message, is_rate_limit="429" in message)
            self.status_label.setText(f"[{name}] {message}")
            QMessageBox.warning(self, "API Key Test Failed", f"{name}\n\n{message}")
        self.refresh()
