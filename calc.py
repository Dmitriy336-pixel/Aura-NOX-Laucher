"""Безопасный калькулятор для команды «счёт»: разбирает выражение само, без eval.
Дополнительно: процентные выражения. Конвертация единиц живёт в converter.py (команда «конвертор»)."""
import ast
import operator
import re
from i18n import tr

OPS = {
    ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul,
    ast.Div: operator.truediv, ast.FloorDiv: operator.floordiv, ast.Mod: operator.mod,
    ast.Pow: operator.pow, ast.USub: operator.neg, ast.UAdd: operator.pos,
}


def _eval(node):
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
        return node.value
    if isinstance(node, ast.BinOp) and type(node.op) in OPS:
        left, right = _eval(node.left), _eval(node.right)
        if isinstance(node.op, ast.Pow) and abs(right) > 1000:
            raise ValueError(tr("слишком большая степень"))
        return OPS[type(node.op)](left, right)
    if isinstance(node, ast.UnaryOp) and type(node.op) in OPS:
        return OPS[type(node.op)](_eval(node.operand))
    raise ValueError(tr("можно только числа и + - * / // % ** и скобки"))


def calculate(text):
    """'2+2*3' -> '8'. Ошибки: ValueError, ZeroDivisionError, SyntaxError, OverflowError."""
    expr = text.replace(",", ".").replace("^", "**").replace("×", "*").replace("÷", "/")
    result = _eval(ast.parse(expr.strip(), mode="eval").body)
    if isinstance(result, float) and result.is_integer() and abs(result) < 1e15:
        result = int(result)
    return f"{result:.10g}" if isinstance(result, float) else str(result)


def fmt(val):
    """Красивый вывод числа: целое без точки, с 6 знаками иначе."""
    if isinstance(val, float) and val.is_integer() and abs(val) < 1e15:
        return str(int(val))
    return f"{val:.6g}"


# ── проценты ──────────────────────────────────────────────────────────────────
_PERCENT_RE = re.compile(
    r"^([+-]?\d[\d,.]*)\s*%\s+(?:от|of|від)\s+([+-]?\d[\d,.]*)$",
    re.IGNORECASE,
)
_PERCENT_WHAT_RE = re.compile(
    r"^([+-]?\d[\d,.]*)\s+(?:от|of|від)\s+([+-]?\d[\d,.]*)$",
    re.IGNORECASE,
)


def _num(s):
    return float(s.replace(" ", "").replace(",", "."))


def try_percent(text):
    """«30% от 200» -> '60'; «60 от 200» -> '30%'. Если текст не про проценты — None."""
    t = text.strip()
    m = _PERCENT_RE.match(t)
    if m:
        return fmt(_num(m.group(1)) / 100 * _num(m.group(2)))
    m = _PERCENT_WHAT_RE.match(t)
    if m:
        total = _num(m.group(2))
        if total == 0:
            return None
        return f"{fmt(_num(m.group(1)) / total * 100)}%"
    return None
