"""A bounded, non-executing reader for the annotated Python adapter."""

import ast
import io
import tokenize
from graphlib import CycleError, TopologicalSorter

from ..ir import MAX_BYTES, ForgeError
from .codec import parse_type
from .model import BOOL, INT, Port
from .verify import MAX_FUNCTIONS, MAX_NAME, MAX_PORTS

BUILTINS = {"abs", "min", "max", "len", "range", "ord", "__debug__"}


def here(node):
    # AST columns are offsets in UTF-8 bytes. Keep this convention in diagnostics.
    return f"Python {node.lineno}:{node.col_offset + 1}"


def fail(node, message):
    raise ForgeError(f"{here(node)} {message}")


def upper_bounds(test, variables):
    """Facts guaranteed by an assertion on its successful continuation only."""
    if isinstance(test, ast.BoolOp) and isinstance(test.op, ast.And):
        for term in test.values:
            yield from upper_bounds(term, variables)
    if not isinstance(test, ast.Compare):
        return
    operands = [test.left, *test.comparators]
    for i, op in enumerate(test.ops):
        left, right = operands[i : i + 2]
        if isinstance(op, (ast.Gt, ast.GtE)):
            left, right = right, left
        elif not isinstance(op, (ast.Lt, ast.LtE)):
            continue
        if not isinstance(left, ast.Name) or variables[left.id].type != INT:
            continue
        if isinstance(right, ast.Constant) and type(right.value) is int:
            limit = right.value
        elif (
            isinstance(right, ast.Call)
            and isinstance(right.func, ast.Name)
            and right.func.id == "len"
            and len(right.args) == 1
            and isinstance(right.args[0], ast.Name)
            and (shape := variables[right.args[0].id].type.shape)
        ):
            limit = shape[0]
        else:
            continue
        yield left.id, limit - int(isinstance(op, (ast.Lt, ast.Gt)))


def _tree(source):
    if type(source) is not str:
        raise ForgeError("Expected Python source as text.")
    # Tokenizer exceptions for embedded NULs vary between Python releases.
    if "\x00" in source:
        raise ForgeError("Python source contains a NUL character. Remove it before compiling.")
    try:
        if len(source.encode("utf-8")) > MAX_BYTES:
            raise ForgeError(f"Reduce Python source to {MAX_BYTES} bytes.")
        source = source.replace("\r\n", "\n").replace("\r", "\n")
        depth = 0
        for index, token in enumerate(tokenize.generate_tokens(io.StringIO(source).readline)):
            if token.type == tokenize.OP:
                depth += int(token.string in "([{") - int(token.string in ")]}")
            if index >= 4096 or depth > 48:
                raise ForgeError("Use at most 4096 tokens and 48 delimiter levels.")
        tree = ast.parse(source, mode="exec", feature_version=(3, 12))
    except SyntaxError as exc:
        # SyntaxError is character-based, whereas AST offsets count UTF-8 bytes.
        column = exc.offset
        if exc.text and column and column > 0:
            column = len(exc.text[: column - 1].encode("utf-8")) + 1
        raise ForgeError(f"Python {exc.lineno}:{column} {exc.msg}") from exc
    except (RecursionError, tokenize.TokenError, UnicodeError, OverflowError) as exc:
        raise ForgeError("Invalid or overly nested Python source.") from exc
    pending = [(tree, 1)]
    while pending:
        node, level = pending.pop()
        if level > 64:
            raise ForgeError("The Python syntax tree exceeds 64 levels.")
        pending.extend((child, level + 1) for child in ast.iter_child_nodes(node))
    return tree


def _dtype(node):
    if isinstance(node, ast.Name) and node.id in ("int", "bool"):
        return INT if node.id == "int" else BOOL
    if isinstance(node, ast.Constant) and type(node.value) is str:
        try:
            return parse_type(node.value)
        except ForgeError as exc:
            fail(node, str(exc))
    fail(node, 'Annotate with int, bool or a quoted IR type such as "Int[4]".')


def signature(fn):
    args = fn.args
    if (
        fn.decorator_list
        or getattr(fn, "type_params", ())
        or args.kwonlyargs
        or args.vararg
        or args.kwarg
        or args.defaults
        or args.posonlyargs
    ):
        fail(fn, "Use named positional parameters without defaults or decorators.")
    names = [a.arg for a in args.args]
    if len(names) > MAX_PORTS or len(names) != len(set(names)):
        fail(fn, f"Use at most {MAX_PORTS} distinct parameters.")
    for a in args.args:
        if not a.annotation:
            fail(a, "Declare each input type independently of sample values.")
    inputs = tuple(Port(a.arg, _dtype(a.annotation)) for a in args.args)
    returns = fn.returns
    outputs = None
    if returns:
        if (
            isinstance(returns, ast.Subscript)
            and isinstance(returns.value, ast.Name)
            and returns.value.id == "tuple"
            and isinstance(returns.slice, ast.Tuple)
        ):
            outputs = tuple(map(_dtype, returns.slice.elts))
        else:
            outputs = (_dtype(returns),)
    return inputs, outputs


def read(source):
    """Return functions in source order plus a callee-before-caller traversal."""
    tree = _tree(source)
    if not 1 <= len(tree.body) <= MAX_FUNCTIONS:
        raise ForgeError(f"Provide between 1 and {MAX_FUNCTIONS} ordinary functions.")
    functions = {}
    for fn in tree.body:
        if not isinstance(fn, ast.FunctionDef):
            fail(fn, "Only ordinary function definitions are accepted at module scope.")
        if fn.name in functions or fn.name in BUILTINS or len(fn.name) > MAX_NAME:
            fail(fn, "Choose a distinct, non-reserved function name.")
        functions[fn.name] = fn
    calls = {}
    for name, fn in functions.items():
        reserved = BUILTINS | {
            n.func.id
            for n in ast.walk(fn)
            if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)
        }
        dependencies = set()
        for node in ast.walk(fn):
            local = None
            if isinstance(node, ast.arg):
                local = node.arg
            if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store):
                local = node.id
            if local and (local in reserved or len(local) > MAX_NAME):
                fail(node, f"Reserved or overlong local name {local!r}.")
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                if node.func.id in functions:
                    dependencies.add(node.func.id)
        calls[name] = dependencies
    try:
        return functions, tuple(TopologicalSorter(calls).static_order())
    except CycleError as exc:
        raise ForgeError("Recursive helpers are unsupported. Use a loop.") from exc
