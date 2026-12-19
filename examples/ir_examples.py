"""Construct portable v2 modules without going through either source language."""

from sheetforge.v2 import (
    BOOL,
    INT,
    Block,
    Branch,
    Edge,
    Function,
    Module,
    Port,
    Return,
    array,
    call,
    let,
)


def balances(n=3):
    """Roll a balance forward. Return the entire history and the final scalar."""
    vector = array(INT, n)
    state = (Port("i", INT), Port("running", INT), Port("history", vector))
    init = Block(
        "init", (), (let("empty", vector, "fill", 0),), Edge("test", (0, "opening", "empty"))
    )
    test = Block(
        "test",
        state,
        (let("more", BOOL, "lt", "i", n),),
        Branch(
            "more",
            Edge("update", ("i", "running", "history")),
            Edge("done", ("history", "running")),
        ),
    )
    update = Block(
        "update",
        state,
        (
            let("change", INT, "get", "delta", "i"),
            let("next_balance", INT, "add", "running", "change", origin="balance + change"),
            let("updated", vector, "set", "history", "i", "next_balance"),
            let("next_index", INT, "add", "i", 1),
        ),
        Edge("test", ("next_index", "next_balance", "updated")),
    )
    done = Block(
        "done", (Port("all_rows", vector), Port("last", INT)), (), Return(("all_rows", "last"))
    )
    fn = Function(
        "balances",
        (Port("opening", INT), Port("delta", vector)),
        (Port("balances", vector), Port("closing", INT)),
        Edge("init"),
        (init, test, update, done),
    )
    return Module(fn.name, (fn,))


def histogram(n=4, buckets=3):
    """Use an input-dependent destination and a helper with two outputs."""
    counts = array(INT, buckets)
    bump = Function(
        "bump",
        (Port("before", counts), Port("key", INT)),
        (Port("after", counts), Port("count", INT)),
        Edge("add_one"),
        (
            Block(
                "add_one",
                (),
                (
                    let("old", INT, "get", "before", "key", origin="bins[key]"),
                    let("count", INT, "add", "old", 1),
                    let("fresh", counts, "set", "before", "key", "count"),
                ),
                Return(("fresh", "count")),
            ),
        ),
    )
    inputs = (Port("items", array(INT, n)),)
    outputs = (Port("bins", counts), Port("maximum", INT))
    state = (Port("i", INT), Port("bins", counts), Port("peak", INT))
    main = Function(
        "histogram",
        inputs,
        outputs,
        Edge("init"),
        (
            Block("init", (), (let("zeros", counts, "fill", 0),), Edge("test", (0, "zeros", 0))),
            Block(
                "test",
                state,
                (let("more", BOOL, "lt", "i", n),),
                Branch("more", Edge("body", ("i", "bins", "peak")), Edge("done", ("bins", "peak"))),
            ),
            Block(
                "body",
                state,
                (
                    let("item", INT, "get", "items", "i"),
                    call("bump", (Port("changed", counts), Port("amount", INT)), "bins", "item"),
                    let("best", INT, "max", "peak", "amount"),
                    let("j", INT, "add", "i", 1),
                ),
                Edge("test", ("j", "changed", "best")),
            ),
            Block("done", outputs, (), Return(("bins", "maximum"))),
        ),
    )
    return Module(main.name, (main, bump))


def transpose(rows=2, cols=3):
    """Transpose a rectangular integer matrix and preserve the original."""
    before = array(INT, rows, cols)
    after = array(INT, cols, rows)
    fn = Function(
        "transpose",
        (Port("source", before),),
        (Port("transposed", after), Port("original", before)),
        Edge("start"),
        (
            Block(
                "start",
                (),
                (let("flipped", after, "transpose", "source"),),
                Return(("flipped", "source")),
            ),
        ),
    )
    return Module(fn.name, (fn,))


def guarded_divide():
    fn = Function(
        "guarded",
        (Port("x", INT), Port("d", INT)),
        (Port("result", INT),),
        Edge("test"),
        (
            Block(
                "test",
                (),
                (let("zero", BOOL, "eq", "d", 0),),
                Branch("zero", Edge("skip"), Edge("divide")),
            ),
            Block("skip", (), (), Return((0,))),
            Block("divide", (), (let("q", INT, "fdiv", "x", "d"),), Return(("q",))),
        ),
    )
    return Module(fn.name, (fn,))
