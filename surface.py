"""Стили поверхностей кнопок и плиток: плоский, выпуклый, вдавленный и объёмный (3D).
Один и тот же вид получают QSS-кнопки настроек (style_css), плитки, кнопки панели и предпросмотр редактора (paint).
Сила эффекта depth: 0..100 (50 — обычная, 100 — вдвое резче)."""
from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QBrush, QColor, QLinearGradient, QPen

STYLES = ("flat", "raised", "inset", "bevel")
DEFAULT_STYLE, DEFAULT_DEPTH = "flat", 50
FLIP = {"raised": "inset", "inset": "raised"}   # нажатая выпуклая кнопка выглядит вдавленной и наоборот


def _mix(color, target, t):
    a, b = QColor(color), QColor(target)
    t = max(0.0, min(1.0, t))
    return QColor(round(a.red() + (b.red() - a.red()) * t), round(a.green() + (b.green() - a.green()) * t),
                  round(a.blue() + (b.blue() - a.blue()) * t))


def _tones(color, depth):
    """(светлее, темнее, светлая кромка, тёмная кромка) для цвета при данной силе эффекта."""
    k = max(0.0, min(100.0, depth)) / 50.0
    return (_mix(color, "#ffffff", 0.16 * k), _mix(color, "#000000", 0.16 * k),
            _mix(color, "#ffffff", min(0.6, 0.38 * k)), _mix(color, "#000000", min(0.6, 0.38 * k)))


def style_css(color, style, depth, pressed=False):
    """Фрагмент QSS (фон и кромки) кнопки заданного цвета. Для плоского: просто цвет."""
    if style not in STYLES or style == "flat":
        return f"background-color: {color};"
    hi, lo, edge_light, edge_dark = (c.name() for c in _tones(color, depth))
    if pressed and style == "bevel":
        edge_light, edge_dark = edge_dark, edge_light
    style = FLIP.get(style, style) if pressed else style

    def grad(a, b):
        return f"qlineargradient(x1:0,y1:0,x2:0,y2:1,stop:0 {a},stop:1 {b})"

    if style == "raised":
        return (f"background-color: {grad(hi, lo)}; border: 1px solid {edge_dark}; border-top-color: {edge_light};")
    if style == "inset":
        return (f"background-color: {grad(lo, hi)}; border: 1px solid {edge_dark}; border-bottom-color: {edge_light};")
    soft_hi = _mix(color, "#ffffff", 0.06 * max(0.0, min(100.0, depth)) / 50.0).name()
    soft_lo = _mix(color, "#000000", 0.06 * max(0.0, min(100.0, depth)) / 50.0).name()
    return (f"background-color: {grad(soft_hi, soft_lo)}; border: 2px solid {edge_dark}; border-top-color: {edge_light}; "
            f"border-left-color: {edge_light}; border-bottom-color: {edge_dark}; border-right-color: {edge_dark};")


def paint(p, rect, color, radius, style, depth, pressed=False):
    """Рисует кнопку или плитку цветом color (QColor или строка) выбранным стилем внутри rect."""
    rect = QRectF(rect)
    color = QColor(color)
    p.setPen(Qt.PenStyle.NoPen)
    if style not in STYLES or style == "flat":
        p.setBrush(color)
        p.drawRoundedRect(rect, radius, radius)
        return
    hi, lo, edge_light, edge_dark = _tones(color, depth)
    if pressed and style == "bevel":
        edge_light, edge_dark = edge_dark, edge_light
    kind = FLIP.get(style, style) if pressed else style
    vertical = QLinearGradient(rect.topLeft(), rect.bottomLeft())
    k = max(0.0, min(100.0, depth)) / 50.0
    if kind == "bevel":
        vertical.setColorAt(0, _mix(color, "#ffffff", 0.06 * k))
        vertical.setColorAt(1, _mix(color, "#000000", 0.06 * k))
    elif kind == "raised":
        vertical.setColorAt(0, hi)
        vertical.setColorAt(1, lo)
    else:
        vertical.setColorAt(0, lo)
        vertical.setColorAt(1, hi)
    p.setBrush(QBrush(vertical))
    p.drawRoundedRect(rect, radius, radius)
    if kind == "inset":      # внутренняя тень у верхней кромки: кнопка «продавлена»
        shade = QLinearGradient(rect.topLeft(), rect.bottomLeft())
        dark = QColor(0, 0, 0)
        dark.setAlphaF(min(0.5, 0.22 * k))
        shade.setColorAt(0, dark)
        dark.setAlphaF(0)
        shade.setColorAt(0.35, dark)
        p.setBrush(QBrush(shade))
        p.drawRoundedRect(rect, radius, radius)
    width = 2.4 if kind == "bevel" else 1.2
    if kind == "bevel":
        edge = QLinearGradient(rect.topLeft(), rect.bottomRight())
        edge.setColorAt(0.0, edge_light)
        edge.setColorAt(0.5, edge_light)
        edge.setColorAt(0.5001, edge_dark)
        edge.setColorAt(1.0, edge_dark)
    else:
        edge = QLinearGradient(rect.topLeft(), rect.bottomLeft())
        top, bottom = (edge_light, edge_dark) if kind == "raised" else (edge_dark, edge_light)
        edge.setColorAt(0, top)
        edge.setColorAt(1, bottom)
    half = width / 2
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.setPen(QPen(QBrush(edge), width))
    p.drawRoundedRect(rect.adjusted(half, half, -half, -half), max(0.0, radius - half), max(0.0, radius - half))
