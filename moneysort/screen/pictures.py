"""The pictures QML shows."""
from PySide6.QtGui import QImage
from PySide6.QtQuick import QQuickImageProvider


class Pictures(QQuickImageProvider):
    """Hands the latest camera picture to QML."""

    def __init__(self):
        super().__init__(QQuickImageProvider.ImageType.Image)
        self.image = QImage()

    def requestImage(self, _id, size, _wanted):
        size.setWidth(self.image.width())
        size.setHeight(self.image.height())
        return self.image
