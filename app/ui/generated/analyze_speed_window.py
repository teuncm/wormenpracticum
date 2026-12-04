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
from PySide6.QtWidgets import (QApplication, QComboBox, QHBoxLayout, QLabel,
    QLineEdit, QSizePolicy, QSpacerItem, QVBoxLayout,
    QWidget)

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

        self.pinSpacingLabel = QLabel(AnalyzeSpeedWindow)
        self.pinSpacingLabel.setObjectName(u"pinSpacingLabel")
        self.pinSpacingLabel.setWordWrap(True)

        self.leftLayout.addWidget(self.pinSpacingLabel)

        self.stimulusLabel = QLabel(AnalyzeSpeedWindow)
        self.stimulusLabel.setObjectName(u"stimulusLabel")

        self.leftLayout.addWidget(self.stimulusLabel)

        self.stimulusComboBox = QComboBox(AnalyzeSpeedWindow)
        self.stimulusComboBox.setObjectName(u"stimulusComboBox")
        self.stimulusComboBox.setEnabled(False)

        self.leftLayout.addWidget(self.stimulusComboBox)

        self.detectionStartLabel = QLabel(AnalyzeSpeedWindow)
        self.detectionStartLabel.setObjectName(u"detectionStartLabel")

        self.leftLayout.addWidget(self.detectionStartLabel)

        self.detectionStartLayout = QHBoxLayout()
        self.detectionStartLayout.setObjectName(u"detectionStartLayout")
        self.detectionStartLineEdit = QLineEdit(AnalyzeSpeedWindow)
        self.detectionStartLineEdit.setObjectName(u"detectionStartLineEdit")

        self.detectionStartLayout.addWidget(self.detectionStartLineEdit)


        self.leftLayout.addLayout(self.detectionStartLayout)

        self.detectionEndLabel = QLabel(AnalyzeSpeedWindow)
        self.detectionEndLabel.setObjectName(u"detectionEndLabel")

        self.leftLayout.addWidget(self.detectionEndLabel)

        self.detectionEndLayout = QHBoxLayout()
        self.detectionEndLayout.setObjectName(u"detectionEndLayout")
        self.detectionEndLineEdit = QLineEdit(AnalyzeSpeedWindow)
        self.detectionEndLineEdit.setObjectName(u"detectionEndLineEdit")

        self.detectionEndLayout.addWidget(self.detectionEndLineEdit)


        self.leftLayout.addLayout(self.detectionEndLayout)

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
        self.title_overview = QLabel(AnalyzeSpeedWindow)
        self.title_overview.setObjectName(u"title_overview")

        self.rightLayout.addWidget(self.title_overview)


        self.flowLayout.addLayout(self.rightLayout)

        self.flowLayout.setStretch(0, 3)
        self.flowLayout.setStretch(1, 5)

        self.retranslateUi(AnalyzeSpeedWindow)

        QMetaObject.connectSlotsByName(AnalyzeSpeedWindow)
    # setupUi

    def retranslateUi(self, AnalyzeSpeedWindow):
        AnalyzeSpeedWindow.setWindowTitle(QCoreApplication.translate("AnalyzeSpeedWindow", u"Analyze speed", None))
        self.title_controls.setText(QCoreApplication.translate("AnalyzeSpeedWindow", u"Speed analysis", None))
        self.pinSpacingLabel.setText(QCoreApplication.translate("AnalyzeSpeedWindow", u"Adjacent pin spacing: 3 mm", None))
        self.stimulusLabel.setText(QCoreApplication.translate("AnalyzeSpeedWindow", u"Stimulus", None))
#if QT_CONFIG(accessibility)
        self.stimulusComboBox.setAccessibleName(QCoreApplication.translate("AnalyzeSpeedWindow", u"Recorded stimulus", None))
#endif // QT_CONFIG(accessibility)
        self.detectionStartLabel.setText(QCoreApplication.translate("AnalyzeSpeedWindow", u"Detection start (ms within stimulus)", None))
        self.detectionStartLineEdit.setPlaceholderText(QCoreApplication.translate("AnalyzeSpeedWindow", u"From start", None))
#if QT_CONFIG(tooltip)
        self.detectionStartLineEdit.setToolTip(QCoreApplication.translate("AnalyzeSpeedWindow", u"Optional inclusive lower time bound. Left click the plot to set it.", None))
#endif // QT_CONFIG(tooltip)
        self.detectionEndLabel.setText(QCoreApplication.translate("AnalyzeSpeedWindow", u"Detection end (ms within stimulus)", None))
        self.detectionEndLineEdit.setPlaceholderText(QCoreApplication.translate("AnalyzeSpeedWindow", u"To end", None))
#if QT_CONFIG(tooltip)
        self.detectionEndLineEdit.setToolTip(QCoreApplication.translate("AnalyzeSpeedWindow", u"Optional inclusive upper time bound. Shift-click the plot to set it.", None))
#endif // QT_CONFIG(tooltip)
        self.regionErrorLabel.setText("")
        self.recordingStatusLabel.setText(QCoreApplication.translate("AnalyzeSpeedWindow", u"Load a recording with stimulus metadata.", None))
        self.title_overview.setText(QCoreApplication.translate("AnalyzeSpeedWindow", u"Propagation across pins", None))
    # retranslateUi

