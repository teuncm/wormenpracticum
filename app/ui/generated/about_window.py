# -*- coding: utf-8 -*-

################################################################################
## Form generated from reading UI file 'about_window.ui'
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
from PySide6.QtWidgets import (QApplication, QLabel, QPlainTextEdit, QSizePolicy,
    QVBoxLayout, QWidget)

class Ui_AboutWindow(object):
    def setupUi(self, AboutWindow):
        if not AboutWindow.objectName():
            AboutWindow.setObjectName(u"AboutWindow")
        AboutWindow.resize(780, 540)
        self.verticalLayout = QVBoxLayout(AboutWindow)
        self.verticalLayout.setSpacing(8)
        self.verticalLayout.setObjectName(u"verticalLayout")
        self.title_about = QLabel(AboutWindow)
        self.title_about.setObjectName(u"title_about")

        self.verticalLayout.addWidget(self.title_about)

        self.aboutTextEdit = QPlainTextEdit(AboutWindow)
        self.aboutTextEdit.setObjectName(u"aboutTextEdit")
        self.aboutTextEdit.setReadOnly(True)

        self.verticalLayout.addWidget(self.aboutTextEdit)

        self.projectLinksLabel = QLabel(AboutWindow)
        self.projectLinksLabel.setObjectName(u"projectLinksLabel")
        self.projectLinksLabel.setOpenExternalLinks(True)
        self.projectLinksLabel.setTextInteractionFlags(Qt.TextInteractionFlag.LinksAccessibleByMouse|Qt.TextInteractionFlag.LinksAccessibleByKeyboard)

        self.verticalLayout.addWidget(self.projectLinksLabel)

        self.verticalLayout.setStretch(1, 1)

        self.retranslateUi(AboutWindow)

        QMetaObject.connectSlotsByName(AboutWindow)
    # setupUi

    def retranslateUi(self, AboutWindow):
        AboutWindow.setWindowTitle(QCoreApplication.translate("AboutWindow", u"About", None))
        self.title_about.setText(QCoreApplication.translate("AboutWindow", u"About Wormenpracticum", None))
        self.aboutTextEdit.setPlainText(QCoreApplication.translate("AboutWindow", u"University of Amsterdam \u00b7 Psychobiology practicum\n"
"Stimulus design, recording, and analysis\n"
"\n"
"Credits\n"
"Developed by Teun Mathijssen\n"
"In collaboration with Julia Dawitz, Fedor Musil, and Abdelilah Ahbari\n"
"\n"
"Hardware\n"
"\u2022 UvA 16-pin stimulation and recording interface\n"
"\u2022 NI multifunction data acquisition device with NI-DAQmx\n"
"\u2022 16 single-ended analog inputs, 2 analog outputs, digital pin routing on ports 0 and 2\n"
"\n"
"Bipolar stimulation (electrode arrangement)\n"
"\u2022 The two selected pins form an electrode pair. By default, the DAQ drives them in opposition.\n"
"\u2022 Amplitude is per output. A 0.5 V setting commands +0.5 V and \u22120.5 V, a 1 V difference.\n"
"\u2022 Hold at 0 V keeps the negative pin connected and sets its output to zero.\n"
"\n"
"Pulse shape\n"
"\u2022 Biphasic (default) pulses have two equal phases of opposite polarity.\n"
"\u2022 Monophasic pulses keep one polarity for the entire pulse.\n"
"\n"
"Filter types (SciPy)\n"
"\u2022 Polar"
                        "ity inversion reverses the voltage sign on all pins\n"
"\u2022 Gaussian smoothing uses a centred kernel with standard deviation in ms\n"
"\u2022 Subtract from original returns the input signal minus its Gaussian-smoothed version\n"
"\u2022 Median correction subtracts each channel's median voltage\n"
"\n"
"Filter pipeline\n"
"Original data \u2192 Polarity inversion \u2192 Gaussian smoothing \u2192 Optional subtraction\n"
"\u2192 Median correction \u2192 Filtered data\n"
"Disabled filters are skipped.", None))
        self.projectLinksLabel.setText(QCoreApplication.translate("AboutWindow", u"<a href=\"https://github.com/teuncm/wormenpracticum/issues\">Report a bug</a> \u00b7 <a href=\"https://github.com/teuncm/wormenpracticum\">GitHub project</a>", None))
    # retranslateUi

