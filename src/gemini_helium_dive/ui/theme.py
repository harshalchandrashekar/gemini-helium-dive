"""Modern dark Windows theme stylesheet for Gemini Helium Dive."""

DARK_QSS = """
QMainWindow, QDialog {
    background-color: #0b1020;
    color: #e5ecf6;
    font-family: "Segoe UI";
    font-size: 13px;
}

QWidget {
    color: #e5ecf6;
    font-family: "Segoe UI";
    font-size: 13px;
}

QTabWidget::pane {
    border: 1px solid #1e293b;
    border-radius: 12px;
    background-color: #10172a;
    margin-top: 6px;
}

QTabBar::tab {
    background-color: #0f172a;
    color: #94a3b8;
    border: 1px solid transparent;
    border-radius: 9px;
    padding: 9px 18px;
    margin-right: 6px;
    font-weight: 600;
}

QTabBar::tab:selected {
    background-color: #172554;
    color: #e0f2fe;
    border: 1px solid #38bdf8;
}

QTabBar::tab:hover:!selected {
    background-color: #1e293b;
    color: #e2e8f0;
}

QFrame#Card {
    background-color: #131c33;
    border: 1px solid #22304d;
    border-radius: 12px;
}

QLabel#Title {
    font-size: 20px;
    font-weight: 700;
    color: #f8fafc;
}

QLabel#Subtitle {
    color: #94a3b8;
    font-size: 12px;
}

QLabel#Badge {
    background-color: #172554;
    color: #7dd3fc;
    border: 1px solid #0284c7;
    border-radius: 10px;
    padding: 3px 10px;
    font-size: 11px;
    font-weight: 700;
}

QLabel#BadgeWarn {
    background-color: #3f1d1d;
    color: #fca5a5;
    border: 1px solid #dc2626;
    border-radius: 10px;
    padding: 3px 10px;
    font-size: 11px;
    font-weight: 700;
}

QLabel#BadgeOk {
    background-color: #052e2b;
    color: #5eead4;
    border: 1px solid #0d9488;
    border-radius: 10px;
    padding: 3px 10px;
    font-size: 11px;
    font-weight: 700;
}

QLineEdit, QTextEdit, QPlainTextEdit, QComboBox, QSpinBox, QDoubleSpinBox {
    background-color: #0b1224;
    border: 1px solid #2b3b5c;
    border-radius: 8px;
    padding: 7px 10px;
    color: #f1f5f9;
    selection-background-color: #0284c7;
}

QLineEdit:focus, QTextEdit:focus, QPlainTextEdit:focus, QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus {
    border: 1px solid #38bdf8;
}

QComboBox::drop-down {
    border: none;
    width: 24px;
}

QComboBox QAbstractItemView {
    background-color: #0f172a;
    border: 1px solid #334155;
    selection-background-color: #1e40af;
    color: #f1f5f9;
}

QPushButton {
    background-color: #1e293b;
    border: 1px solid #334155;
    border-radius: 8px;
    padding: 7px 14px;
    font-weight: 600;
    color: #e2e8f0;
}

QPushButton:hover {
    background-color: #27364f;
    border-color: #475569;
}

QPushButton:pressed {
    background-color: #0f172a;
}

QPushButton:disabled {
    background-color: #131b2c;
    color: #64748b;
    border-color: #1e293b;
}

QPushButton#Primary {
    background-color: #0284c7;
    border: 1px solid #38bdf8;
    color: #f8fafc;
}

QPushButton#Primary:hover {
    background-color: #0369a1;
}

QPushButton#Success {
    background-color: #0f766e;
    border: 1px solid #2dd4bf;
    color: #f0fdfa;
}

QPushButton#Success:hover {
    background-color: #115e59;
}

QPushButton#Danger {
    background-color: #991b1b;
    border: 1px solid #f87171;
    color: #fef2f2;
}

QPushButton#Danger:hover {
    background-color: #7f1d1d;
}

QTableWidget {
    background-color: #0b1224;
    border: 1px solid #22304d;
    border-radius: 10px;
    gridline-color: #1e293b;
    selection-background-color: #1e3a8a;
}

QHeaderView::section {
    background-color: #131c33;
    color: #94a3b8;
    border: none;
    border-bottom: 1px solid #22304d;
    padding: 8px 10px;
    font-weight: 700;
}

QCheckBox {
    spacing: 8px;
}

QCheckBox::indicator {
    width: 18px;
    height: 18px;
    border-radius: 5px;
    border: 1px solid #3b4d70;
    background-color: #0b1224;
}

QCheckBox::indicator:checked {
    background-color: #0284c7;
    border-color: #38bdf8;
}

QScrollBar:vertical {
    background: #0b1224;
    width: 10px;
    border-radius: 5px;
}

QScrollBar::handle:vertical {
    background: #334155;
    border-radius: 5px;
    min-height: 24px;
}

QGroupBox {
    border: 1px solid #22304d;
    border-radius: 10px;
    margin-top: 10px;
    padding: 12px 10px 10px 10px;
    font-weight: 700;
    color: #bae6fd;
}

QGroupBox::title {
    subcontrol-origin: margin;
    left: 12px;
    padding: 0 6px;
}
"""
