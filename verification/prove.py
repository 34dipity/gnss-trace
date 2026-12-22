"""Check the integer rules for fixes, maps, and clocks in a bounded container."""

import ast
import inspect
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

from gnss.nmea import page_count, page_size, valid_angle
from gnss.timing import (
    TAI_MINUS_GPS,
    WEEK_US,
    gps_elapsed,
    gps_offset,
    gps_week,
    into_week,
)
from gnss.viewport import WORLD, rank95, wrapped_delta

SOLVER = Path(sys.executable).parent / "z3"
OPERATORS = {
    ast.Add: "+",
    ast.Sub: "-",
    ast.Mult: "*",
    ast.FloorDiv: "div",
    ast.Mod: "mod",
    ast.Eq: "=",
    ast.LtE: "<=",
    ast.Lt: "<",
    ast.And: "and",
    ast.Or: "or",
}


def term(node: ast.expr, names: dict[str, str]) -> str:
    match node:
        case ast.Constant(value=value) if type(value) is int and value >= 0:
            return str(value)
        case ast.Name(id=name):
            return names[name]
        case ast.BinOp(left=x, op=op, right=y):
            right = term(y, names)
            if isinstance(op, ast.FloorDiv | ast.Mod) and (
                not right.isdecimal() or int(right) <= 0
            ):
                raise ValueError("Only positive constant divisors are supported")
            return f"({OPERATORS[type(op)]} {term(x, names)} {right})"
        case ast.BoolOp(op=join, values=values):
            parts = " ".join(term(item, names) for item in values)
            return f"({OPERATORS[type(join)]} {parts})"
        case ast.Compare(left=left, ops=ops, comparators=others):
            clauses = []
            for comparison, other in zip(ops, others, strict=True):
                symbol = OPERATORS[type(comparison)]
                clauses.append(f"({symbol} {term(left, names)} {term(other, names)})")
                left = other
            return f"(and {' '.join(clauses)})"
        case ast.Call(func=ast.Name(id=fn), args=[a, b], keywords=[]) if fn in {
            "min",
            "max",
        }:
            first, second = term(a, names), term(b, names)
            order = "<" if fn == "min" else ">"
            return f"(ite ({order} {first} {second}) {first} {second})"
        case _:
            raise ValueError(f"Unsupported production expression: {ast.dump(node)}")


def formula[**P](function: Callable[P, object], *symbols: str) -> str:
    tree = ast.parse(inspect.getsource(function))
    match tree.body:
        case [
            ast.FunctionDef(
                body=[ast.Return(value=ast.expr() as body)],
                decorator_list=[],
                args=args,
            )
        ]:
            names = dict(zip((arg.arg for arg in args.args), symbols, strict=True))
            names["WORLD"] = str(WORLD)
            names["TAI_MINUS_GPS"] = str(TAI_MINUS_GPS)
            names["WEEK_US"] = str(WEEK_US)
            return term(body, names)
        case _:
            raise ValueError(f"Expected one expression in {function.__name__}")


def prove(name: str, variables: str, domain: str, claim: str) -> None:
    declarations = "".join(f"(declare-const {x} Int)\n" for x in variables.split())
    query = f"""(set-option :timeout 5000)
{declarations}
(assert {domain})
(check-sat)
(assert (not {claim}))
(check-sat)
"""
    # The container installs the solver from a pinned wheel.
    result = subprocess.run(  # noqa: S603
        [SOLVER, "-in", "-smt2"],
        input=query,
        capture_output=True,
        text=True,
        timeout=15,
        check=True,
    )
    if result.stdout.split() != ["sat", "unsat"] or result.stderr:
        raise RuntimeError(f"{name}: {result.stdout} {result.stderr}\n{query}")
    sys.stdout.write(f"Proved {name}\n")


def main() -> None:
    first = formula(gps_elapsed, "utc", formula(gps_offset, "tai"))
    second = formula(gps_elapsed, "(+ utc dt)", formula(gps_offset, "(+ tai leap)"))
    prove(
        "GPS time relative to atomic time across a change in UTC offset",
        "utc tai dt leap",
        "(and (>= utc 0) (> dt 0) (<= (- 1) leap 1))",
        f"""
        (let ((a {first}) (b {second}))
          (and (= (+ a 19000000) (+ utc (* tai 1000000)))
               (= (- b a) (+ dt (* 1000000 leap)))
               (= (mod a 1000000) (mod utc 1000000))))""",
    )
    week = formula(gps_week, "us")
    remainder = formula(into_week, "us")
    prove(
        "unique full GPS week and fractional time of week",
        "us w r",
        "(>= us 0)",
        f"""
        (let ((q {week}) (t {remainder}) (span (* 7 24 60 60 1000000)))
          (and (>= q 0) (<= 0 t) (< t span) (= us (+ (* span q) t))
               (=> (and (<= 0 r) (< r span) (= us (+ (* span w) r)))
                   (and (= w q) (= r t)))))""",
    )
    index = formula(rank95, "n")
    prove(
        "nearest rank covering 95 percent",
        "n",
        "(> n 0)",
        f"""
        (let ((i {index}))
          (and (<= 0 i) (< i n)
               (< (* i 100) (* 95 n))
               (>= (* (+ i 1) 100) (* 95 n))))""",
    )
    delta = formula(wrapped_delta, "d")
    prove(
        "unique half-open world offset",
        "d",
        "true",
        f"""
        (let ((x {delta}))
          (and (<= (- {WORLD // 2}) x) (< x {WORLD // 2})
               (= (mod (- x d) {WORLD}) 0)))""",
    )
    angle = formula(valid_angle, "d", "m", "s", "bound")
    prove(
        "coordinate limits before floating-point conversion",
        "d m s bound",
        "(and (> s 0) (or (= bound 90) (= bound 180)))",
        f"""
        (let ((base (* 60 s)))
          (= {angle} (and (<= 0 m) (< m base)
                     (<= 0 (+ (* d base) m) (* bound base)))))""",
    )
    pages = formula(page_count, "n")
    size = formula(page_size, "n", "p")
    prove(
        "GSV page count including an empty sky",
        "n",
        "(<= 0 n 36)",
        f"""
        (let ((pages {pages}) (slots (ite (= n 0) 1 n)))
            (and (<= 1 pages 9) (< (* 4 (- pages 1)) slots)
                 (<= slots (* pages 4))))""",
    )
    prove(
        "GSV groups partition the reported satellites",
        "n p",
        f"(and (<= 0 n 36) (<= 1 p {pages}))",
        f"""
        (let ((before (* 4 (- p 1))) (size {size}))
            (and (<= 0 size 4) (<= before n)
                 (= (+ before size) (ite (= p {pages}) n (* 4 p)))))""",
    )


if __name__ == "__main__":
    main()
