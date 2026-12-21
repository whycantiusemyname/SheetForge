"""Turn a typed worksheet region into the same IR used by the Python front end."""

from math import prod
from pathlib import Path

from ..ir import ForgeError
from .builder import Builder, Ref, literal
from .codec import load_json, parse_type
from .formulas import MAX_CELLS, a1, address, area, parse
from .model import BOOL, INT, Module, Port, Return, array
from .verify import MAX_ARGUMENTS, MAX_PORTS, verify

OPS = {
    "+": "add",
    "-": "sub",
    "*": "mul",
    "MOD": "mod",
    "ABS": "abs",
    "neg": "neg",
    "=": "eq",
    "<>": "ne",
    ">": "gt",
    ">=": "ge",
    "<": "lt",
    "<=": "le",
}
COMPARE = {"=", "<>", ">", ">=", "<", "<="}


def _bindings(spec):
    if type(spec) is not dict or len(spec) > MAX_PORTS:
        raise ForgeError("Use an object mapping names to [range, type] pairs.")
    total = 0
    for name, pair in spec.items():
        if (
            type(name) is not str
            or not name.isidentifier()
            or type(pair) is not list
            or len(pair) != 2
        ):
            raise ForgeError("Provide each named region as [range, type].")
        region = area(pair[0])
        t = parse_type(pair[1])
        shape = (region.height, region.width)
        valid = [shape]
        if 1 in shape:
            valid.append((prod(shape),))
        if prod(shape) == 1:
            valid.append(())
        if t.shape not in valid or t.element not in (INT, BOOL):
            raise ForgeError(f"{name} must match {pair[0]} with Int or Bool elements.")
        total += len(region.cells)
        if total > MAX_CELLS:
            raise ForgeError("Too many mapped cells.")
        yield Port(name, t), region


class _Region:
    def __init__(self, spec, cells):
        self.sheet = spec["sheet"]
        inputs = list(_bindings(spec["inputs"]))
        self.outputs = list(_bindings(spec["outputs"]))
        self.g = Builder(spec["name"], (p for p, _ in inputs), self.sheet)
        self.sources = {}
        self.ranges = {}
        for p, region in inputs:
            ref = Ref(p.name, p.type)
            self.ranges[region] = ref
            for i, cell in enumerate(region.cells):
                if cell in self.sources:
                    raise ForgeError(f"Overlapping input cell {cell}.")
                coords = divmod(i, region.width) if len(p.type.shape) == 2 else (i,)
                self.sources[cell] = (ref, coords)
        if type(cells) is not dict or len(cells) > MAX_CELLS:
            raise ForgeError(f"Supply at most {MAX_CELLS} worksheet cells.")
        self.cells = {}
        for label, value in cells.items():
            key = a1(*address(label))
            if key in self.cells or key in self.sources:
                raise ForgeError(f"Duplicate definition for {key}.")
            self.cells[key] = value
        self.memo = {}
        self.active = set()
        self.depths = []
        self.visits = 0

    def cell(self, name):
        pos = f"{self.sheet}!{name}"
        if name in self.active:
            raise ForgeError(f"Circular formula reference at {pos}.")
        if len(self.depths) >= 64:
            raise ForgeError(f"Cell dependency depth exceeded at {pos}.")
        if name not in self.memo:
            self.active.add(name)
            self.depths.append(1)
            try:
                value = self.resolve(name, pos)
                self.memo[name] = value, self.depths[-1]
            finally:
                self.depths.pop()
                self.active.remove(name)
        # A cached dependency still contributes its entire longest path.
        value, depth = self.memo[name]
        if len(self.depths) + depth > 64:
            raise ForgeError(f"Cell dependency depth exceeded at {pos}.")
        if self.depths:
            self.depths[-1] = max(self.depths[-1], 1 + depth)
        return value

    def resolve(self, name, pos):
        if name in self.sources:
            value, indices = self.sources[name]
            if value.type.shape:
                value = self.g.emit(pos, "get", value.type.element, value, *map(literal, indices))
        elif name in self.cells:
            raw = self.cells[name]
            try:
                if raw is None:
                    raise ForgeError(
                        "Unsupported value or formula range. Use ordinary scalar cells."
                    )
                value = self.expression(parse(raw), pos) if type(raw) is str else literal(raw)
            except ForgeError as exc:
                raise ForgeError(f"{pos} {exc}") from exc
        else:
            raise ForgeError(f"Blank or undeclared cell {pos}. Map it as a typed input.")
        return value

    def branch(self, node, pos):
        # A value evaluated in an IF arm does not dominate the other arm or join.
        parent = self.memo
        self.memo = parent.copy()
        try:
            return self.expression(node, pos)
        finally:
            self.memo = parent

    def lookup(self, args, pos):
        if len(args) not in (2, 3) or args[0].op != "region":
            raise ForgeError("Use INDEX(input_range, row[, column]).")
        region = args[0].args[0]
        ref = self.ranges.get(region)
        if not ref or not ref.type.shape:
            raise ForgeError("INDEX needs an entire declared vector or matrix input.")
        indices = [self.expression(n, pos) for n in args[1:]]
        if len(indices) == 1:
            if len(ref.type.shape) != 1:
                raise ForgeError("Supply both row and column for a matrix.")
        elif len(ref.type.shape) == 1:
            # Restore the worksheet axes so get checks the singleton coordinate
            # too, including when it depends on an editable input.
            shape = array(ref.type.element, region.height, region.width)
            ref = self.g.emit(pos, "reshape", shape, ref)
        coords = [self.g.emit(pos, "sub", INT, v, literal(1)) for v in indices]
        return self.g.emit(pos, "get", ref.type.element, ref, *coords)

    def sumproduct(self, args, pos):
        if len(args) != 2 or any(arg.op != "region" for arg in args):
            raise ForgeError("Use SUMPRODUCT with two explicit integer ranges.")
        a, b = (arg.args[0] for arg in args)
        if (a.height, a.width) != (b.height, b.width):
            raise ForgeError("SUMPRODUCT ranges must have the same shape.")
        # Excel reports faults in argument order, then in row-major order
        # within each range. Interleaving reads can hide the first error.
        left = [self.cell(x) for x in a.cells]
        right = [self.cell(y) for y in b.cells]
        total = literal(0)
        for x, y in zip(left, right, strict=True):
            product = self.g.emit(pos, "mul", INT, x, y)
            total = self.g.emit(pos, "add", INT, total, product)
        return total

    def expression(self, node, pos):
        self.visits += 1
        if self.visits > 32768:
            raise ForgeError("Formula expansion exceeds the adapter budget.")
        op, args = node.op, node.args
        if op == "value":
            return literal(args[0])
        if op == "region":
            if len(args[0].cells) != 1:
                raise ForgeError("Use a range inside an aggregate or INDEX.")
            return self.cell(args[0].cells[0])
        if op == "IF" and len(args) == 3:
            test = self.expression(args[0], pos)
            return self.g.choose(
                pos, test, lambda: self.branch(args[1], pos), lambda: self.branch(args[2], pos)
            )
        if op == "INDEX":
            return self.lookup(args, pos)
        if op == "SUMPRODUCT":
            return self.sumproduct(args, pos)
        if op == "NOT" and len(args) == 1:
            return self.g.emit(pos, "not", BOOL, self.expression(args[0], pos))
        if op == "INT" and len(args) == 1 and args[0].op == "/":
            values = [self.expression(n, pos) for n in args[0].args]
            return self.g.emit(pos, "fdiv", INT, *values)
        if op in ("SUM", "MIN", "MAX", "AND", "OR"):
            # Unlike Python and/or, Excel logical aggregates evaluate every input.
            dtype = BOOL if op in ("AND", "OR") else INT
            items = []
            for child in args:
                if child.op == "region":
                    items.extend(self.cell(cell) for cell in child.args[0].cells)
                else:
                    items.append(self.expression(child, pos))
                if len(items) > MAX_CELLS:
                    raise ForgeError("Aggregate too large.")
            if any(v.type != dtype for v in items):
                raise ForgeError(f"{op} needs {dtype} arguments without coercion.")
            result = items[0]
            for v in items[1:]:
                result = self.g.emit(pos, "add" if op == "SUM" else op.lower(), dtype, result, v)
            return result
        if op in OPS or op == "positive":
            values = [self.expression(n, pos) for n in args]
            if op == "positive":
                if values[0].type != INT:
                    raise ForgeError("Unary plus needs an integer.")
                return values[0]
            return self.g.emit(pos, OPS[op], BOOL if op in COMPARE else INT, *values)
        raise ForgeError(
            f"Unsupported formula or argument count {op!r}. Use INT(a/b) for floor division."
        )

    def compile(self):
        results = []
        for p, region in self.outputs:
            if len(region.cells) > MAX_ARGUMENTS:
                raise ForgeError("Split large outputs into regions of at most 256 cells.")
            cells = [self.cell(n) for n in region.cells]
            if any(c.type != p.type.element for c in cells):
                raise ForgeError(f"Result region {p.name} has an incompatible cell type.")
            result = (
                self.g.emit(f"{self.sheet}!{region.cells[0]}", "pack", p.type, *cells)
                if p.type.shape
                else cells[0]
            )
            results.append(result.arg)
        self.g.end(Return(tuple(results)))
        fn = self.g.finish(p for p, _ in self.outputs)
        mod = Module(fn.name, (fn,))
        verify(mod)
        return mod


def compile_sheet(spec: dict, *, cells: dict | None = None) -> Module:
    required = {"sheet", "name", "inputs", "outputs"}
    if (
        type(spec) is not dict
        or not required <= spec.keys() <= required | {"cells"}
        or type(spec["sheet"]) is not str
        or not 1 <= len(spec["sheet"]) <= 31
        or not spec["sheet"].isprintable()
        or type(spec["name"]) is not str
    ):
        raise ForgeError("Provide sheet, name, inputs, outputs and optional cells.")
    try:
        return _Region(spec, spec.get("cells", {}) if cells is None else cells).compile()
    except RecursionError as exc:
        raise ForgeError("Worksheet expression dependency nesting is too deep.") from exc


def load_sheet(path: Path, workbook: Path | None = None) -> Module:
    spec = load_json(path)
    if workbook is None:
        return compile_sheet(spec)
    from .xlsx import read_cells

    if "sheet" not in spec or "inputs" not in spec:
        raise ForgeError("Provide sheet and inputs in the region map.")
    inputs = {name for _, region in _bindings(spec["inputs"]) for name in region.cells}
    return compile_sheet(spec, cells=read_cells(workbook, spec["sheet"], inputs))
