# =============================================================================
# CréditScore AI Cameroun - Composants UI Réutilisables
# =============================================================================
from PyQt5.QtWidgets import *
from PyQt5.QtCore import *
from PyQt5.QtGui import *
from config import COLORS, FONT_FAMILY, SCORE_CATEGORIES


def get_stylesheet() -> str:
    c = COLORS
    return f"""
    QMainWindow, QDialog, QWidget {{
        background-color: {c['bg_dark']};
        color: {c['text_light']};
        font-family: '{FONT_FAMILY}', sans-serif;
        font-size: 10pt;
    }}
    QLabel {{ color: {c['text_light']}; }}
    QLabel#title {{ font-size: 18pt; font-weight: bold; color: {c['secondary']}; }}
    QLabel#subtitle {{ font-size: 11pt; color: {c['text_muted']}; }}
    QLabel#section_title {{ font-size: 12pt; font-weight: bold;
        color: {c['text_light']}; border-bottom: 2px solid {c['primary']};
        padding-bottom: 4px; }}

    QPushButton {{
        background-color: {c['primary']};
        color: white; border: none;
        border-radius: 6px; padding: 8px 18px;
        font-size: 10pt; font-weight: bold;
    }}
    QPushButton:hover {{ background-color: #283593; }}
    QPushButton:pressed {{ background-color: #0D1B6B; }}
    QPushButton#btn_secondary {{
        background-color: {c['secondary']};
    }}
    QPushButton#btn_secondary:hover {{ background-color: #E65100; }}
    QPushButton#btn_success {{
        background-color: {c['accent']};
    }}
    QPushButton#btn_danger {{
        background-color: {c['danger']};
    }}
    QPushButton#btn_flat {{
        background-color: transparent;
        color: {c['text_muted']};
        border: 1px solid {c['border']};
    }}
    QPushButton#btn_flat:hover {{
        color: {c['text_light']};
        background-color: {c['bg_card']};
    }}

    QLineEdit, QComboBox, QSpinBox, QDateEdit, QTextEdit, QPlainTextEdit {{
        background-color: {c['bg_input']};
        color: {c['text_light']};
        border: 1px solid {c['border']};
        border-radius: 5px; padding: 6px 10px;
        font-size: 10pt;
    }}
    QLineEdit:focus, QComboBox:focus, QSpinBox:focus {{
        border: 1px solid {c['primary']};
    }}
    QComboBox::drop-down {{ border: none; }}
    QComboBox QAbstractItemView {{
        background-color: {c['bg_card']};
        color: {c['text_light']};
        selection-background-color: {c['primary']};
    }}

    QTableWidget {{
        background-color: {c['bg_card']};
        color: {c['text_light']};
        border: 1px solid {c['border']};
        gridline-color: {c['border']};
        border-radius: 5px;
    }}
    QTableWidget::item {{ padding: 6px 8px; }}
    QTableWidget::item:selected {{
        background-color: {c['primary']};
        color: white;
    }}
    QHeaderView::section {{
        background-color: {c['bg_dark']};
        color: {c['text_muted']};
        border: none; border-bottom: 1px solid {c['border']};
        padding: 8px; font-weight: bold;
    }}

    QTabWidget::pane {{
        border: 1px solid {c['border']};
        background-color: {c['bg_card']};
        border-radius: 5px;
    }}
    QTabBar::tab {{
        background-color: {c['bg_dark']};
        color: {c['text_muted']};
        padding: 8px 20px; border-radius: 4px;
        margin-right: 2px;
    }}
    QTabBar::tab:selected {{
        background-color: {c['primary']};
        color: white;
    }}

    QGroupBox {{
        border: 1px solid {c['border']};
        border-radius: 6px; margin-top: 10px;
        padding-top: 10px;
        color: {c['text_light']};
    }}
    QGroupBox::title {{
        subcontrol-origin: margin; subcontrol-position: top left;
        padding: 0 8px; color: {c['secondary']};
        font-weight: bold;
    }}

    QScrollBar:vertical {{
        background: {c['bg_card']}; width: 8px; border-radius: 4px;
    }}
    QScrollBar::handle:vertical {{
        background: {c['border']}; border-radius: 4px; min-height: 20px;
    }}
    QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; }}

    QMessageBox {{
        background-color: {c['bg_card']};
        color: {c['text_light']};
    }}
    QProgressBar {{
        background-color: {c['bg_input']}; border-radius: 5px;
        text-align: center; color: white;
    }}
    QProgressBar::chunk {{
        background-color: {c['primary']}; border-radius: 5px;
    }}
    """


class StatCard(QFrame):
    """Carte de statistique pour le dashboard."""
    def __init__(self, title, value, subtitle="", color=None, parent=None):
        super().__init__(parent)
        self.setObjectName("stat_card")
        color = color or COLORS["primary"]
        self.setStyleSheet(f"""
            QFrame#stat_card {{
                background-color: {COLORS['bg_card']};
                border: 1px solid {COLORS['border']};
                border-left: 4px solid {color};
                border-radius: 8px; padding: 5px;
            }}
        """)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(15, 12, 15, 12)

        lbl_title = QLabel(title)
        lbl_title.setStyleSheet(f"color: {COLORS['text_muted']}; font-size: 9pt;")

        lbl_value = QLabel(str(value))
        lbl_value.setStyleSheet(f"color: {color}; font-size: 22pt; font-weight: bold;")

        layout.addWidget(lbl_title)
        layout.addWidget(lbl_value)

        if subtitle:
            lbl_sub = QLabel(subtitle)
            lbl_sub.setStyleSheet(f"color: {COLORS['text_muted']}; font-size: 8pt;")
            layout.addWidget(lbl_sub)

    def update_value(self, value):
        for child in self.findChildren(QLabel):
            if "pt; font-weight: bold;" in child.styleSheet():
                child.setText(str(value))
                break


class ScoreGauge(QWidget):
    """Jauge circulaire pour afficher le score de crédit."""
    def __init__(self, score=0, parent=None):
        super().__init__(parent)
        self.score = score
        self.setMinimumSize(200, 200)
        self.setMaximumSize(250, 250)

    def set_score(self, score):
        self.score = score
        self.update()

    def get_color_for_score(self, score):
        for cat, (low, high, color) in SCORE_CATEGORIES.items():
            if low <= score <= high:
                return color
        return "#8B949E"

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)

        w, h = self.width(), self.height()
        margin = 20
        rect = QRectF(margin, margin, w - 2*margin, h - 2*margin)

        # Arc de fond
        painter.setPen(QPen(QColor(COLORS["border"]), 14, Qt.SolidLine, Qt.RoundCap))
        painter.drawArc(rect, -220 * 16, -260 * 16)

        # Arc de valeur
        color = self.get_color_for_score(self.score)
        angle = int(-260 * (self.score / 1000))
        gradient_pen = QPen(QColor(color), 14, Qt.SolidLine, Qt.RoundCap)
        painter.setPen(gradient_pen)
        painter.drawArc(rect, -220 * 16, angle * 16)

        # Score au centre
        painter.setPen(QColor(COLORS["text_light"]))
        font = QFont(FONT_FAMILY, 28, QFont.Bold)
        painter.setFont(font)
        painter.drawText(QRectF(0, h*0.3, w, h*0.3), Qt.AlignCenter, str(self.score))

        # Label /1000
        painter.setPen(QColor(COLORS["text_muted"]))
        font2 = QFont(FONT_FAMILY, 9)
        painter.setFont(font2)
        painter.drawText(QRectF(0, h*0.58, w, h*0.2), Qt.AlignCenter, "/ 1000")

        # Catégorie
        cat = next((c for c, (lo, hi, _) in SCORE_CATEGORIES.items()
                    if lo <= self.score <= hi), "—")
        painter.setPen(QColor(color))
        font3 = QFont(FONT_FAMILY, 10, QFont.Bold)
        painter.setFont(font3)
        painter.drawText(QRectF(0, h*0.72, w, h*0.2), Qt.AlignCenter, cat)


class LoadingOverlay(QWidget):
    """Overlay de chargement transparent."""
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WA_TransparentForMouseEvents, False)
        self.setAttribute(Qt.WA_TranslucentBackground)
        layout = QVBoxLayout(self)
        layout.setAlignment(Qt.AlignCenter)

        container = QFrame()
        container.setStyleSheet(f"""
            QFrame {{ background-color: {COLORS['bg_card']};
                border: 1px solid {COLORS['border']};
                border-radius: 10px; padding: 20px; }}
        """)
        c_layout = QVBoxLayout(container)

        spinner = QProgressBar()
        spinner.setRange(0, 0)
        spinner.setFixedWidth(200)
        c_layout.addWidget(spinner)

        lbl = QLabel("Calcul en cours...")
        lbl.setAlignment(Qt.AlignCenter)
        lbl.setStyleSheet(f"color: {COLORS['text_light']}; font-size: 11pt;")
        c_layout.addWidget(lbl)

        layout.addWidget(container)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor(0, 0, 0, 150))