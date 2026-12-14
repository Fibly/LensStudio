"""Capture real Qt windows: every workspace at each window size, inline editors and global windows."""

import argparse
import json
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.argv.append("--smoke")
from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication, QDialog
from studio.app import Window
from studio.ui.theme import apply_theme
from studio.model import example
from studio.optics import autofocus

SIZES = [(900, 640), (1366, 768), (1920, 1080), (2560, 1440), (3840, 2160)]


def run(output, allow_native_clamp=False):
    QSettings.setDefaultFormat(QSettings.IniFormat)
    QSettings.setPath(QSettings.IniFormat, QSettings.UserScope, str(output / "settings"))
    os.environ["LOCALAPPDATA"] = str(output / "user")
    app = QApplication.instance() or QApplication([])
    if app.platformName() == "offscreen":
        # The offscreen Windows plugin has no system font database; load host fonts
        # for QA only. The native application uses the Windows font provider.
        from PySide6.QtGui import QFontDatabase

        for filename in ("segoeui.ttf", "segoeuib.ttf", "segoeuisl.ttf"):
            QFontDatabase.addApplicationFont(str(Path(os.environ["WINDIR"]) / "Fonts" / filename))
    apply_theme(app)
    w = Window()
    # Capture a completed matched-sample reference independently of Fast defaults.
    w.fast_mode = False
    w.commands["fast_mode"].setChecked(False)
    w.auto_timer.stop()
    w.render_timer.stop()
    w.show()
    output.mkdir(parents=True, exist_ok=True)
    scale = os.environ.get("QT_SCALE_FACTOR", "1")
    report = {
        "scale": scale,
        "platform": app.platformName(),
        "backend": w.backend,
        "screens": [
            {"size": [s.size().width(), s.size().height()], "dpr": s.devicePixelRatio()}
            for s in app.screens()
        ],
        "windows": [],
        "editors": [],
        "global_windows": [],
        "reduced": [],
        "accessibility": [],
    }
    errors = []

    def exception(kind, value, traceback):
        errors.append(str(value))
        sys.__excepthook__(kind, value, traceback)

    sys.excepthook = exception

    def pump(seconds):
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            app.processEvents()
            time.sleep(0.002)

    manager = w.workspaces
    try:
        p = example("Double Gauss study")
        p.preview["render_samples"] = 24
        p = autofocus(p, p.preview["distance"])
        w.replace_document(p)
        # Samples accumulate in Final; new documents open in Fast.
        w.select_reference_mode()
        w.analyze()
        w.render_next()
        deadline = time.monotonic() + 60
        while (w.sample < 24 or w.analysis_result is None) and time.monotonic() < deadline:
            pump(0.05)
        if w.sample < 24 or w.analysis_result is None:
            raise RuntimeError("Qualification did not finish rendering and analysis")
        for width, height in SIZES:
            w.resize(width, height)
            pump(0.05)
            # Factory workspaces for the size class of this window.
            manager.restore_factory()
            for name in manager.names():
                w.switch_workspace(name)
                pump(0.12)
                w.lens_view.fit_view()
                pump(0.04)
                filename = f"{name.lower()}-{width}-{scale}.png"
                w.grab().save(str(output / filename))
                areas = []
                for area in manager.view.areas.values():
                    areas.append({"editor": area.leaf.editor, "state": {k: v for k, v in area.leaf.state.items() if k != "_previous"},
                                  "size": [area.width(), area.height()], "visible": area.isVisible(),
                                  "shown": area.bundle is not None, "header_fit": area.fit_level})
                    if not area.isVisible() or area.width() < 100 or area.height() < 60:
                        raise RuntimeError(f"{name} at {width}x{height}: {area.leaf.editor} area is too small or hidden")
                report["windows"].append(
                    {
                        "workspace": name,
                        "size_class": manager.workspace().size_class,
                        "requested": [width, height],
                        "actual": [w.width(), w.height()],
                        "areas": areas,
                        "capture": filename,
                    }
                )
                if not allow_native_clamp and (w.width() != width or w.height() != height):
                    raise RuntimeError(f"{name} minimum layout exceeds {width}x{height}")
        w.resize(1920, 1080)
        manager.restore_factory()
        w.switch_workspace("Layout")
        pump(0.1)
        w.commands.search()
        pump(0.08)
        dialog = w.command_dialog
        dialog.grab().save(str(output / f"command-search-{scale}.png"))
        dialog.reject()
        pump(0.02)

        def capture_inline(name, fn):
            """Settings editors open inline in Properties; capture the editor and cancel it."""
            fn()
            pump(0.15)
            editors = list(w.properties.editors.values())
            if not editors:
                raise RuntimeError("No inline editor opened: " + name)
            editor = editors[-1]
            filename = f"editor-{name}-{scale}.png"
            w.properties.grab().save(str(output / filename))
            report["editors"].append({"name": name, "tab": editor.tab, "title": editor.dialog.windowTitle(),
                                      "size": [editor.width(), editor.height()], "capture": filename})
            editor.dialog.reject()
            pump(0.05)

        for name, fn in [
            ("materials", w.materials),
            ("configurations", w.configurations),
            ("physical", w.physical_settings),
            ("focus", w.focus_dialog),
            ("barrel", lambda: w.edit_mechanism("barrel_editor")),
            ("mechanisms", lambda: w.edit_mechanism("mechanism_editor")),
            ("merit", lambda: w.edit_imaging("merit_editor")),
            ("alignment", lambda: w.edit_imaging("alignment")),
            ("tolerances", lambda: w.edit_imaging("tolerance_editor")),
            ("trials", lambda: w.edit_imaging("tolerance_run_settings")),
            ("relationships", lambda: w.edit_engineering("relationships")),
        ]:
            capture_inline(name, fn)

        def capture_area(name, fn, editor):
            fn()
            pump(0.2)
            uid = manager.find_area(editor)
            area = manager.all_areas().get(uid) if uid else None
            if area is None or area.bundle is None:
                raise RuntimeError(f"{name} did not show the {editor} editor")
            filename = f"area-{name}-{scale}.png"
            area.grab().save(str(output / filename))
            report["editors"].append({"name": name, "editor": editor, "workspace": manager.current,
                                      "size": [area.width(), area.height()], "capture": filename})

        capture_area("render", lambda: w.commands["render_settings"].trigger(), "properties")
        capture_area("details", lambda: w.commands["details"].trigger(), "properties")
        capture_area("optimizer", w.optimize, "optimizer")
        capture_area("jitter", w.jitter_dialog, "optimizer")
        capture_area("tolerance", lambda: w.commands["tolerance_workbench"].trigger(), "tolerance")
        capture_area("diagnostics", lambda: w.reveal_analysis("distortion"), "analysis")

        from studio.ui.preferences import apply_preferences
        windows = [("library", None), ("preferences", "interface"), ("preferences", "editing"), ("history", "runs"),
                   ("history", "pinned"), ("history", "sweeps"), ("history", "storage"), ("export", "design"),
                   ("export", "queue"), ("blender", None), ("activity", None), ("help", None)]
        for key, page in windows:
            before = json.dumps(manager.document(), sort_keys=True)
            window = w.open_global(key, page)
            pump(0.15)
            if window is None or not window.isVisible():
                raise RuntimeError("Global window did not open: " + key)
            if json.dumps(manager.document(), sort_keys=True) != before:
                raise RuntimeError("Opening a global window changed the workspace: " + key)
            filename = f"window-{key}{'-' + page if page else ''}-{scale}.png"
            window.grab().save(str(output / filename))
            report["global_windows"].append({"name": key, "page": page, "size": [window.width(), window.height()], "capture": filename})
            if key in ("history", "export", "preferences", "library"):
                apply_preferences(app, 160, True)
                window.resize(800, 480)
                pump(0.05)
                extra = f"reduced-{key}{'-' + page if page else ''}-{scale}.png"
                window.grab().save(str(output / extra))
                report["reduced"].append({"name": key, "page": page, "size": [window.width(), window.height()],
                                          "font_scale": 160, "high_contrast": True, "capture": extra})
                apply_theme(app)
            window.close()
            pump(0.02)
        from studio.ui import productivity
        captured = []

        def capture_dependencies():
            for d in app.topLevelWidgets():
                if isinstance(d, QDialog) and d.isVisible() and d.windowTitle().startswith("Dependencies"):
                    filename = f"dialog-dependencies-{scale}.png"
                    d.grab().save(str(output / filename))
                    captured.append(filename)
                    d.close()
        productivity.show(w, "dependencies")
        pump(0.2)
        capture_dependencies()
        from PySide6.QtGui import QAccessible

        for widget in w.findChildren(__import__("PySide6.QtWidgets", fromlist=["QWidget"]).QWidget):
            if widget.__class__.__name__ in (
                "LensView",
                "ImageView",
                "NumericalPlot",
                "DiagnosticCharts",
                "PupilMap",
                "SpotView",
                "AreaWidget",
            ):
                interface = QAccessible.queryAccessibleInterface(widget)
                assert interface is not None and interface.text(QAccessible.Name), widget.__class__.__name__
                report["accessibility"].append(
                    {
                        "class": widget.__class__.__name__,
                        "name": interface.text(QAccessible.Name),
                        "description": interface.text(QAccessible.Description),
                    }
                )
        report["errors"] = errors
        (output / f"capture-{scale}.json").write_text(json.dumps(report, indent=2), encoding="utf8")
        if errors:
            raise RuntimeError("Qt callback errors: " + "; ".join(errors))
        print(
            json.dumps(
                {
                    "scale": scale,
                    "windows": len(report["windows"]),
                    "editors": len(report["editors"]),
                    "global_windows": len(report["global_windows"]),
                    "backend": w.backend,
                    "errors": errors,
                }
            )
        )
    finally:
        w.dirty = False
        w.close()
        app.processEvents()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, default=Path("validation/professional-ui/captures"))
    parser.add_argument("--virtual-screen", action="store_true")
    parser.add_argument("--allow-native-clamp", action="store_true")
    args, _ = parser.parse_known_args()
    if args.virtual_screen:
        config = Path(".build-tmp") / ("qa-screen-" + os.environ.get("QT_SCALE_FACTOR", "1") + ".json")
        config.parent.mkdir(exist_ok=True)
        config.write_text(
            json.dumps(
                {
                    "screens": [
                        {
                            "name": "QA",
                            "width": 8000,
                            "height": 5000,
                            "logicalDpi": 96,
                            "logicalBaseDpi": 96,
                            "dpr": 1,
                        }
                    ]
                }
            ),
            encoding="utf8",
        )
        os.environ["QT_QPA_PLATFORM"] = "offscreen:configfile=" + config.as_posix()
    run(args.output, args.allow_native_clamp)
