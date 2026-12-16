# -*- coding: utf-8 -*-

################################################################################
## Form generated from reading UI file 'stimulus_window.ui'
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
from PySide6.QtWidgets import (QApplication, QDialog, QDoubleSpinBox, QFormLayout,
    QHBoxLayout, QLabel, QPushButton, QSizePolicy,
    QSpacerItem, QSpinBox, QTabWidget, QVBoxLayout,
    QWidget)

class Ui_StimulusWindow(object):
    def setupUi(self, StimulusWindow):
        if not StimulusWindow.objectName():
            StimulusWindow.setObjectName(u"StimulusWindow")
        StimulusWindow.resize(703, 424)
        self.flowLayout = QHBoxLayout(StimulusWindow)
        self.flowLayout.setObjectName(u"flowLayout")
        self.leftLayout = QVBoxLayout()
        self.leftLayout.setObjectName(u"leftLayout")
        self.title_stimulus = QLabel(StimulusWindow)
        self.title_stimulus.setObjectName(u"title_stimulus")

        self.leftLayout.addWidget(self.title_stimulus)

        self.formLayout = QFormLayout()
        self.formLayout.setObjectName(u"formLayout")
        self.nLabel = QLabel(StimulusWindow)
        self.nLabel.setObjectName(u"nLabel")

        self.formLayout.setWidget(0, QFormLayout.ItemRole.LabelRole, self.nLabel)

        self.nSpinBox = QSpinBox(StimulusWindow)
        self.nSpinBox.setObjectName(u"nSpinBox")
        self.nSpinBox.setMinimum(1)
        self.nSpinBox.setValue(1)

        self.formLayout.setWidget(0, QFormLayout.ItemRole.FieldRole, self.nSpinBox)

        self.durLabel = QLabel(StimulusWindow)
        self.durLabel.setObjectName(u"durLabel")

        self.formLayout.setWidget(1, QFormLayout.ItemRole.LabelRole, self.durLabel)

        self.durSpinBox = QDoubleSpinBox(StimulusWindow)
        self.durSpinBox.setObjectName(u"durSpinBox")
        self.durSpinBox.setDecimals(3)
        self.durSpinBox.setMinimum(0.000000000000000)
        self.durSpinBox.setMaximum(1000000.000000000000000)
        self.durSpinBox.setValue(3.000000000000000)

        self.formLayout.setWidget(1, QFormLayout.ItemRole.FieldRole, self.durSpinBox)


        self.leftLayout.addLayout(self.formLayout)

        self.parameterSectionSpacer = QSpacerItem(0, 12, QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Fixed)

        self.leftLayout.addItem(self.parameterSectionSpacer)

        self.add_pulse_button = QPushButton(StimulusWindow)
        self.add_pulse_button.setObjectName(u"add_pulse_button")

        self.leftLayout.addWidget(self.add_pulse_button)

        self.segmentTabWidget = QTabWidget(StimulusWindow)
        self.segmentTabWidget.setObjectName(u"segmentTabWidget")
        self.segmentTabWidget.setMinimumSize(QSize(0, 100))
        self.segmentTabWidget.setAutoFillBackground(False)

        self.leftLayout.addWidget(self.segmentTabWidget)

        self.bottomSpacer = QSpacerItem(0, 12, QSizePolicy.Policy.Minimum, QSizePolicy.Policy.MinimumExpanding)

        self.leftLayout.addItem(self.bottomSpacer)

        self.historyLayout = QHBoxLayout()
        self.historyLayout.setObjectName(u"historyLayout")
        self.undo_button = QPushButton(StimulusWindow)
        self.undo_button.setObjectName(u"undo_button")
        self.undo_button.setEnabled(False)
        self.undo_button.setAutoDefault(False)

        self.historyLayout.addWidget(self.undo_button)

        self.redo_button = QPushButton(StimulusWindow)
        self.redo_button.setObjectName(u"redo_button")
        self.redo_button.setEnabled(False)
        self.redo_button.setAutoDefault(False)

        self.historyLayout.addWidget(self.redo_button)


        self.leftLayout.addLayout(self.historyLayout)

        self.leftLayout.setStretch(5, 1)

        self.flowLayout.addLayout(self.leftLayout)

        self.rightLayout = QVBoxLayout()
        self.rightLayout.setObjectName(u"rightLayout")

        self.flowLayout.addLayout(self.rightLayout)

        self.flowLayout.setStretch(0, 3)
        self.flowLayout.setStretch(1, 5)

        self.retranslateUi(StimulusWindow)

        self.segmentTabWidget.setCurrentIndex(-1)


        QMetaObject.connectSlotsByName(StimulusWindow)
    # setupUi

    def retranslateUi(self, StimulusWindow):
        StimulusWindow.setWindowTitle(QCoreApplication.translate("StimulusWindow", u"Stimulus Editor", None))
        self.title_stimulus.setText(QCoreApplication.translate("StimulusWindow", u"Stimulus designer", None))
        self.nLabel.setText(QCoreApplication.translate("StimulusWindow", u"Number of stimuli", None))
        self.durLabel.setText(QCoreApplication.translate("StimulusWindow", u"Stimulus duration (s)", None))
        self.add_pulse_button.setText(QCoreApplication.translate("StimulusWindow", u"Add pulse", None))
        self.undo_button.setText(QCoreApplication.translate("StimulusWindow", u"Undo", None))
        self.redo_button.setText(QCoreApplication.translate("StimulusWindow", u"Redo", None))
    # retranslateUi

