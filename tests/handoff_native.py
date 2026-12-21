"""Additional native workbook comparisons for the local-studio handoff."""

from .test_handoff_features import ESCAPES, STACK, STACK_ORDER, STACK_WRITE, TOTAL, UPDATE


def cases():
    yield "literal_escapes", ESCAPES, [{"flag": x} for x in (True, False, True)]
    yield (
        "any_all",
        'def f(a:"Int[3]"):\n return any(a),all(a)',
        [{"a": a} for a in ([0, -1, 0], [1, 2, 3], [0, 0, 0])],
    )
    yield (
        "reverse",
        'def f(a:"Int[3]"):\n n=0\n for x in reversed(a):\n  n=n*10+x\n return n',
        [{"a": a} for a in ([1, 2, 3], [0, 2, 9])],
    )
    yield (
        "comprehension",
        'def f(a:"Int[4]"):\n b=[x*x for x in a]\n return b[-3:-1]',
        [{"a": a} for a in ([-2, 0, 3, 4], [9999999, 0, 1, 2], [1, 2, 3, 4])],
    )
    yield "stack", STACK, [{"a": a} for a in ([-2, 4, 0, 7], [-1] * 4, [1, 2, 3, 4], [0] * 4)]
    yield "stack_order", STACK_ORDER, [dict(x=8, y=2), dict(x=-3, y=0), dict(x=5, y=5)]
    yield "stack_write", STACK_WRITE, [dict(i=i, x=7, y=9) for i in (-1, 1, -2, 0, 2, -3, -1)]
    yield (
        "empty_stack",
        "def f(n:int):\n s=[]\n if n>0:\n  s.append(n)\n return s.pop()",
        [{"n": n} for n in (1, 0, 2, -1, 3)],
    )
    yield (
        "update",
        UPDATE,
        [
            {"a": list(range(129)), "i": i, "j": j, "v": 40}
            for i, j in ((1, 1), (1, 2), (-1, 128), (129, 2), (1, 129), (0, 0))
        ],
    )
    yield (
        "text_identity",
        'def f(s:"Text<128>"):\n return s,len(s)',
        [
            {"s": s}
            for s in (
                "",
                "A",
                "a" * 40,
                "a" * 41,
                "a" * 128,
                "=1+1",
                '"quoted"',
                "'",
                "001",
                " A ",
                "a",
            )
        ],
    )
    yield (
        "text_concat",
        'def f(s:"Text<40>",n:int):\n t=s+chr(n)\n return t,len(t),t=="Ab"',
        [{"s": s, "n": n} for s in ("A", "a", '"') for n in (32, 98, 126, 31, 127)],
    )
    yield (
        "text_select",
        'def f(s:"Text<8>",flag:bool):\n t=s if flag else ""\n return t,len(t)',
        [{"s": '"1"', "flag": True}, {"s": "abc", "flag": False}],
    )
    yield (
        "text_branch",
        'def f(flag:bool):\n if flag:\n  return "yes"\n return "no"',
        [{"flag": True}, {"flag": False}],
    )
    yield (
        "text_annotations",
        'def f(s:"Text<8>",flag:bool) -> "Text<12>":\n t: "Text<10>" = ""\n if flag:\n  t=s+"!"\n else:\n  t="C9"\n return t',
        [{"s": "ab", "flag": True}, {"s": "abc", "flag": False}, {"s": "", "flag": True}],
    )
    a = [[[0, 1], [2, 3]], [[4, 5], [6, 7]]]
    yield (
        "rank3",
        'def f(a:"Int[2,2,2]",i:int):\n a[1][0][1]=i\n return a,a[-1][0][1]',
        [{"a": a, "i": 9}, {"a": a, "i": -3}],
    )
    yield (
        "rank4",
        'def f(a:"Bool[1,2,1,2]"):\n return a',
        [{"a": [[[[True, False]], [[False, True]]]]}],
    )
    yield (
        "unfamiliar",
        TOTAL,
        [{"prices": [8, 12, 20, 5], "threshold": n} for n in (10, 20, 21, 10)],
    )
