"""Guard expressions: a safe subset of Python's expression syntax over contexts, variables and parameters.

`role == 'admin' and cart > 0`, `state in ['empty', 'error']`, `not locked`, `cart + 1`.
Nothing is called and nothing is imported: only names, literals, lists, comparisons, and/or/not and + - on numbers.
"""
from __future__ import annotations

import ast
from typing import Any, Mapping


class ExprError(ValueError):
    """The expression is not in the allowed subset."""


class Unknown(LookupError):
    """A name the expression needs is not in the environment (so its value cannot be decided yet)."""

    def __init__(self, name: str):
        super().__init__(name)
        self.name = name


_COMPARE = {
    ast.Eq: lambda a, b: a == b,
    ast.NotEq: lambda a, b: a != b,
    ast.Lt: lambda a, b: a < b,
    ast.LtE: lambda a, b: a <= b,
    ast.Gt: lambda a, b: a > b,
    ast.GtE: lambda a, b: a >= b,
    ast.In: lambda a, b: a in b,
    ast.NotIn: lambda a, b: a not in b,
}
_NAMED = {"true": True, "false": False, "null": None, "True": True, "False": False, "None": None}


class Expr:
    """A parsed guard. `eval(env)` raises Unknown for a name missing from env; `names` lists what it reads."""

    def __init__(self, source: str):
        self.source = str(source)
        try:
            tree = ast.parse(self.source.strip(), mode="eval")
        except SyntaxError as e:
            raise ExprError(f"{self.source!r}: {e.msg}") from None
        self._body = tree.body
        self.names: frozenset[str] = frozenset(self._check(self._body))

    def _check(self, node) -> set[str]:
        names: set[str] = set()
        for n in ast.walk(node):
            if isinstance(n, ast.Name):
                if n.id not in _NAMED:
                    names.add(n.id)
            elif isinstance(n, ast.Constant):
                if not isinstance(n.value, (str, int, float, bool, type(None))):
                    raise ExprError(f"{self.source!r}: unsupported literal {n.value!r}")
            elif isinstance(n, ast.Compare):
                for op in n.ops:
                    if type(op) not in _COMPARE:
                        raise ExprError(f"{self.source!r}: unsupported comparison {type(op).__name__}")
            elif isinstance(n, ast.BinOp):
                if not isinstance(n.op, (ast.Add, ast.Sub)):
                    raise ExprError(f"{self.source!r}: only + and - are supported")
            elif isinstance(n, ast.UnaryOp):
                if not isinstance(n.op, (ast.Not, ast.USub)):
                    raise ExprError(f"{self.source!r}: unsupported operator {type(n.op).__name__}")
            elif not isinstance(n, (ast.BoolOp, ast.And, ast.Or, ast.Not, ast.USub, ast.Add, ast.Sub, ast.List,
                                    ast.Tuple, ast.Load, ast.cmpop)):
                raise ExprError(f"{self.source!r}: {type(n).__name__} is not allowed in a guard")
        return names

    def eval(self, env: Mapping[str, Any]) -> Any:
        return self._eval(self._body, env)

    def holds(self, env: Mapping[str, Any], unknown: bool = True) -> bool:
        """The guard as a boolean; `unknown` is the answer when a name it needs is missing (optimistic by default)."""
        try:
            return bool(self.eval(env))
        except Unknown:
            return unknown

    def _eval(self, n, env):
        if isinstance(n, ast.Constant):
            return n.value
        if isinstance(n, ast.Name):
            if n.id in env:
                return env[n.id]
            if n.id in _NAMED:
                return _NAMED[n.id]
            raise Unknown(n.id)
        if isinstance(n, (ast.List, ast.Tuple)):
            return [self._eval(e, env) for e in n.elts]
        if isinstance(n, ast.UnaryOp):
            v = self._eval(n.operand, env)
            return (not v) if isinstance(n.op, ast.Not) else -v
        if isinstance(n, ast.BinOp):
            a, b = self._eval(n.left, env), self._eval(n.right, env)
            return a + b if isinstance(n.op, ast.Add) else a - b
        if isinstance(n, ast.BoolOp):
            # Three-valued: `false and <unknown>` is false, `true or <unknown>` is true.
            want = isinstance(n.op, ast.Or)
            pending = None
            for v in n.values:
                try:
                    if bool(self._eval(v, env)) == want:
                        return want
                except Unknown as u:
                    pending = u
            if pending:
                raise pending
            return not want
        if isinstance(n, ast.Compare):
            left = self._eval(n.left, env)
            for op, right in zip(n.ops, n.comparators):
                r = self._eval(right, env)
                if not _COMPARE[type(op)](left, r):
                    return False
                left = r
            return True
        raise ExprError(f"{self.source!r}: cannot evaluate {type(n).__name__}")

    def __repr__(self):
        return f"Expr({self.source!r})"

    def __eq__(self, other):
        return isinstance(other, Expr) and other.source == self.source

    def __hash__(self):
        return hash(self.source)


def parse(source) -> "Expr | None":
    """None stays None (no guard); anything else is parsed. Booleans and numbers are accepted as written in YAML."""
    if source is None:
        return None
    if isinstance(source, Expr):
        return source
    if isinstance(source, bool):
        return Expr("true" if source else "false")
    return Expr(str(source))
