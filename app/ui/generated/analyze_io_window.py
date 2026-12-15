# -*- coding: utf-8 -*-

################################################################################
## Form generated from reading UI file 'analyze_io_window.ui'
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
from PySide6.QtWidgets import (QApplication, QFormLayout, QHBoxLayout, QLabel,
    QLineEdit, QSizePolicy, QSpacerItem, QVBoxLayout,
    QWidget)

class Ui_AnalyzeIOWindow(object):
    def setupUi(self, AnalyzeIOWindow):
        if not AnalyzeIOWindow.objectName():
            AnalyzeIOWindow.setObjectName(u"AnalyzeIOWindow")
        AnalyzeIOWindow.resize(481, 304)
        self.flowLayout = QHBoxLayout(AnalyzeIOWindow)
        self.flowLayout.setObjectName(u"flowLayout")
        self.leftLayout = QVBoxLayout()
        self.leftLayout.setObjectName(u"leftLayout")
        self.title_controls = QLabel(AnalyzeIOWindow)
        self.title_controls.setObjectName(u"title_controls")

        self.leftLayout.addWidget(self.title_controls)

        self.selectionLayout = QFormLayout()
        self.selectionLayout.setObjectName(u"selectionLayout")
        self.detectionStartLabel = QLabel(AnalyzeIOWindow)
        self.detectionStartLabel.setObjectName(u"detectionStartLabel")

        self.selectionLayout.setWidget(0, QFormLayout.ItemRole.LabelRole, self.detectionStartLabel)

        self.detectionStartLineEdit = QLineEdit(AnalyzeIOWindow)
        self.detectionStartLineEdit.setObjectName(u"detectionStartLineEdit")

        self.selectionLayout.setWidget(0, QFormLayout.ItemRole.FieldRole, self.detectionStartLineEdit)

        self.detectionEndLabel = QLabel(AnalyzeIOWindow)
        self.detectionEndLabel.setObjectName(u"detectionEndLabel")

        self.selectionLayout.setWidget(1, QFormLayout.ItemRole.LabelRole, self.detectionEndLabel)

        self.detectionEndLineEdit = QLineEdit(AnalyzeIOWindow)
        self.detectionEndLineEdit.setObjectName(u"detectionEndLineEdit")

        self.selectionLayout.setWidget(1, QFormLayout.ItemRole.FieldRole, self.detectionEndLineEdit)


        self.leftLayout.addLayout(self.selectionLayout)

        self.regionErrorLabel = QLabel(AnalyzeIOWindow)
        self.regionErrorLabel.setObjectName(u"regionErrorLabel")
        self.regionErrorLabel.setWordWrap(True)

        self.leftLayout.addWidget(self.regionErrorLabel)

        self.recordingStatusLabel = QLabel(AnalyzeIOWindow)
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

        self.retranslateUi(AnalyzeIOWindow)

        QMetaObject.connectSlotsByName(AnalyzeIOWindow)
    # setupUi

    def retranslateUi(self, AnalyzeIOWindow):
        AnalyzeIOWindow.setWindowTitle(QCoreApplication.translate("AnalyzeIOWindow", u"Analyze IO", None))
        self.title_controls.setText(QCoreApplication.translate("AnalyzeIOWindow", u"IO analysis", None))
        self.detectionStartLabel.setText(QCoreApplication.translate("AnalyzeIOWindow", u"Detection start (ms)", None))
        self.detectionStartLineEdit.setPlaceholderText(QCoreApplication.translate("AnalyzeIOWindow", u"From start", None))
#if QT_CONFIG(tooltip)
        self.detectionStartLineEdit.setToolTip(QCoreApplication.translate("AnalyzeIOWindow", u"Start within each stimulus, inclusive. Left-click the plot to set it.", None))
#endif // QT_CONFIG(tooltip)
        self.detectionEndLabel.setText(QCoreApplication.translate("AnalyzeIOWindow", u"Detection end (ms)", None))
        self.detectionEndLineEdit.setPlaceholderText(QCoreApplication.translate("AnalyzeIOWindow", u"To end", None))
#if QT_CONFIG(tooltip)
        self.detectionEndLineEdit.setToolTip(QCoreApplication.translate("AnalyzeIOWindow", u"End within each stimulus, inclusive. Shift-click the plot to set it.", None))
#endif // QT_CONFIG(tooltip)
        self.regionErrorLabel.setText("")
        self.recordingStatusLabel.setText("")
    # retranslateUi

