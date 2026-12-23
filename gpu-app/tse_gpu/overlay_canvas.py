"""Transparent Qt vector layer above the GPU image, with unit-square hit testing."""
from dataclasses import dataclass
import math

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QWidget

from .overlay_controls import guides, drag_changes, constrain_changes


@dataclass
class Drag:
    node: object
    key: str
    start: tuple
    moved: bool = False


class OverlayCanvas(QWidget):
    edited = Signal(object)
    COLORS = ('#55dcff','#ffca65','#db91ff','#8ef0a1','#ff8a9b')

    def __init__(self, parent):
        super().__init__(parent)
        self.setAttribute(Qt.WA_NoSystemBackground)
        self.setAutoFillBackground(False)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.StrongFocus)
        self.image_rect = QRectF()
        self.node = None
        self.side = 'after'
        self.items = ()
        self._drag = None
        self._hover = None
        self.setAccessibleName('Image transform control handles')
        self.setToolTip('Drag a colored line or handle. Escape cancels the current drag.')

    def set_scene(self, node, side, enabled=True, cancel=False):
        if cancel or type(node) is not type(self.node) or side != self.side or not enabled:
            self._drag = None
            self._hover = None
            self.unsetCursor()
        self.node, self.side = node, side
        self.items = guides(node,side) if enabled else ()
        self.setAttribute(Qt.WA_TransparentForMouseEvents, not bool(self.items))
        self.update()

    def set_image_rect(self, rect):
        if rect != self.image_rect:
            self.image_rect = rect
            self.update()

    def to_widget(self, point):
        return QPointF(self.image_rect.left()+point[0]*self.image_rect.width(),
                       self.image_rect.top()+point[1]*self.image_rect.height())

    def to_unit(self, point):
        return ((point.x()-self.image_rect.left())/self.image_rect.width(),
                (point.y()-self.image_rect.top())/self.image_rect.height())

    def hit_test(self, point):
        if self.image_rect.isEmpty():
            return None
        hits = []
        for item in self.items:
            if not item.draggable:
                continue
            points = [self.to_widget(p) for p in item.points]
            if item.handle:
                distance = math.hypot(point.x()-points[0].x(),point.y()-points[0].y())
            else:
                distance = float('inf')
                for a,b in zip(points,points[1:]):
                    dx,dy = b.x()-a.x(),b.y()-a.y()
                    t = min(1,max(0,((point.x()-a.x())*dx+(point.y()-a.y())*dy)/(dx*dx+dy*dy))) if dx or dy else 0
                    distance = min(distance,math.hypot(point.x()-a.x()-t*dx,point.y()-a.y()-t*dy))
            if distance <= 9:
                hits.append((not item.handle,distance,item))
        return min(hits,key=lambda hit:hit[:2])[2] if hits else None

    def paintEvent(self, event):
        if not self.items or self.image_rect.isEmpty():
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setClipRect(self.image_rect.adjusted(-1,-1,1,1))
        colors = {key:self.COLORS[i % len(self.COLORS)]
                  for i,key in enumerate(dict.fromkeys(item.key for item in self.items))}
        for item in self.items:
            if item.handle:
                continue
            path = QPainterPath(self.to_widget(item.points[0]))
            for position in item.points[1:]:
                path.lineTo(self.to_widget(position))
            painter.setPen(QPen(QColor(0,0,0,190),4))
            painter.drawPath(path)
            color = QColor(colors[item.key])
            if not item.draggable:
                color.setAlpha(125)
            painter.setPen(QPen(color,2 if self._hover and item.key == self._hover.key else 1.3,
                                Qt.SolidLine if item.draggable else Qt.DashLine))
            painter.drawPath(path)
        painter.setClipping(False)
        for item in self.items:
            point = self.to_widget(item.points[0])
            color = QColor(colors[item.key])
            if item.handle:
                painter.setBrush(color)
                painter.setPen(QPen(QColor('#10151c'),2))
                painter.drawEllipse(point,5,5)
            if item.label:
                # Keep labels within the visible square, including edge handles.
                metrics = painter.fontMetrics()
                width = metrics.horizontalAdvance(item.label)+8
                height = metrics.height()+4
                x = max(self.image_rect.left(),min(point.x()+7,self.image_rect.right()-width))
                y = max(self.image_rect.top(),min(point.y()+7,self.image_rect.bottom()-height))
                rect = QRectF(x,y,width,height)
                painter.setPen(Qt.NoPen)
                painter.setBrush(QColor(12,17,24,200))
                painter.drawRoundedRect(rect,3,3)
                painter.setPen(color)
                painter.drawText(rect,Qt.AlignCenter,item.label)
        painter.end()

    def mousePressEvent(self, event):
        hit = self.hit_test(event.position()) if event.button() == Qt.LeftButton else None
        if hit:
            self._drag = Drag(self.node,hit.key,self.to_unit(event.position()))
            self.setFocus(Qt.MouseFocusReason)
            self.setCursor(Qt.ClosedHandCursor)
            event.accept()
        else:
            event.ignore()

    def move_drag(self, position):
        unit = self.to_unit(position)
        changes = drag_changes(self._drag.node,self._drag.key,self.side,self._drag.start,unit)
        if math.dist(unit,self._drag.start) < 1e-9:
            if self._drag.moved:
                self.edited.emit({name:getattr(self._drag.node,name) for name in changes})
            return  # Clicking near a guide must not nudge its value.
        self._drag.moved = True
        changes = constrain_changes(self._drag.node,changes)
        if changes:
            self.edited.emit(changes)

    def mouseMoveEvent(self, event):
        if self._drag:
            self.move_drag(event.position())
        else:
            self._hover = self.hit_test(event.position())
            self.setCursor(Qt.OpenHandCursor if self._hover else Qt.ArrowCursor)
            self.update()
        event.accept()

    def mouseReleaseEvent(self, event):
        if self._drag and event.button() == Qt.LeftButton:
            self.move_drag(event.position())
            self._drag = None
            self.setCursor(Qt.OpenHandCursor)
            event.accept()
        else:
            event.ignore()

    def keyPressEvent(self, event):
        if event.key() == Qt.Key_Escape and self._drag:
            drag = self._drag
            changes = drag_changes(drag.node,drag.key,self.side,drag.start,drag.start)
            self._drag = None
            self.edited.emit({name:getattr(drag.node,name) for name in changes})
            self.unsetCursor()
            event.accept()
        else:
            super().keyPressEvent(event)
