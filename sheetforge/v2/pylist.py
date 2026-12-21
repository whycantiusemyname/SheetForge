"""Compile local, bounded integer stacks to an immutable buffer plus a live length."""

import ast

from ..ir import MAX_INT
from .builder import literal
from .model import INT, array
from .pyparse import fail, here
from .types import MAX_ELEMENTS


class ListExpressions:
    def list_capacity(self, name):
        def extent(node):
            if isinstance(node, ast.Name) and node.id in self.locals:
                shape = self.locals[node.id].type.shape
                if len(shape) == 1:
                    return shape[0]
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                fn = node.func.id
                # Match call resolution before applying any builtin length rule.
                if fn in self.functions:
                    outputs = self.functions[fn].outputs
                    if len(outputs) == 1 and len(outputs[0].type.shape) == 1:
                        return outputs[0].type.shape[0]
                    fail(node, "A list-building loop needs one fixed vector from its helper.")
                if fn == "range" and not node.keywords and 1 <= len(node.args) <= 3:

                    def number(arg):
                        if isinstance(arg, ast.Constant) and type(arg.value) is int:
                            if not -MAX_INT <= arg.value <= MAX_INT:
                                fail(arg, "List range literal exceeds the Int domain.")
                            return arg.value
                        if isinstance(arg, ast.UnaryOp) and isinstance(arg.op, ast.USub):
                            return -number(arg.operand)
                        if (
                            isinstance(arg, ast.Call)
                            and isinstance(arg.func, ast.Name)
                            and arg.func.id == "len"
                            and len(arg.args) == 1
                        ):
                            return extent(arg.args[0])
                        fail(arg, "List capacity needs literal range bounds or len(fixed_vector).")

                    values = [number(a) for a in node.args]
                    if len(values) == 3 and values[2] == 0:
                        fail(node, "The range step must be nonzero.")
                    return len(range(*values))
                if fn in ("reversed", "enumerate") and len(node.args) == 1:
                    return extent(node.args[0])
                if fn == "zip" and len(node.args) == 2:
                    return min(map(extent, node.args))
            fail(node, "List capacity needs a statically bounded vector or range loop.")

        def block(nodes):
            total = 0
            for node in nodes:
                if isinstance(node, ast.For):
                    additions = block(node.body)
                    total += additions * extent(node.iter) if additions else 0
                elif isinstance(node, ast.While):
                    if block(node.body):
                        fail(
                            node,
                            "Appending inside while needs an explicit fixed buffer; capacity is unknown.",
                        )
                elif isinstance(node, ast.If):
                    total += max(block(node.body), block(node.orelse))
                else:
                    total += sum(
                        isinstance(n, ast.Call)
                        and isinstance(n.func, ast.Attribute)
                        and isinstance(n.func.value, ast.Name)
                        and n.func.value.id == name
                        and n.func.attr == "append"
                        for n in ast.walk(node)
                    )
                if total > MAX_ELEMENTS:
                    fail(node, f"List capacity exceeds {MAX_ELEMENTS} elements.")
            return total

        return max(1, block(self.fn.body))

    def create_list(self, node, name):
        if self.loops or name in self.locals:
            fail(node, "Create a local bounded list once, before entering loops.")
        capacity = self.list_capacity(name)
        buffer = self.g.slot(array(INT, capacity), name)
        length = self.g.slot(INT, name + "_length")
        self.locals[name] = buffer
        self.aliases[name] = object()
        self.bounded[name] = length
        filled = self.op(node, "fill", buffer.type, literal(0))
        self.g.move((buffer, length), (filled, literal(0)), here(node))

    def list_call(self, node):
        target = node.func
        if (
            not isinstance(target.value, ast.Name)
            or target.value.id not in self.bounded
            or node.keywords
        ):
            fail(node, "Methods are limited to append(value) and pop() on local bounded lists.")
        name = target.value.id
        buffer, length = self.locals[name], self.bounded[name]
        if target.attr == "append" and len(node.args) == 1:
            value = self.expr(node.args[0])
            if value.type != INT:
                fail(node, "Bounded lists currently contain Int elements only.")
            index = self.op(node, "normalize", INT, length, literal(buffer.type.size))
            changed = self.op(node, "set", buffer.type, buffer, index, value)
            count = self.op(node, "add", INT, length, literal(1))
            self.g.move((buffer, length), (changed, count), here(node))
            return None
        if target.attr == "pop" and not node.args:
            index = self.op(node, "normalize", INT, literal(-1), length)
            value = self.op(node, "get", INT, buffer, index)
            count = self.op(node, "sub", INT, length, literal(1))
            self.g.move((length,), (count,), here(node))
            return value
        fail(node, "Use append(one_integer) or pop() without an index.")
