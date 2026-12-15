# -*- coding: utf-8 -*-

################################################################################
## Form generated from reading UI file 'analyze_speed_window.ui'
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
from PySide6.QtWidgets import (QApplication, QComboBox, QFormLayout, QHBoxLayout,
    QLabel, QLineEdit, QSizePolicy, QSpacerItem,
    QVBoxLayout, QWidget)

class Ui_AnalyzeSpeedWindow(object):
    def setupUi(self, AnalyzeSpeedWindow):
        if not AnalyzeSpeedWindow.objectName():
            AnalyzeSpeedWindow.setObjectName(u"AnalyzeSpeedWindow")
        AnalyzeSpeedWindow.resize(481, 304)
        self.flowLayout = QHBoxLayout(AnalyzeSpeedWindow)
        self.flowLayout.setObjectName(u"flowLayout")
        self.leftLayout = QVBoxLayout()
        self.leftLayout.setObjectName(u"leftLayout")
        self.title_controls = QLabel(AnalyzeSpeedWindow)
        self.title_controls.setObjectName(u"title_controls")

        self.leftLayout.addWidget(self.title_controls)

        self.selectionLayout = QFormLayout()
        self.selectionLayout.setObjectName(u"selectionLayout")
        self.detectionStartLabel = QLabel(AnalyzeSpeedWindow)
        self.detectionStartLabel.setObjectName(u"detectionStartLabel")

        self.selectionLayout.setWidget(0, QFormLayout.ItemRole.LabelRole, self.detectionStartLabel)

        self.detectionStartLineEdit = QLineEdit(AnalyzeSpeedWindow)
        self.detectionStartLineEdit.setObjectName(u"detectionStartLineEdit")

        self.selectionLayout.setWidget(0, QFormLayout.ItemRole.FieldRole, self.detectionStartLineEdit)

        self.detectionEndLabel = QLabel(AnalyzeSpeedWindow)
        self.detectionEndLabel.setObjectName(u"detectionEndLabel")

        self.selectionLayout.setWidget(1, QFormLayout.ItemRole.LabelRole, self.detectionEndLabel)

        self.detectionEndLineEdit = QLineEdit(AnalyzeSpeedWindow)
        self.detectionEndLineEdit.setObjectName(u"detectionEndLineEdit")

        self.selectionLayout.setWidget(1, QFormLayout.ItemRole.FieldRole, self.detectionEndLineEdit)


        self.leftLayout.addLayout(self.selectionLayout)

        self.pinSpacingLabel = QLabel(AnalyzeSpeedWindow)
        self.pinSpacingLabel.setObjectName(u"pinSpacingLabel")
        self.pinSpacingLabel.setWordWrap(True)

        self.leftLayout.addWidget(self.pinSpacingLabel)

        self.stimulusComboBox = QComboBox(AnalyzeSpeedWindow)
        self.stimulusComboBox.setObjectName(u"stimulusComboBox")
        self.stimulusComboBox.setEnabled(False)

        self.leftLayout.addWidget(self.stimulusComboBox)

        self.regionErrorLabel = QLabel(AnalyzeSpeedWindow)
        self.regionErrorLabel.setObjectName(u"regionErrorLabel")
        self.regionErrorLabel.setWordWrap(True)

        self.leftLayout.addWidget(self.regionErrorLabel)

        self.recordingStatusLabel = QLabel(AnalyzeSpeedWindow)
        self.recordingStatusLabel.setObjectName(u"recordingStatusLabel")
        self.recordingStatusLabel.setWordWrap(True)

        self.leftLayout.addWidget(self.recordingStatusLabel)

        self.verticalSpacer_2 = QSpacerItem(20, 40, QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Expanding)

        self.leftLayout.addItem(self.verticalSpacer_2)


        self.flowLayout.addLayout(self.leftLayout)

        self.rightLayout = QVBoxLayout()
        self.rightLayout.setObjectName(u"rightLayout")

        self.flowLayout.addLayout(self.rightLayout)

        self.flowLayout.setStretch(0, 3)
        self.flowLayout.setStretch(1, 5)

        self.retranslateUi(AnalyzeSpeedWindow)

        QMetaObject.connectSlotsByName(AnalyzeSpeedWindow)
    # setupUi

    def retranslateUi(self, AnalyzeSpeedWindow):
        AnalyzeSpeedWindow.setWindowTitle(QCoreApplication.translate("AnalyzeSpeedWindow", u"Analyze speed", None))
        self.title_controls.setText(QCoreApplication.translate("AnalyzeSpeedWindow", u"Speed analysis", None))
        self.detectionStartLabel.setText(QCoreApplication.translate("AnalyzeSpeedWindow", u"Detection start (ms)", None))
        self.detectionStartLineEdit.setPlaceholderText(QCoreApplication.translate("AnalyzeSpeedWindow", u"From start", None))
#if QT_CONFIG(tooltip)
        self.detectionStartLineEdit.setToolTip(QCoreApplication.translate("AnalyzeSpeedWindow", u"Start within each stimulus, inclusive. Left-click the plot to set it.", None))
#endif // QT_CONFIG(tooltip)
        self.detectionEndLabel.setText(QCoreApplication.translate("AnalyzeSpeedWindow", u"Detection end (ms)", None))
        self.detectionEndLineEdit.setPlaceholderText(QCoreApplication.translate("AnalyzeSpeedWindow", u"To end", None))
#if QT_CONFIG(tooltip)
        self.detectionEndLineEdit.setToolTip(QCoreApplication.translate("AnalyzeSpeedWindow", u"End within each stimulus, inclusive. Shift-click the plot to set it.", None))
#endif // QT_CONFIG(tooltip)
        self.pinSpacingLabel.setText(QCoreApplication.translate("AnalyzeSpeedWindow", u"Adjacent pin spacing: 3 mm", None))
#if QT_CONFIG(accessibility)
        self.stimulusComboBox.setAccessibleName(QCoreApplication.translate("AnalyzeSpeedWindow", u"Recorded stimulus", None))
#endif // QT_CONFIG(accessibility)
        self.regionErrorLabel.setText("")
        self.recordingStatusLabel.setText(QCoreApplication.translate("AnalyzeSpeedWindow", u"Load a recording with stimulus metadata.", None))
    # retranslateUi

