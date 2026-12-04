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
from PySide6.QtWidgets import (QApplication, QHBoxLayout, QLabel, QLineEdit,
    QSizePolicy, QSlider, QSpacerItem, QVBoxLayout,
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

        self.channelLabel = QLabel(AnalyzeIOWindow)
        self.channelLabel.setObjectName(u"channelLabel")

        self.leftLayout.addWidget(self.channelLabel)

        self.channelSlider = QSlider(AnalyzeIOWindow)
        self.channelSlider.setObjectName(u"channelSlider")
        self.channelSlider.setEnabled(False)
        self.channelSlider.setMinimum(1)
        self.channelSlider.setMaximum(1)
        self.channelSlider.setOrientation(Qt.Orientation.Horizontal)

        self.leftLayout.addWidget(self.channelSlider)

        self.detectionStartLabel = QLabel(AnalyzeIOWindow)
        self.detectionStartLabel.setObjectName(u"detectionStartLabel")

        self.leftLayout.addWidget(self.detectionStartLabel)

        self.detectionStartLayout = QHBoxLayout()
        self.detectionStartLayout.setObjectName(u"detectionStartLayout")
        self.detectionStartLineEdit = QLineEdit(AnalyzeIOWindow)
        self.detectionStartLineEdit.setObjectName(u"detectionStartLineEdit")

        self.detectionStartLayout.addWidget(self.detectionStartLineEdit)


        self.leftLayout.addLayout(self.detectionStartLayout)

        self.detectionEndLabel = QLabel(AnalyzeIOWindow)
        self.detectionEndLabel.setObjectName(u"detectionEndLabel")

        self.leftLayout.addWidget(self.detectionEndLabel)

        self.detectionEndLayout = QHBoxLayout()
        self.detectionEndLayout.setObjectName(u"detectionEndLayout")
        self.detectionEndLineEdit = QLineEdit(AnalyzeIOWindow)
        self.detectionEndLineEdit.setObjectName(u"detectionEndLineEdit")

        self.detectionEndLayout.addWidget(self.detectionEndLineEdit)


        self.leftLayout.addLayout(self.detectionEndLayout)

        self.regionErrorLabel = QLabel(AnalyzeIOWindow)
        self.regionErrorLabel.setObjectName(u"regionErrorLabel")
        self.regionErrorLabel.setWordWrap(True)

        self.leftLayout.addWidget(self.regionErrorLabel)

        self.verticalSpacer_2 = QSpacerItem(20, 40, QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Expanding)

        self.leftLayout.addItem(self.verticalSpacer_2)


        self.flowLayout.addLayout(self.leftLayout)

        self.rightLayout = QVBoxLayout()
        self.rightLayout.setObjectName(u"rightLayout")
        self.title_overview = QLabel(AnalyzeIOWindow)
        self.title_overview.setObjectName(u"title_overview")

        self.rightLayout.addWidget(self.title_overview)


        self.flowLayout.addLayout(self.rightLayout)

        self.flowLayout.setStretch(0, 3)
        self.flowLayout.setStretch(1, 5)

        self.retranslateUi(AnalyzeIOWindow)

        QMetaObject.connectSlotsByName(AnalyzeIOWindow)
    # setupUi

    def retranslateUi(self, AnalyzeIOWindow):
        AnalyzeIOWindow.setWindowTitle(QCoreApplication.translate("AnalyzeIOWindow", u"Analyze IO", None))
        self.title_controls.setText(QCoreApplication.translate("AnalyzeIOWindow", u"IO analysis", None))
        self.channelLabel.setText(QCoreApplication.translate("AnalyzeIOWindow", u"Channel: no data", None))
#if QT_CONFIG(accessibility)
        self.channelSlider.setAccessibleName(QCoreApplication.translate("AnalyzeIOWindow", u"Measurement channel", None))
#endif // QT_CONFIG(accessibility)
        self.detectionStartLabel.setText(QCoreApplication.translate("AnalyzeIOWindow", u"Detection start (ms within stimulus)", None))
        self.detectionStartLineEdit.setPlaceholderText(QCoreApplication.translate("AnalyzeIOWindow", u"From start", None))
#if QT_CONFIG(tooltip)
        self.detectionStartLineEdit.setToolTip(QCoreApplication.translate("AnalyzeIOWindow", u"Optional inclusive lower time bound. Left click the plot to set it.", None))
#endif // QT_CONFIG(tooltip)
        self.detectionEndLabel.setText(QCoreApplication.translate("AnalyzeIOWindow", u"Detection end (ms within stimulus)", None))
        self.detectionEndLineEdit.setPlaceholderText(QCoreApplication.translate("AnalyzeIOWindow", u"To end", None))
#if QT_CONFIG(tooltip)
        self.detectionEndLineEdit.setToolTip(QCoreApplication.translate("AnalyzeIOWindow", u"Optional inclusive upper time bound. Shift-click the plot to set it.", None))
#endif // QT_CONFIG(tooltip)
        self.regionErrorLabel.setText("")
        self.title_overview.setText(QCoreApplication.translate("AnalyzeIOWindow", u"Recorded stimuli", None))
    # retranslateUi

