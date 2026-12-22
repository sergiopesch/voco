#!/usr/bin/python3
"""One focused Qt field for scripts/test-fix-text.py: synthetic text only.

    fix-text-qt.py 5|6 line|plain|rich|password|quick STATE_FILE [HTML]

Writes the field's own text, markup, caret, selection and undo state to
STATE_FILE at every change, so the harness can read what the field holds
without the accessibility interface, which most Qt sessions leave off.
"""
import importlib
import json
import os
import sys

major, widget, state_file = sys.argv[1:4]
html = sys.argv[4] if len(sys.argv) > 4 else None
QtWidgets = importlib.import_module(f"PyQt{major}.QtWidgets")
QtCore = importlib.import_module(f"PyQt{major}.QtCore")
QtGui = importlib.import_module(f"PyQt{major}.QtGui")

app = QtWidgets.QApplication([sys.argv[0]])
app.setApplicationName("voco-fix-field")
app.setDesktopFileName("voco-fix-field")

QML = """
import QtQuick
import QtQuick.Controls
ApplicationWindow {
    visible: true; width: 700; height: 200; title: "voco-fix-field"
    TextArea { objectName: "field"; anchors.fill: parent; focus: true }
}
"""


class Report:
    """What the field holds, by Qt's own account."""

    def __init__(self):
        self.last = None
        self.edited = 0

    def edit(self, *_):
        self.edited += 1

    def read(self):
        if widget == "quick":
            end = field.property("length")
            return {"text": field.property("text"), "caret": field.property("cursorPosition"), "length": end,
                    "selected": field.property("selectedText"), "undo": field.property("canUndo"),
                    "active": bool(app.focusWindow())}
        state = {"active": window.isActiveWindow() and field.hasFocus()}
        if widget in ("line", "password"):
            return {**state, "text": field.text(), "caret": field.cursorPosition(),
                    "selected": field.selectedText(), "undo": field.isUndoAvailable(), "edited": self.edited}
        state.update(text=field.toPlainText(), caret=field.textCursor().position(),
                     selected=field.textCursor().selectedText(), undo=field.document().isUndoAvailable())
        if widget == "rich":
            state["html"] = field.toHtml()
        return state

    def write(self):
        state = {**self.read(), "platform": app.platformName(), "qt": QtCore.qVersion()}
        if state != self.last:
            self.last = state
            with open(state_file + ".part", "w") as file:
                json.dump(state, file)
            os.rename(state_file + ".part", state_file)


report = Report()
if widget == "quick":
    qml = importlib.import_module(f"PyQt{major}.QtQml")
    engine = qml.QQmlApplicationEngine()
    engine.loadData(QML.encode())
    window = engine.rootObjects()[0]
    field = window.findChild(QtCore.QObject, "field")
else:
    window = QtWidgets.QMainWindow()
    window.setWindowTitle("voco-fix-field")
    field = {"line": QtWidgets.QLineEdit, "password": QtWidgets.QLineEdit, "plain": QtWidgets.QPlainTextEdit,
             "rich": QtWidgets.QTextEdit}[widget]()
    if widget == "password":
        field.setEchoMode(QtWidgets.QLineEdit.EchoMode.Password)
    if widget in ("line", "password"):
        field.textEdited.connect(report.edit)
        holder = QtWidgets.QWidget()
        layout = QtWidgets.QVBoxLayout(holder)
        layout.addWidget(field)
        window.setCentralWidget(holder)
    else:
        window.setCentralWidget(field)
    if html is not None:
        field.setHtml(html)
        cursor = field.textCursor()
        cursor.movePosition(QtGui.QTextCursor.MoveOperation.End)
        field.setTextCursor(cursor)
    window.resize(700, 200)
    window.show()
    field.setFocus()
timer = QtCore.QTimer()
timer.timeout.connect(report.write)
timer.start(20)
sys.exit(app.exec())
