"""Plan the worksheet as a repeated transition. Addresses never enter the IR.

Rows and columns here use Excel numbering, starting at one. The row template
uses @ for the current row and ~ for its predecessor. Both are replaced before
export. Every template is allocated once, regardless of the step budget.
"""

from dataclasses import dataclass, field
from functools import lru_cache

from xlsxwriter.utility import xl_col_to_name

from .ir import BOOL, MAX_INT, ForgeError, Program, check_budget
from .verify import verify

FIRST_INPUT = 10
INITIAL = 7
SOURCE_FIRST = 7
SOURCE_WINDOW = 12
MAX_WIDTH = 384
MAX_FORMULAS = 250_000
MAX_LENGTH = 4096
MAX_DEPTH = 32


@lru_cache(maxsize=512)
def col(number):
    return xl_col_to_name(number - 1)


def interval(sheet, column, first, count):
    return f"{sheet}!${column}${first}:${column}${first + count - 1}"


@dataclass(frozen=True, slots=True)
class Field:
    label: str
    row: int
    name: str
    index: int | None


@dataclass(frozen=True, slots=True)
class Fault:
    node: int
    operation: int
    status: str
    location: str
    expression: str

    @property
    def detail(self):
        return f"L{self.location}  {self.expression}"


@dataclass
class Grid:
    program: Program
    steps: int
    clock: int = field(init=False)
    fault_column: int = field(init=False)
    temp_columns: dict[tuple[int, int], int] = field(default_factory=dict)
    run_constants: dict[str, int | str] = field(default_factory=dict)
    fields: list[Field] = field(default_factory=list)
    faults: list[Fault] = field(default_factory=list)
    headers: list[str] = field(default_factory=lambda: [""])
    initial: dict[int, str] = field(default_factory=dict)
    template: dict[int, str] = field(default_factory=dict)
    run_formulas: dict[str, str] = field(default_factory=dict)
    source_formulas: dict[str, str] = field(default_factory=dict)

    @property
    def source_lines(self):
        return self.program.source.rstrip("\n").split("\n")

    @property
    def graph_first(self):
        return SOURCE_FIRST + len(self.source_lines) + 4

    @property
    def fault_first(self):
        return self.graph_first + len(self.program.nodes) + 4

    @property
    def inspector(self):
        return FIRST_INPUT + max(2, len(self.fields)) + 2

    @property
    def detail_first(self):
        return 13 + min(SOURCE_WINDOW, len(self.source_lines))

    @property
    def detail_rows(self):
        return 1 + max(len(node.ops) for node in self.program.nodes)

    @property
    def visible(self):
        # A gutter, step, node, line, action, decision, one column per slot,
        # next node, status, result and diagnostic.
        return 10 + len(self.program.slots)

    @property
    def count(self):
        return (
            len(self.run_formulas)
            + len(self.source_formulas)
            + len(self.initial)
            + self.steps * len(self.template)
        )

    def trace_range(self, number):
        return interval("Trace", col(number), INITIAL, self.steps + 1)

    def rows(self):
        yield INITIAL, self.initial
        for row in range(INITIAL + 1, INITIAL + self.steps + 1):
            yield (
                row,
                {
                    c: body.replace("@", str(row)).replace("~", str(row - 1))
                    for c, body in self.template.items()
                },
            )

    def check_size(self):
        width = len(self.headers)
        if width > MAX_WIDTH:
            raise ForgeError(
                f"Trace requires {width} columns, limit {MAX_WIDTH}. "
                "Reduce the number of operations or variables."
            )
        if self.count > MAX_FORMULAS:
            fixed = self.count - self.steps * len(self.template)
            allowed = (MAX_FORMULAS - fixed) // len(self.template)
            raise ForgeError(
                f"The plan needs {self.count} formulas, limit {MAX_FORMULAS}. "
                f"Choose at most {allowed} steps."
            )
        for formulas in (self.initial, self.template, self.run_formulas, self.source_formulas):
            for body in formulas.values():
                longest = body.replace("@", str(INITIAL + self.steps)).replace(
                    "~", str(INITIAL + self.steps - 1)
                )
                if len(longest) + 1 > MAX_LENGTH:
                    raise ForgeError(
                        f"Formula exceeds {MAX_LENGTH} characters. Simplify the program."
                    )
                depth = 0
                for char in longest:
                    depth += int(char == "(") - int(char == ")")
                    if not 0 <= depth <= MAX_DEPTH:
                        raise ForgeError(
                            f"Formula exceeds {MAX_DEPTH} nested levels or is malformed."
                        )
                if depth:
                    raise ForgeError("Unbalanced compiler formula.")


def plan(program: Program, steps: int) -> Grid:
    verify(program)
    check_budget(steps)
    grid = Grid(program, steps)
    for param in program.params:
        for i in range(param.length or 1):
            label = f"{param.name}[{i}]" if param.length else param.name
            grid.fields.append(
                Field(
                    label, FIRST_INPUT + len(grid.fields), param.name, i if param.length else None
                )
            )
    _Transition(grid).build()
    _control_panel(grid)
    _step_details(grid)
    grid.check_size()
    return grid


class _Transition:
    """Compile the verified graph, with no access to the sample input values."""

    def __init__(self, grid):
        self.g = grid
        self.p = grid.program
        h = grid.headers
        h += ["Step", "Node", "Line", "Action", "Test"]
        h += [s.name for s in self.p.slots]
        h += ["Next", "Status", "Result", "Detail"]
        self.fixed = {}
        for label in ("Clock", "State", "Dispatch", "PC", "Fault", "Test bit", "Can commit"):
            self.fixed[label] = self.reserve(label)
        self.values = [self.reserve("Value " + slot.name) for slot in self.p.slots]
        self.bound = [self.reserve("Bound " + slot.name) for slot in self.p.slots]
        self.dispatch = self.addr("Dispatch")
        self.targets = []
        self.returned = []
        self.decisions = []
        self.faults = []
        self.writers = [[] for _ in self.p.slots]
        self.first_field = {}
        for f in grid.fields:
            self.first_field.setdefault(f.name, f.row)

    def reserve(self, label):
        self.g.headers.append(label)
        return len(self.g.headers)

    def addr(self, label, row="@"):
        return col(self.fixed[label]) + row

    def helper(self, label, body):
        number = self.reserve(label)
        self.g.template[number] = body
        return col(number) + "@"

    def mux(self, label, pairs):
        """One dispatch ID can match. Short chunks keep selection formulas bounded."""
        entries = [f"IF({self.dispatch}={node},{value},0)" for node, value in pairs]
        if not entries:
            return "0"
        if len(entries) <= 12:
            return "+".join(entries)
        return "+".join(
            self.helper(f"{label} group {i // 12 + 1}", "+".join(entries[i : i + 12]))
            for i in range(0, len(entries), 12)
        )

    def site(self, node, ordinal, status):
        span = node.ops[ordinal - 1].span
        self.g.faults.append(
            Fault(
                node.id,
                ordinal,
                status,
                span.location(self.p.source),
                " ".join(span.excerpt(self.p.source).split()),
            )
        )
        return str(len(self.g.faults))

    def lower_node(self, node):
        temps = []
        fault = "0"
        active = f"{self.dispatch}={node.id}"

        def resolve(ref):
            if ref.kind == "literal":
                return str(int(ref.value))
            if ref.kind == "slot":
                return col(self.values[ref.value - 1]) + "~"
            return temps[ref.value - 1]

        for k, op in enumerate(node.ops, 1):
            label = f"N{node.id}.{k} {op.code}"
            args = list(map(resolve, op.args))
            a = args[0]
            b = args[1] if len(args) > 1 else None
            failure = None
            if op.code in ("ADD", "SUB", "MUL"):
                symbol = {"ADD": "+", "SUB": "-", "MUL": "*"}[op.code]
                raw = self.helper(label + " raw", f"({a}){symbol}({b})")
                site = self.site(node, k, "INTEGER_RANGE")
                failure = f"IF(ABS({raw})>{MAX_INT},{site},0)"
                result = raw
            elif op.code in ("MOD", "FDIV"):
                # Even a speculative calculation has a valid denominator.
                den = self.helper(label + " divisor", f"IF(AND({active},{fault}=0,{b}<>0),{b},1)")
                quotient = self.helper(label + " floor", f"INT(({a})/{den})")
                rem = self.helper(label + " remainder", f"({a})-{den}*{quotient}")
                zero = self.site(node, k, "ZERO_DIVISION")
                mismatch = self.site(node, k, "INTERNAL_ERROR")
                invalid = f"OR(ABS({rem})>=ABS({den}),{rem}*{den}<0)"
                failure = f"IF({b}=0,{zero},IF({invalid},{mismatch},0))"
                result = rem if op.code == "MOD" else quotient
            elif op.code == "AT":
                vector = self.p.vectors[op.vector - 1]
                size = vector.length
                site = self.site(node, k, "INDEX_ERROR")
                failure = f"IF(OR({a}<-{size},{a}>={size}),{site},0)"
                data = interval("Run", "K", self.first_field[vector.name], size)
            elif op.code == "CMP":
                symbol = {"==": "=", "!=": "<>"}.get(op.predicate, op.predicate)
                result = f"--(({a}){symbol}({b}))"
            elif op.code == "NOT":
                result = f"1-({a})"
            elif op.code == "NEG":
                result = f"-({a})"
            else:
                raise ForgeError(f"Unsupported verified operation {op.code}.")

            if failure is not None:
                # Preserve the first failing operation within this action.
                fault = self.helper(
                    label + " fault", f"IF({active},IF({fault}<>0,{fault},{failure}),0)"
                )
            if op.code == "AT":
                # Never pass zero to INDEX. It could return a complete column.
                position = self.helper(
                    label + " position", f"IF(AND({active},{fault}=0),IF({a}<0,{a}+{size},{a})+1,1)"
                )
                result = f"INDEX({data},{position})"
            temps.append(self.helper(label, f"IF(AND({active},{fault}=0),{result},0)"))
            self.g.temp_columns[node.id, k] = len(self.g.headers)

        if fault != "0":
            self.faults.append((node.id, fault))
        action = node.action
        values = list(map(resolve, action.values))
        if action.kind == "BRANCH":
            self.decisions.append((node.id, values[0]))
            yes, no = action.targets
            self.targets.append((node.id, f"IF({values[0]},{yes},{no})"))
        elif action.kind == "WRITE":
            self.targets.append((node.id, str(action.targets[0])))
            for dest, value in zip(action.destinations, values, strict=True):
                self.writers[dest - 1].append((node.id, value))
        else:
            self.returned.append((node.id, values[0]))

    def initialize(self):
        g = self.g
        initial = g.initial
        row = str(INITIAL)
        valid = "Run!$L$" + str(g.fields[-1].row) + '=""' if g.fields else "TRUE"
        initial[self.fixed["Clock"]] = "0"
        initial[self.fixed["State"]] = f'IF({valid},"RUNNING","INPUT_ERROR")'
        initial[self.fixed["PC"]] = f"IF({valid},{self.p.entry},0)"
        initial[2] = "0"
        initial[5] = '"INPUT"'
        initial[g.visible - 3] = f'IF({valid},{self.p.entry},"")'
        initial[g.visible - 2] = self.addr("State", row)
        initial[g.visible] = f"Run!$L${g.fields[-1].row}" if g.fields else '""'
        for i, slot in enumerate(self.p.slots):
            raw, bound = self.values[i], self.bound[i]
            if i < len(self.p.scalars):
                initial[raw] = f"IF({valid},Run!$K${self.first_field[slot.name]},0)"
                initial[bound] = f"--({valid})"
                initial[7 + i] = f'IF({col(bound)}{row},{col(raw)}{row},"")'
            else:
                initial[raw] = initial[bound] = "0"

    def build(self):
        self.initialize()
        for node in self.p.nodes:
            self.lower_node(node)
        g, t, pc = self.g, self.g.template, self.dispatch
        fault, commit = self.addr("Fault"), self.addr("Can commit")
        clock, state = self.addr("Clock"), self.addr("State")
        prev_state = self.addr("State", "~")
        prev_clock = self.addr("Clock", "~")
        prev_pc = self.addr("PC", "~")
        size = len(self.p.nodes)
        t[self.fixed["Dispatch"]] = f'IF({prev_state}="RUNNING",{prev_pc},0)'
        t[self.fixed["Clock"]] = f'{prev_clock}+--({prev_state}="RUNNING")'
        t[self.fixed["Fault"]] = self.mux("Fault", self.faults)
        t[self.fixed["Can commit"]] = f"--AND({pc}>=1,{pc}<={size},{fault}=0)"
        t[self.fixed["PC"]] = f"IF({commit},{self.mux('Next', self.targets)},0)"
        t[self.fixed["Test bit"]] = self.mux("Test", self.decisions)
        graph_lines = interval("Source", "C", g.graph_first, size)
        graph_kinds = interval("Source", "D", g.graph_first, size)
        safe_pc = f"MAX(1,MIN({size},{pc}))"
        # These output cells identify the executed action, including fault rows.
        live = f'{prev_state}="RUNNING"'
        t[2] = f'IF({live},{clock},"")'
        t[3] = f'IF({live},{pc},"")'
        t[4] = f'IF({live},INDEX({graph_lines},{safe_pc}),"")'
        t[5] = f'IF({live},INDEX({graph_kinds},{safe_pc}),"")'
        t[6] = f'IF(AND(E@="BRANCH",{commit}),IF({self.addr("Test bit")},"TRUE","FALSE"),"")'
        fault_status = '"INTERNAL_ERROR"'
        fault_detail = '""'
        if g.faults:
            fault_status = (
                f"INDEX({interval('Source', 'D', g.fault_first, len(g.faults))},MAX(1,{fault}))"
            )
            fault_detail = (
                f"INDEX({interval('Source', 'E', g.fault_first, len(g.faults))},MAX(1,{fault}))"
            )
        t[self.fixed["State"]] = (
            f'IF({prev_state}<>"RUNNING",{prev_state},'
            f'IF(OR({pc}<1,{pc}>{size}),"INTERNAL_ERROR",'
            f'IF({fault}<>0,{fault_status},IF(E@="RETURN","RETURNED",'
            f'IF({clock}>={g.steps},"STEP_LIMIT","RUNNING")))))'
        )
        following = self.addr("PC")
        t[g.visible - 3] = f'IF(AND({live},{following}>0),{following},"")'
        t[g.visible - 2] = f'IF({live},{state},"")'
        t[g.visible - 1] = (
            f'IF(AND({live},{state}="RETURNED"),{self.mux("Return", self.returned)},"")'
        )
        t[g.visible] = (
            f"IF({fault}<>0,{fault_detail},"
            f'IF(AND({live},{state}="STEP_LIMIT"),"Pending N"&{following},""))'
        )
        for i, slot in enumerate(self.p.slots):
            raw, bound = self.values[i], self.bound[i]
            value, bit = col(raw), col(bound)
            writers = self.writers[i]
            if writers:
                writes = self.mux("Writers", [(node, 1) for node, _ in writers])
                accepted = self.helper(f"Write {slot.name}", f"--AND({commit},({writes})>0)")
                t[raw] = f"IF({accepted},{self.mux('Write value', writers)},{value}~)"
                t[bound] = f"--OR({bit}~,{accepted})"
            else:
                t[raw] = value + "~"
                t[bound] = bit + "~"
            shown = f'IF({value}@,"TRUE","FALSE")' if slot.dtype == BOOL else value + "@"
            t[7 + i] = f'IF(AND({live},{bit}@),{shown},"")'
        self.g.clock = self.fixed["Clock"]
        self.g.fault_column = self.fixed["Fault"]


def _control_panel(g):
    """Terminal summary and read-only inspection never feed the transition."""
    run = g.run_formulas
    for f in g.fields:
        r = f.row
        run[f"D{r}"] = (
            f'IF(ISNUMBER(C{r}),IF(ABS(C{r})>{MAX_INT},"Out of range",'
            f'IF(C{r}=INT(C{r}),"OK","Fraction")),IF(ISBLANK(C{r}),"Missing","Not numeric"))'
        )
        run[f"K{r}"] = f'IF(D{r}="OK",C{r},0)'
        issue = f'IF(D{r}="OK","",B{r})'
        run[f"L{r}"] = issue if r == FIRST_INPUT else f'IF(L{r - 1}<>"",L{r - 1},{issue})'

    def at(number, step):
        return f"INDEX({g.trace_range(number)},{step}+1)"

    run["C6"] = f"Trace!{col(g.clock)}{INITIAL + g.steps}"
    run["G6"] = at(g.visible - 2, "C6")
    run["B6"] = f'IF(G6="RETURNED",{at(g.visible - 1, "C6")},"")'
    run["F6"] = f'IF(C6>0,{at(4, "C6")},"")'
    run["H6"] = at(g.visible, "C6")
    inspect = g.inspector
    selector = f"C{inspect}"
    chosen = f"D{inspect}"
    run[chosen] = (
        f"IF(ISBLANK({selector}),C6,IF(ISNUMBER({selector}),"
        f"IF(AND({selector}>=0,{selector}<=C6,INT({selector})={selector}),"
        f'{selector},"Invalid step"),"Invalid step"))'
    )
    # M10 is a validated position for the independent inspector. A bad selection
    # never alters execution or the actual terminal result.
    run["M10"] = f"IF(ISNUMBER({chosen}),{chosen},0)"
    run["M11"] = f'IF(M10>0,{at(4, "M10")},"")'
    run["M12"] = f'IF(M10>0,{at(3, "M10")},"")'
    if len(g.source_lines) > SOURCE_WINDOW:
        length = len(g.source_lines)
        source = interval("Source", "D", SOURCE_FIRST, length)
        run["M17"] = (
            f"IF(M10>0,MAX(1,MIN({length - SOURCE_WINDOW + 1},M11-{SOURCE_WINDOW // 2})),1)"
        )
        for i in range(SOURCE_WINDOW):
            row = FIRST_INPUT + i
            run[f"F{row}"] = f"M17+{i}"
            text = f"INDEX({source},F{row})"
            run[f"G{row}"] = f'IF({text}="","",IF(LEN({text})>54,LEFT({text},50)&" ...",{text}))'
    run[f"C{inspect + 1}"] = f'IF(M10>0,{at(6, "M10")},"")'
    run[f"D{inspect + 1}"] = (
        f'IF(AND(M10>0,{at(g.visible - 3, "M10")}<>""),"Next N"&{at(g.visible - 3, "M10")},"")'
    )
    run[f"B{inspect + 1}"] = (
        f'IF(ISNUMBER({chosen}),IF(M10=0,"Initial state",'
        f'"Line "&M11&"   "&{at(5, "M10")}),"Choose 0 to "&C6)'
    )
    for i, _slot in enumerate(g.program.slots):
        r = inspect + 4 + i
        after, before = at(7 + i, "M10"), at(7 + i, "MAX(0,M10-1)")
        run[f"C{r}"] = f'IF(OR(M10=0,{before}=""),"",{before})'
        run[f"D{r}"] = f'IF(OR(NOT(ISNUMBER({chosen})),{after}=""),"",{after})'
    for node in g.program.nodes:
        row = g.graph_first + node.id - 1
        g.source_formulas[f"F{row}"] = f"COUNTIF({g.trace_range(3)},B{row})"


def _step_details(g):
    """Project the selected node's actual operands and results, without replay.

    N:O indexes a compact directory by node ID. P:T stores operation labels,
    source text, two operand views and the real result from Trace. U maps fault
    IDs to the first failed ordinal. None of these cells are machine inputs.
    """
    run, constants = g.run_formulas, g.run_constants

    def trace(number, before=False):
        position = "MAX(1,M10)" if before else "M10+1"
        return f"INDEX({g.trace_range(number)},{position})"

    def operand(node, ref):
        if ref.kind == "literal":
            return f'"{str(ref.value).upper()}"' if type(ref.value) is bool else str(ref.value)
        if ref.kind == "slot":
            return trace(6 + ref.value, before=True)
        result = trace(g.temp_columns[node.id, ref.value])
        if node.ops[ref.value - 1].dtype == BOOL:
            return f'IF({result},"TRUE","FALSE")'
        return result

    def line(row, node, ordinal, name, text, args, result):
        constants[f"P{row}"] = name
        constants[f"Q{row}"] = text
        active = f"AND(M12={node.id},M14>={ordinal})"
        for i, letter in enumerate("RS"):
            expr = operand(node, args[i]) if i < len(args) else '""'
            run[f"{letter}{row}"] = f'IF({active},{expr},"")' if expr != '""' else expr
        run[f"T{row}"] = f'IF({active},IF(M16={ordinal},G6,{result}),"")'

    cursor = FIRST_INPUT
    for node in g.program.nodes:
        key = FIRST_INPUT + node.id - 1
        constants[f"N{key}"] = cursor - FIRST_INPUT + 1
        constants[f"O{key}"] = len(node.ops) + 1
        for ordinal, op in enumerate(node.ops, 1):
            expression = " ".join(op.span.excerpt(g.program.source).split())
            name = op.code + (" " + op.predicate if op.predicate else "")
            result = trace(g.temp_columns[node.id, ordinal])
            if op.dtype == BOOL:
                result = f'IF({result},"TRUE","FALSE")'
            line(cursor, node, ordinal, name, expression, op.args, result)
            cursor += 1
        action = node.action
        result = f'"Next N"&{trace(g.visible - 3)}'
        if action.kind == "BRANCH":
            yes, no = action.targets
            label = f"True N{yes}, false N{no}"
        elif action.kind == "RETURN":
            label = " ".join(node.span.excerpt(g.program.source).split())
            result = trace(g.visible - 1)
        else:
            label = ", ".join(g.program.slots[d - 1].name for d in action.destinations)
        args = action.values
        if len(args) > 2:
            label = f"{len(args)} slots. See Before/After."
            args = ()
        line(cursor, node, len(node.ops) + 1, action.kind, label, args, result)
        cursor += 1

    for i, fault in enumerate(g.faults, FIRST_INPUT):
        constants[f"U{i}"] = fault.operation

    def lookup(letter, length, position):
        return f"INDEX({letter}{FIRST_INPUT}:{letter}{FIRST_INPUT + length - 1},{position})"

    count = len(g.program.nodes)
    run["M13"] = lookup("N", count, "MAX(1,M12)")
    run["M15"] = f"IF(M10>0,{trace(g.fault_column)},0)"
    run["M16"] = f"IF(M15>0,{lookup('U', len(g.faults), 'MAX(1,M15)')},0)" if g.faults else "0"
    size = lookup("O", count, "MAX(1,M12)")
    run["M14"] = f"IF(M10>0,IF(M16>0,M16,{size}),0)"
    run[f"F{g.detail_first - 2}"] = 'IF(M10>0,"Step "&M10&"     Node "&M12,"No action selected")'
    for i in range(g.detail_rows):
        for target, source in zip("FGHIJ", "PQRST", strict=True):
            item = lookup(source, cursor - FIRST_INPUT, f"MIN({cursor - FIRST_INPUT},M13+{i})")
            run[f"{target}{g.detail_first + i}"] = f'IF(M14>{i},{item},"")'
