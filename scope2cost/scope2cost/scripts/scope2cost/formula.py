# Copyright 2026 Himanshu Kondlekar
# SPDX-License-Identifier: Apache-2.0
"""Safe arithmetic for derived quantities. No names, calls or attributes beyond the list below."""
import ast
import math
import operator

_OPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv}
_FUNCS = {"ceil": math.ceil, "max": max, "min": min}


def names(expr):
    """Variable names used by an expression."""
    tree = ast.parse(expr, mode="eval")
    return {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)} - set(_FUNCS)


def evaluate(expr, variables):
    def run(node):
        if isinstance(node, ast.Expression):
            return run(node.body)
        if isinstance(node, ast.Constant) and type(node.value) in (int, float):
            return node.value
        if isinstance(node, ast.Name):
            if node.id not in variables:
                raise ValueError(f"unknown value '{node.id}'")
            return variables[node.id]
        if isinstance(node, ast.BinOp) and type(node.op) in _OPS:
            return _OPS[type(node.op)](run(node.left), run(node.right))
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub):
            return -run(node.operand)
        if (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
                and node.func.id in _FUNCS and not node.keywords and node.args):
            return _FUNCS[node.func.id](*[run(a) for a in node.args])
        raise ValueError(f"not allowed in a formula: {ast.dump(node)[:60]}")

    try:
        value = float(run(ast.parse(expr, mode="eval")))
    except (ZeroDivisionError, SyntaxError, TypeError, OverflowError) as err:
        raise ValueError(f"cannot evaluate '{expr}': {err}") from err
    if not math.isfinite(value):
        raise ValueError(f"'{expr}' is not a finite number")
    return value
