"""Safe band-maths for configurable indices. Parses with `ast` and allows only arithmetic, band names,
numbers and a fixed set of numpy functions. No attribute access, no calls outside the allowlist."""

import ast
import operator
from functools import lru_cache

import numpy as np

_BINOPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv,
           ast.Pow: operator.pow}
_UNARY = {ast.USub: operator.neg, ast.UAdd: operator.pos}
_FUNCS = {"clip": np.clip, "sqrt": np.sqrt, "log10": np.log10, "log": np.log, "abs": np.abs, "exp": np.exp,
          "minimum": np.minimum, "maximum": np.maximum}


class ExpressionError(ValueError):
    pass


@lru_cache(maxsize=256)
def parse(expr: str) -> ast.Expression:
    try:
        tree = ast.parse(expr, mode="eval")
    except SyntaxError as e:
        raise ExpressionError(f"syntax error: {e.msg}") from e
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            if not isinstance(node.func, ast.Name) or node.func.id not in _FUNCS or node.keywords:
                raise ExpressionError(f"function not allowed: {ast.unparse(node.func)}")
        elif not isinstance(
            node, (ast.Expression, ast.BinOp, ast.UnaryOp, ast.Name, ast.Constant, ast.Load, *_BINOPS, *_UNARY)
        ):
            raise ExpressionError(f"not allowed in an index expression: {type(node).__name__}")
        if isinstance(node, ast.Constant) and not isinstance(node.value, int | float):
            raise ExpressionError("only numeric constants are allowed")
    return tree


def bands_used(expr: str) -> set[str]:
    return {
        n.id for n in ast.walk(parse(expr)) if isinstance(n, ast.Name) and n.id not in _FUNCS
    }


def evaluate(expr: str, bands: dict[str, np.ndarray]) -> np.ndarray:
    tree = parse(expr)

    def ev(node):
        match node:
            case ast.Expression(body=b):
                return ev(b)
            case ast.Constant(value=v):
                return v
            case ast.Name(id=name):
                if name not in bands:
                    raise ExpressionError(f"unknown band '{name}'")
                return bands[name]
            case ast.BinOp(left=lft, op=op, right=r):
                return _BINOPS[type(op)](ev(lft), ev(r))
            case ast.UnaryOp(op=op, operand=x):
                return _UNARY[type(op)](ev(x))
            case ast.Call(func=ast.Name(id=fn), args=args):
                return _FUNCS[fn](*[ev(a) for a in args])
        raise ExpressionError(f"unsupported node {type(node).__name__}")

    with np.errstate(divide="ignore", invalid="ignore"):
        out = ev(tree)
    return np.asarray(out, dtype="float32")


def validate(expr: str, available_bands: set[str]) -> list[str]:
    try:
        missing = bands_used(expr) - available_bands
    except ExpressionError as e:
        return [str(e)]
    return [f"band '{b}' not in collection (available: {sorted(available_bands)})" for b in sorted(missing)]
