# gui_lithology_palette.py

from PySide6.QtWidgets import (
    QWidget,
    QVBoxLayout,
    QPushButton,
    QLabel
)
from PySide6.QtCore import Qt


class LithologyPalette(QWidget):
    """
    Simple lithology selection palette.
    """

    def __init__(self, on_select_callback):
        """
        on_select_callback: function(lithology_name: str)
        """
        super().__init__()
        self.on_select_callback = on_select_callback

        self._build_ui()

    def _build_ui(self):
        layout = QVBoxLayout()
        layout.setAlignment(Qt.AlignTop)

        title = QLabel("Lithology")
        title.setAlignment(Qt.AlignCenter)
        title.setStyleSheet("font-weight: bold; font-size: 14px;")
        layout.addWidget(title)

        lithologies = [
            "NPD Claystone",
            "NPD Marl",
            "NPD Limestone",
            "NPD Sandstone",
            "NPD Siltstone",
            "NPD Tuff",
            "NPD Tuffacious Claystone"
        ]

        for lith in lithologies:
            btn = QPushButton(lith)
            btn.clicked.connect(lambda checked, l=lith: self.select_lithology(l))
            layout.addWidget(btn)

        layout.addStretch()
        self.setLayout(layout)

    def select_lithology(self, lithology_name: str):
        self.on_select_callback(lithology_name)