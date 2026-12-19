"""Bound the lifetime of the CLI parser independently of workbook creation."""

from multiprocessing import get_context

from .frontend import compile_source
from .inputs import parse_inputs
from .ir import ForgeError
from .verify import verify


def _parse(sender, source, initial):
    # No path or file object is sent to the parser. The only returned objects
    # are data created by our own compiler and the validated initial values.
    with sender:
        try:
            values = parse_inputs(initial)
            program = compile_source(source, values)
        except ForgeError as exc:
            sender.send((False, str(exc)))
        else:
            sender.send((True, (program, values)))


def compile_text(source, initial, *, timeout=10):
    """Fail closed on a parser crash or timeout. This is not an OS sandbox."""
    context = get_context("spawn")
    reader, writer = context.Pipe(duplex=False)
    process = context.Process(target=_parse, args=(writer, source, initial))
    try:
        process.start()
        writer.close()
        if not reader.poll(timeout):
            raise ForgeError("Parsing took too long. Simplify the source or its initial data.")
        try:
            ok, payload = reader.recv()
        except EOFError as exc:
            raise ForgeError("The parser stopped early. Check the input and its nesting.") from exc
        if not ok:
            raise ForgeError(payload)
        program, values = payload
        verify(program)
        return program, values
    finally:
        reader.close()
        writer.close()
        if process.pid is not None:
            process.join(timeout=0.5)
            if process.is_alive():
                process.terminate()
                process.join(timeout=1)
            if process.is_alive():
                process.kill()
                process.join()
        process.close()
