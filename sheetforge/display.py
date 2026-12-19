"""Human-readable disassembly for the command line and Source worksheet."""

from .ir import Program


def describe(program: Program, node) -> tuple[list[str], str]:
    def operand(ref):
        if ref.kind == "slot":
            return program.slots[ref.value - 1].name
        if ref.kind == "temp":
            return f"%{ref.value}"
        return str(ref.value)

    calculations = []
    for i, op in enumerate(node.ops, 1):
        args = [operand(r) for r in op.args]
        if op.vector:
            args.insert(0, program.vectors[op.vector - 1].name)
        opcode = op.code + (f" {op.predicate}" if op.predicate else "")
        calculations.append(f"%{i} = {opcode} {', '.join(args)}")
    action = node.action
    outputs = list(map(operand, action.values))
    if action.kind == "WRITE":
        names = [program.slots[d - 1].name for d in action.destinations]
        end = f"WRITE {', '.join(names)} = {', '.join(outputs)}   GOTO N{action.targets[0]}"
    elif action.kind == "BRANCH":
        end = f"BRANCH {outputs[0]}   YES N{action.targets[0]}   NO N{action.targets[1]}"
    else:
        end = f"RETURN {outputs[0]}"
    return calculations, end


def disassemble(program: Program) -> str:
    lines = []
    for node in program.nodes:
        calculations, action = describe(program, node)
        lines.append(f"N{node.id}  [line {node.span.line}]")
        lines.extend("    " + text for text in (*calculations, action))
    return "\n".join(lines)
