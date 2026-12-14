# -*- coding: utf-8 -*-

################################################################################
## Form generated from reading UI file 'preview_window.ui'
##
## Created by: Qt User Interface Compiler version 6.12.0
##
## WARNING! All changes made in this file will be lost when recompiling UI file!
################################################################################

from PySide6.QtCore import (QCoreApplication, QDate, QDateTime, QLocale,
    QMetaObject, QObject, QPoint, QRect,
    QSize, QTime, QUrl, Qt)
from PySide6.QtGui import (QBrush, QColor, QConicalGradient, QCursor,
    QFont, QFontDatabase, QGradient, QIcon,
    QImage, QKeySequence, QLinearGradient, QPainter,
    QPalette, QPixmap, QRadialGradient, QTransform)
from PySide6.QtWidgets import (QApplication, QHBoxLayout, QLabel, QLineEdit,
    QPlainTextEdit, QSizePolicy, QSpacerItem, QVBoxLayout,
    QWidget)

class Ui_PreviewWindow(object):
    def setupUi(self, PreviewWindow):
        if not PreviewWindow.objectName():
            PreviewWindow.setObjectName(u"PreviewWindow")
        PreviewWindow.resize(481, 304)
        self.flowLayout = QHBoxLayout(PreviewWindow)
        self.flowLayout.setObjectName(u"flowLayout")
        self.leftLayout = QVBoxLayout()
        self.leftLayout.setObjectName(u"leftLayout")
        self.title_controls = QLabel(PreviewWindow)
        self.title_controls.setObjectName(u"title_controls")

        self.leftLayout.addWidget(self.title_controls)

        self.pinsLabel = QLabel(PreviewWindow)
        self.pinsLabel.setObjectName(u"pinsLabel")

        self.leftLayout.addWidget(self.pinsLabel)

        self.pinsLineEdit = QLineEdit(PreviewWindow)
        self.pinsLineEdit.setObjectName(u"pinsLineEdit")

        self.leftLayout.addWidget(self.pinsLineEdit)

        self.stimuliLabel = QLabel(PreviewWindow)
        self.stimuliLabel.setObjectName(u"stimuliLabel")

        self.leftLayout.addWidget(self.stimuliLabel)

        self.stimuliLineEdit = QLineEdit(PreviewWindow)
        self.stimuliLineEdit.setObjectName(u"stimuliLineEdit")

        self.leftLayout.addWidget(self.stimuliLineEdit)

        self.selectionErrorLabel = QLabel(PreviewWindow)
        self.selectionErrorLabel.setObjectName(u"selectionErrorLabel")
        self.selectionErrorLabel.setWordWrap(True)

        self.leftLayout.addWidget(self.selectionErrorLabel)

        self.recordingStatusLabel = QLabel(PreviewWindow)
        self.recordingStatusLabel.setObjectName(u"recordingStatusLabel")
        self.recordingStatusLabel.setWordWrap(True)

        self.leftLayout.addWidget(self.recordingStatusLabel)

        self.title_recording_metadata = QLabel(PreviewWindow)
        self.title_recording_metadata.setObjectName(u"title_recording_metadata")
        self.title_recording_metadata.setWordWrap(True)

        self.leftLayout.addWidget(self.title_recording_metadata)

        self.recordingMetadataTextEdit = QPlainTextEdit(PreviewWindow)
        self.recordingMetadataTextEdit.setObjectName(u"recordingMetadataTextEdit")
        self.recordingMetadataTextEdit.setReadOnly(True)

        self.leftLayout.addWidget(self.recordingMetadataTextEdit)

        self.verticalSpacer_2 = QSpacerItem(20, 0, QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Expanding)

        self.leftLayout.addItem(self.verticalSpacer_2)

        self.leftLayout.setStretch(8, 1)

        self.flowLayout.addLayout(self.leftLayout)

        self.rightLayout = QVBoxLayout()
        self.rightLayout.setObjectName(u"rightLayout")
        self.title_overview = QLabel(PreviewWindow)
        self.title_overview.setObjectName(u"title_overview")

        self.rightLayout.addWidget(self.title_overview)


        self.flowLayout.addLayout(self.rightLayout)

        self.flowLayout.setStretch(0, 3)
        self.flowLayout.setStretch(1, 5)

        self.retranslateUi(PreviewWindow)

        QMetaObject.connectSlotsByName(PreviewWindow)
    # setupUi

    def retranslateUi(self, PreviewWindow):
        PreviewWindow.setWindowTitle(QCoreApplication.translate("PreviewWindow", u"Preview", None))
        self.title_controls.setText(QCoreApplication.translate("PreviewWindow", u"Preview", None))
        self.pinsLabel.setText(QCoreApplication.translate("PreviewWindow", u"Pins on display", None))
        self.pinsLineEdit.setPlaceholderText(QCoreApplication.translate("PreviewWindow", u"All (e.g. 1,3,5-8)", None))
#if QT_CONFIG(tooltip)
        self.pinsLineEdit.setToolTip(QCoreApplication.translate("PreviewWindow", u"Physical pin IDs. Leave blank to display all available pins.", None))
#endif // QT_CONFIG(tooltip)
        self.stimuliLabel.setText(QCoreApplication.translate("PreviewWindow", u"Stimuli on display", None))
        self.stimuliLineEdit.setPlaceholderText(QCoreApplication.translate("PreviewWindow", u"All (e.g. 1,3,5-8)", None))
#if QT_CONFIG(tooltip)
        self.stimuliLineEdit.setToolTip(QCoreApplication.translate("PreviewWindow", u"One-based stimulus numbers. Leave blank to display all available stimuli.", None))
#endif // QT_CONFIG(tooltip)
        self.selectionErrorLabel.setText("")
        self.recordingStatusLabel.setText(QCoreApplication.translate("PreviewWindow", u"Load a recording to preview its traces.", None))
        self.title_recording_metadata.setText(QCoreApplication.translate("PreviewWindow", u"Recording metadata", None))
        self.title_overview.setText(QCoreApplication.translate("PreviewWindow", u"Recorded traces", None))
    # retranslateUi

