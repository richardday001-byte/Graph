from PySide6.QtGui import QAction


class MainWindowMenuBuilder:
    """
    Builds the main menu bar and actions for the main window.
    """

    def __init__(self, main_window):
        self.main_window = main_window

    def build(self):
        menubar = self.main_window.menuBar()
        self._build_file_menu(menubar)
        self._build_edit_menu(menubar)
        self._build_view_menu(menubar)

    def _build_file_menu(self, menubar):
        file_menu = menubar.addMenu("File")

        new_action = QAction("New Project", self.main_window)
        new_action.triggered.connect(self.main_window.new_project)

        load_action = QAction("Load Project...", self.main_window)
        load_action.triggered.connect(self.main_window.load_project)

        save_action = QAction("Save Project...", self.main_window)
        save_action.triggered.connect(self.main_window.save_project)

        self.main_window.import_excel_action = QAction(
            "Import Lithology from Excel...",
            self.main_window,
        )
        self.main_window.import_excel_action.triggered.connect(
            self.main_window.import_lithology_from_excel
        )

        self.main_window.import_formation_tops_action = QAction(
            "Import Formation Tops from Excel...",
            self.main_window,
        )
        self.main_window.import_formation_tops_action.triggered.connect(
            self.main_window.import_formation_tops_from_excel
        )

        self.main_window.import_reference_curves_action = QAction(
            "Import Reference Curves...",
            self.main_window,
        )
        self.main_window.import_reference_curves_action.triggered.connect(
            self.main_window.import_reference_curves
        )

        export_action = QAction("Export Predict Excel...", self.main_window)
        export_action.triggered.connect(self.main_window.export_predict)

        exit_action = QAction("Exit", self.main_window)
        exit_action.triggered.connect(self.main_window.close)

        file_menu.addAction(new_action)
        file_menu.addAction(load_action)
        file_menu.addAction(save_action)
        file_menu.addSeparator()
        file_menu.addAction(self.main_window.import_excel_action)
        file_menu.addAction(self.main_window.import_formation_tops_action)
        file_menu.addAction(self.main_window.import_reference_curves_action)
        file_menu.addSeparator()
        file_menu.addAction(export_action)
        file_menu.addSeparator()
        file_menu.addAction(exit_action)

    def _build_edit_menu(self, menubar):
        edit_menu = menubar.addMenu("Edit")

        undo_action = QAction("Undo", self.main_window)
        undo_action.setShortcut("Ctrl+Z")
        undo_action.triggered.connect(self.main_window.track_canvas.undo)

        redo_action = QAction("Redo", self.main_window)
        redo_action.setShortcut("Ctrl+Y")
        redo_action.triggered.connect(self.main_window.track_canvas.redo)

        self.main_window.split_action = QAction(
            "Split Hovered Interval",
            self.main_window,
        )
        self.main_window.split_action.setShortcut("S")
        self.main_window.split_action.triggered.connect(
            self.main_window.track_canvas.split_hovered_interval
        )

        self.main_window.replace_action = QAction(
            "Replace Hovered Interval",
            self.main_window,
        )
        self.main_window.replace_action.setShortcut("R")
        self.main_window.replace_action.triggered.connect(
            self.main_window.track_canvas.replace_hovered_interval
        )

        self.main_window.merge_action = QAction(
            "Merge Hovered Interval",
            self.main_window,
        )
        self.main_window.merge_action.setShortcut("M")
        self.main_window.merge_action.triggered.connect(
            self.main_window.track_canvas.merge_hovered_interval
        )

        self.main_window.merge_all_action = QAction(
            "Merge Adjacent Matching Intervals",
            self.main_window,
        )
        self.main_window.merge_all_action.setShortcut("Ctrl+Shift+M")
        self.main_window.merge_all_action.triggered.connect(
            self.main_window.merge_all_adjacent_intervals
        )

        self.main_window.minimum_thickness_action = QAction(
            "Set Minimum Interval Thickness...",
            self.main_window,
        )
        self.main_window.minimum_thickness_action.triggered.connect(
            self.main_window.set_minimum_interval_thickness
        )

        edit_menu.addAction(undo_action)
        edit_menu.addAction(redo_action)
        edit_menu.addSeparator()
        edit_menu.addAction(self.main_window.split_action)
        edit_menu.addAction(self.main_window.replace_action)
        edit_menu.addAction(self.main_window.merge_action)
        edit_menu.addAction(self.main_window.merge_all_action)
        edit_menu.addSeparator()
        edit_menu.addAction(self.main_window.minimum_thickness_action)

    def _build_view_menu(self, menubar):
        view_menu = menubar.addMenu("View")

        self.main_window.show_formation_labels_action = QAction(
            "Show Formation Labels",
            self.main_window,
        )
        self.main_window.show_formation_labels_action.setCheckable(True)
        self.main_window.show_formation_labels_action.setChecked(
            self.main_window.track_canvas.get_show_formation_labels()
        )
        self.main_window.show_formation_labels_action.toggled.connect(
            self.main_window.track_canvas.set_show_formation_labels
        )

        self.main_window.statistics_action = QAction(
            "Interval Statistics",
            self.main_window,
        )
        self.main_window.statistics_action.triggered.connect(
            self.main_window.show_interval_statistics
        )

        view_menu.addAction(self.main_window.show_formation_labels_action)
        view_menu.addSeparator()
        view_menu.addAction(self.main_window.statistics_action)
        view_menu.addSeparator()

        # Dock toggle actions so closed docks can always be restored
        if getattr(self.main_window, "lithology_palette_dock", None) is not None:
            view_menu.addAction(
                self.main_window.lithology_palette_dock.toggleViewAction()
            )

        if getattr(self.main_window, "formation_manager_dock", None) is not None:
            view_menu.addAction(
                self.main_window.formation_manager_dock.toggleViewAction()
            )

        if getattr(self.main_window, "depth_controls_dock", None) is not None:
            view_menu.addAction(
                self.main_window.depth_controls_dock.toggleViewAction()
            )

        if getattr(self.main_window, "well_reference_dock", None) is not None:
            view_menu.addAction(
                self.main_window.well_reference_dock.toggleViewAction()
            )