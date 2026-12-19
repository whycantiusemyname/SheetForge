"""Validate the IR independently of its producer, including all back edges."""

from keyword import iskeyword

from .ir import (
    BINARY,
    BOOL,
    INT,
    MAX_BYTES,
    MAX_NODES,
    MAX_OPERATIONS,
    MAX_SLOTS,
    MAX_VECTOR,
    MAX_VECTORS,
    PREDICATES,
    VERSION,
    Action,
    ForgeError,
    Node,
    Op,
    Parameter,
    Program,
    Ref,
    Slot,
    Span,
    integer,
)


def require(condition, message):
    if not condition:
        raise ForgeError(f"Invalid IR. {message}")


def index(value, size):
    return type(value) is int and 1 <= value <= size


def name_ok(value):
    return (
        type(value) is str
        and value.isidentifier()
        and not iskeyword(value)
        and value not in ("len", "__debug__")
    )


def verify(program: Program) -> None:
    require(
        type(program) is Program and type(program.version) is int and program.version == VERSION,
        "Unsupported program version.",
    )
    require(
        type(program.source) is str and name_ok(program.name),
        "Expected source text and a legal function name.",
    )
    require(
        all(type(seq) is tuple for seq in (program.nodes, program.params, program.slots)),
        "Use ordered, immutable node, parameter and slot tables.",
    )
    require(
        1 <= len(program.nodes) <= MAX_NODES and type(program.entry) is int and program.entry == 1,
        f"Use 1 to {MAX_NODES} actions with entry 1.",
    )
    require(
        len(program.slots) <= MAX_SLOTS and len(program.params) <= MAX_SLOTS + MAX_VECTORS,
        f"Use at most {MAX_SLOTS} scalar slots and {MAX_VECTORS} vectors.",
    )
    require(
        all(
            type(p) is Parameter
            and name_ok(p.name)
            and type(p.length) is int
            and 0 <= p.length <= MAX_VECTOR
            for p in program.params
        ),
        "Invalid parameter or vector shape.",
    )
    require(
        len({p.name for p in program.params}) == len(program.params)
        and len(program.vectors) <= MAX_VECTORS,
        "Duplicate parameter or too many vectors.",
    )
    require(
        all(type(s) is Slot and name_ok(s.name) and s.dtype in (INT, BOOL) for s in program.slots),
        "Invalid slot record.",
    )
    require(
        len({s.name for s in program.slots} | {p.name for p in program.vectors})
        == len(program.slots) + len(program.vectors),
        "Duplicate slot or vector name.",
    )
    require(
        program.slots[: len(program.scalars)] == tuple(Slot(p.name, INT) for p in program.scalars),
        "Scalar parameters must own the first slots.",
    )
    try:
        size = len(program.source.encode("utf-8"))
    except UnicodeEncodeError as exc:
        raise ForgeError("Invalid IR. Source must be valid UTF-8.") from exc
    require(size <= MAX_BYTES, "Oversized source.")
    lines = [line.encode("utf-8") for line in program.source.split("\n")]

    def check_span(span):
        require(
            type(span) is Span
            and index(span.line, len(lines))
            and index(span.end_line, len(lines))
            and type(span.start) is int
            and type(span.end) is int
            and 0 <= span.start <= len(lines[span.line - 1])
            and 0 <= span.end <= len(lines[span.end_line - 1])
            and (span.line, span.start) < (span.end_line, span.end),
            "Invalid source span.",
        )
        for number, offset in ((span.line, span.start), (span.end_line, span.end)):
            line = lines[number - 1]
            require(
                offset == len(line) or line[offset] & 0xC0 != 0x80,
                "A source span splits a UTF-8 character.",
            )

    reads = {}
    count = 0
    for number, node in enumerate(program.nodes, 1):
        require(
            type(node) is Node
            and type(node.id) is int
            and node.id == number
            and type(node.ops) is tuple,
            f"Expected ordered node {number}.",
        )
        check_span(node.span)
        count += len(node.ops)
        require(count <= MAX_OPERATIONS, f"Reduce the program to {MAX_OPERATIONS} operations.")
        temps = []
        reads[number] = []

        def dtype(ref, number=number, temps=temps):
            require(type(ref) is Ref, "Expected an operand.")
            check_span(ref.span)
            if ref.kind == "literal":
                require(integer(ref.value) or type(ref.value) is bool, "Invalid typed literal.")
                return BOOL if type(ref.value) is bool else INT
            if ref.kind == "slot":
                require(index(ref.value, len(program.slots)), "Unknown slot.")
                reads[number].append(ref)
                return program.slots[ref.value - 1].dtype
            require(
                ref.kind == "temp" and index(ref.value, len(temps)), "Unknown or forward temporary."
            )
            return temps[ref.value - 1]

        for op in node.ops:
            require(
                type(op) is Op
                and type(op.args) is tuple
                and type(op.code) is str
                and type(op.predicate) is str
                and type(op.vector) is int,
                "Invalid operation record.",
            )
            check_span(op.span)
            require(op.code in (*BINARY, "NEG", "CMP", "NOT", "AT"), "Unknown operation.")
            require(
                (op.predicate in PREDICATES if op.code == "CMP" else op.predicate == ""),
                "Invalid comparison predicate.",
            )
            require(
                (index(op.vector, len(program.vectors)) if op.code == "AT" else op.vector == 0),
                "Invalid vector reference.",
            )
            args = tuple(dtype(ref) for ref in op.args)
            expected = (
                (BOOL,)
                if op.code == "NOT"
                else ((INT,) if op.code in ("NEG", "AT") else (INT, INT))
            )
            output = BOOL if op.code in ("NOT", "CMP") else INT
            require(args == expected and op.dtype == output, f"Invalid {op.code} type or arity.")
            temps.append(output)
        action = node.action
        require(
            type(action) is Action
            and all(
                type(seq) is tuple for seq in (action.values, action.destinations, action.targets)
            ),
            "Malformed end action.",
        )
        values = tuple(dtype(ref) for ref in action.values)
        targets, dest = action.targets, action.destinations
        require(all(index(t, len(program.nodes)) for t in targets), "Invalid successor.")
        if action.kind == "WRITE":
            require(
                len(targets) == 1
                and dest
                and all(index(i, len(program.slots)) for i in dest)
                and len(set(dest)) == len(dest),
                "Invalid or repeated write target.",
            )
            require(
                values == tuple(program.slots[i - 1].dtype for i in dest),
                "Write types must match their destinations.",
            )
        elif action.kind == "BRANCH":
            require(not dest and len(targets) == 2 and values == (BOOL,), "Invalid branch.")
        else:
            require(
                action.kind == "RETURN" and not dest and not targets and values == (INT,),
                "Expected an integer return.",
            )

    _definite_assignment(program, reads)


def _definite_assignment(program, reads):
    # A virtual edge from outside the function prevents the first visit from
    # borrowing a definition from a future trip around the same loop.
    preds = {node.id: set() for node in program.nodes}
    preds[program.entry].add(0)
    seen = set()
    pending = [program.entry]
    while pending:
        current = pending.pop()
        if current not in seen:
            seen.add(current)
            for target in program.nodes[current - 1].action.targets:
                preds[target].add(current)
                pending.append(target)
    for node in program.nodes:
        if node.id not in seen:
            raise ForgeError(f"{node.span.location(program.source)} Unreachable action. Remove it.")

    top = set(range(1, len(program.slots) + 1))
    outgoing = {node.id: top for node in program.nodes}
    outgoing[0] = set(range(1, len(program.scalars) + 1))
    incoming = {}
    changed = True
    while changed:
        changed = False
        for node in program.nodes:
            before = set.intersection(*(outgoing[p] for p in preds[node.id]))
            after = before.union(node.action.destinations)
            incoming[node.id] = before
            if after != outgoing[node.id]:
                changed = True
                outgoing[node.id] = after

    for node in program.nodes:
        for ref in reads[node.id]:
            if ref.value not in incoming[node.id]:
                name = program.slots[ref.value - 1].name
                raise ForgeError(
                    f"{ref.span.location(program.source)} Assign {name!r} on every "
                    "incoming path before reading it."
                )
