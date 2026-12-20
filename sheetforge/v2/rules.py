"""Static signatures of the core operations. No input values or layout knowledge."""

from ..ir import ForgeError
from .model import BOOL, INT, Instruction, Type, array, text, word

ARITHMETIC = ("add", "sub", "mul", "fdiv", "mod", "min", "max")
ORDER = ("lt", "le", "gt", "ge")
BITS = ("band", "bor", "bxor")
SHIFTS = ("shl", "shr")


def check_rule(inst: Instruction, args: tuple[Type, ...]) -> None:
    """Check an instruction after verifying every operand and output type."""
    op = inst.op
    out = tuple(p.type for p in inst.results)

    def require(test, reason):
        if not test:
            raise ForgeError(f"{op} {reason}")

    def result(*types):
        require(out == types, "must produce " + ", ".join(map(str, types)) + ".")

    def axis(t):
        i = inst.args[1]
        require(type(i) is int and 0 <= i < len(t.shape), "requires a literal axis in range.")
        return i

    if op == "encode_ascii":
        require(len(args) == 1 and args[0].kind == "Text" and not args[0].shape, "requires Text.")
        result(array(word(8), args[0].width), INT)
        return
    require(len(out) == 1, "requires exactly one result.")
    dest = out[0]
    if op == "fill":
        require(dest.shape and args == (dest.element,), "requires an element and an array result.")
        return
    if op == "pack":
        require(
            dest.shape and len(args) == dest.size and all(t == dest.element for t in args),
            "requires one scalar per element in row-major order.",
        )
        return
    if op == "select":
        text_choice = (
            len(args) == 3
            and args[0] == BOOL
            and not dest.shape
            and dest.kind == "Text"
            and all(t.kind == "Text" and not t.shape for t in args[1:])
            and dest.width == max(t.width for t in args[1:])
        )
        require(
            args == (BOOL, dest, dest) or text_choice,
            "requires Bool and compatible values with the result type.",
        )
        return
    if op == "normalize":
        require(args == (INT, INT), "requires an integer index and extent.")
        result(INT)
        return
    require(bool(args), "requires at least one operand.")
    a = args[0]
    if op in ("get", "set", "extent", "reshape", "slice", "transpose", "concat"):
        require(bool(a.shape), "requires an array.")
        if op in ("get", "set"):
            tail = (a.element,) if op == "set" else ()
            require(
                args[1:] == (INT,) * len(a.shape) + tail,
                "requires one Int per dimension and, for set, one matching scalar.",
            )
            result(a.element if op == "get" else a)
        elif op == "extent":
            require(args == (a, INT), "requires an array and an axis.")
            axis(a)
            result(INT)
        elif op == "reshape":
            require(
                len(args) == 1 and dest.shape and dest.element == a.element and dest.size == a.size,
                "must preserve the element type and count.",
            )
        elif op == "transpose":
            require(len(args) == 1 and len(a.shape) == 2, "requires a matrix.")
            result(array(a.element, *reversed(a.shape)))
        elif op == "slice":
            require(args == (a, INT, INT), "requires an array, axis and start index.")
            d = axis(a)
            require(
                dest.element == a.element
                and len(dest.shape) == len(a.shape)
                and all(
                    m == n if i != d else m <= n
                    for i, (m, n) in enumerate(zip(dest.shape, a.shape, strict=True))
                ),
                "may shrink only the selected dimension.",
            )
        else:
            require(
                len(args) == 3 and args[1] == INT, "requires two arrays and an axis between them."
            )
            d = axis(a)
            b = args[2]
            require(
                b.element == a.element
                and len(a.shape) == len(b.shape)
                and all(
                    m == n for i, (m, n) in enumerate(zip(a.shape, b.shape, strict=True)) if i != d
                ),
                "requires matching dimensions outside the selected axis.",
            )
            shape = list(a.shape)
            shape[d] += b.shape[d]
            result(array(a.element, *shape))
        return
    if op == "decode_ascii":
        require(
            len(a.shape) == 1 and a.element == word(8) and args == (a, INT),
            "requires a byte vector and a used length.",
        )
        result(text(a.size))
        return
    require(not a.shape, "requires scalar operands.")
    if op == "text_capacity":
        require(
            len(args) == 1
            and a.kind == "Text"
            and not dest.shape
            and dest.kind == "Text"
            and dest.width >= a.width,
            "may only widen a scalar Text capacity.",
        )
    elif op == "text_concat":
        require(
            len(args) == 2 and all(t.kind == "Text" and not t.shape for t in args),
            "requires scalar Text operands.",
        )
        result(text(sum(t.width for t in args)))
    elif op == "character":
        require(args == (INT,), "requires an Int character code.")
        result(text(1))
    elif op in ARITHMETIC or op in ("neg", "abs"):
        require(args == ((INT,) if op in ("neg", "abs") else (INT, INT)), "requires Int operands.")
        result(INT)
    elif op in ("eq", "ne", *ORDER):
        require(
            (args == (a, a) and (op in ("eq", "ne") or a.kind in ("Int", "Word")))
            or (
                op in ("eq", "ne")
                and len(args) == 2
                and all(t.kind == "Text" and not t.shape for t in args)
            ),
            "requires equal scalar types. Ordering is numeric.",
        )
        result(BOOL)
    elif op == "require":
        require(args == (BOOL,), "requires a Boolean precondition.")
        result(BOOL)
    elif op in ("and", "or", "not"):
        require(args == ((BOOL,) if op == "not" else (BOOL, BOOL)), "requires Boolean operands.")
        result(BOOL)
    elif op in BITS or op == "bnot" or op in SHIFTS:
        other = () if op == "bnot" else (INT,) if op in SHIFTS else (a,)
        require(
            a.kind == "Word" and args[1:] == other,
            "requires equal-width words or a word and an integer shift count.",
        )
        result(a)
    elif op in ("cast", "truncate"):
        require(
            len(args) == 1
            and a.kind in ("Int", "Word")
            and not dest.shape
            and dest.kind in ("Int", "Word")
            and (op != "truncate" or dest.kind == "Word"),
            "requires an Int or Word. Truncation needs a Word destination.",
        )
    elif op == "length":
        require(a.kind == "Text" and len(args) == 1, "requires Text.")
        result(INT)
    elif op == "codepoint":
        require(a.kind == "Text" and args == (a, INT), "requires Text and an Int index.")
        result(INT)
    else:
        raise ForgeError(f"Unknown IR operation {op!r}.")
