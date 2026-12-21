"""Independent, test-only evaluator for SheetForge's emitted formula language.

Read the exported XML, discard every formula cache, then calculate with exact
rational division. Only the functions and single-column references used by
our own writer are accepted. This makes a broken formula observable on machines
without Office. It cannot certify Excel compatibility or emulate its rounding.
"""

import math
import operator
import re
from fractions import Fraction
from xml.etree import ElementTree as ET
from zipfile import ZipFile

_NS = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
_TOKENS = re.compile(
    r'"(?:[^"]|"")*"|(?:(?:Run|Trace|Source|Details|Calc)!)?[A-Z]+\d+(?::[A-Z]+\d+)?|'
    r"[A-Z]+|\d+|<=|>=|<>|."
)
_RANK = {
    "=": 1,
    "<>": 1,
    "<": 1,
    ">": 1,
    "<=": 1,
    ">=": 1,
    "&": 2,
    "+": 3,
    "-": 3,
    "*": 4,
    "/": 4,
    "^": 5,
}
_BINARY = {
    "=": operator.eq,
    "<>": operator.ne,
    "<": operator.lt,
    ">": operator.gt,
    "<=": operator.le,
    ">=": operator.ge,
    "+": operator.add,
    "-": operator.sub,
    "*": operator.mul,
    "/": Fraction,
    "^": operator.pow,
    "&": lambda a, b: str(a) + str(b),
}


def _decode_excel(text):
    # Decode once: _x005F_x0041_ represents the seven literal characters _x0041_.
    return re.sub(r"_x([0-9A-Fa-f]{4})_", lambda m: chr(int(m[1], 16)), text)


def parse(body):
    """Precedence climbing over the small, closed formula vocabulary."""
    body = re.sub(r'("(?:[^"]|"")*")|\$|_xlfn\.', lambda m: m[1] or "", body)
    tokens = _TOKENS.findall(body) + [None]
    pos = 0

    def take(expected=None):
        nonlocal pos
        token = tokens[pos]
        pos += 1
        if token is None or (expected is not None and token != expected):
            raise AssertionError(f"Expected {expected!r} in {body!r}, found {token!r}")
        return token

    def expression(minimum=1):
        word = take()
        if word == "(":
            left = expression()
            take(")")
        elif word == "-":
            left = ("NEG", expression(5))
        elif word[0] == '"':
            left = _decode_excel(word[1:-1].replace('""', '"'))
        elif word.isdecimal():
            left = int(word)
        elif word in ("TRUE", "FALSE"):
            if tokens[pos] == "(":
                take("(")
                take(")")
            left = word == "TRUE"
        elif word[-1].isdigit():
            tab, _, address = word.rpartition("!")
            left = ("REF", tab, address)
        else:
            take("(")
            args = [expression()]
            while tokens[pos] == ",":
                take(",")
                args.append(expression())
            take(")")
            left = (word, *args)
        while _RANK.get(tokens[pos], 0) >= minimum:
            op = take()
            left = (op, left, expression(_RANK[op] + 1))
        return left

    result = expression()
    if tokens[pos] is not None:
        raise AssertionError(f"Unexpected token in formula {body}")
    return result


class Probe:
    def __init__(self, path):
        self.formulas = {}
        self.constants = {}
        with ZipFile(path) as book:
            strings = [
                _decode_excel("".join(s.itertext()))
                for s in ET.fromstring(book.read("xl/sharedStrings.xml"))
            ]
            tabs = ET.fromstring(book.read("xl/workbook.xml")).iter(_NS + "sheet")
            for i, name in enumerate((t.get("name") for t in tabs), 1):
                root = ET.fromstring(book.read(f"xl/worksheets/sheet{i}.xml"))
                for cell in root.iter(_NS + "c"):
                    key = (name, cell.get("r"))
                    formula = cell.findtext(_NS + "f")
                    raw = cell.findtext(_NS + "v")
                    if formula is not None:
                        self.formulas[key] = parse(formula)
                    elif raw is not None:
                        self.constants[key] = (
                            strings[int(raw)]
                            if cell.get("t") == "s"
                            else raw == "1"
                            if cell.get("t") == "b"
                            else int(raw)
                        )

    def calculate(self, edits):
        self.values = dict(self.constants)
        self.values.update({("Run", addr): value for addr, value in edits.items()})
        self.pending = set()
        # Evaluation begins on the first trace row so long runs use constant
        # stack depth. Later summaries resolve the already calculated rows.
        for tab in ("Trace", "Calc", "Details", "Run", "Source"):
            for key in self.formulas:
                if key[0] == tab:
                    self.get(*key)

    def get(self, tab, cell):
        key = tab, cell
        if key in self.pending:
            raise AssertionError(f"Cycle at {key}")
        if key not in self.values and key in self.formulas:
            self.pending.add(key)
            try:
                self.values[key] = self._evaluate(tab, self.formulas[key])
            except (TypeError, ArithmeticError, ValueError) as exc:
                raise AssertionError(f"Invalid calculation at {key}: {self.formulas[key]}") from exc
            finally:
                self.pending.remove(key)
        return self.values.get(key)

    def _evaluate(self, tab, item):
        if type(item) is not tuple:
            return item
        name, *children = item
        if name == "REF":
            sheet, cell = children
            return self.get(sheet or tab, cell)
        if name == "IF":
            choose = 1 if self._evaluate(tab, children[0]) else 2
            return self._evaluate(tab, children[choose])
        if name == "IFERROR":
            try:
                return self._evaluate(tab, children[0])
            except (TypeError, ValueError, ArithmeticError):
                return self._evaluate(tab, children[1])
        if name == "CHOOSE":
            index = self._evaluate(tab, children[0])
            if not 1 <= index < len(children):
                raise AssertionError("Invalid CHOOSE index")
            return self._evaluate(tab, children[index])
        if name in ("INDEX", "COUNTIF"):
            (_, sheet, area), arg = children
            match = re.fullmatch(r"([A-Z]+)(\d+):\1(\d+)", area)
            if not match:
                raise AssertionError(f"Unsupported range {area}")
            col, first, last = match.groups()
            first, last = int(first), int(last)
            value = self._evaluate(tab, arg)
            if name == "INDEX":
                if type(value) is not int or not 1 <= value <= last - first + 1:
                    raise AssertionError(f"Unsafe INDEX position {value} for {area}")
                return self.get(sheet or tab, f"{col}{first + value - 1}")
            return sum(
                self.get(sheet or tab, f"{col}{row}") == value for row in range(first, last + 1)
            )

        args = [self._evaluate(tab, child) for child in children]
        if name in _BINARY:
            return _BINARY[name](*args)
        if name == "NEG":
            return -args[0]
        if name == "ISNUMBER":
            return type(args[0]) in (int, float, Fraction)
        if name == "ISBLANK":
            return args[0] is None
        if name == "ISLOGICAL":
            return type(args[0]) is bool
        if name == "ISTEXT":
            return type(args[0]) is str
        if name == "EXACT":
            return args[0] == args[1]
        if name == "UNICHAR":
            return chr(args[0])
        if name == "UNICODE":
            return ord(args[0][0])
        if name == "MID":
            return args[0][args[1] - 1 : args[1] - 1 + args[2]]
        if name in ("BITAND", "BITOR", "BITXOR", "MOD"):
            return {
                "BITAND": operator.and_,
                "BITOR": operator.or_,
                "BITXOR": operator.xor,
                "MOD": operator.mod,
            }[name](*args)
        if name == "MAX":
            return max(x for x in args if isinstance(x, (int, float, Fraction)))
        if name == "MIN":
            return min(x for x in args if isinstance(x, (int, float, Fraction)))
        if name == "AND":
            return all(args)
        if name == "OR":
            return any(args)
        if name == "NOT":
            return not args[0]
        if name == "ABS":
            return abs(args[0])
        if name == "INT":
            return math.floor(args[0])
        if name == "LEN":
            return len(args[0]) if args[0] is not None else 0
        if name == "LEFT":
            return args[0][: args[1]]
        raise AssertionError(f"Unrecognized function {name}")
