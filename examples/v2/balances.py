def balances(opening: int, delta: "Int[3]") -> tuple["Int[3]", int]:
    balances = [0] * 3
    closing = opening
    for i in range(len(delta)):
        closing += delta[i]
        balances[i] = closing
    return balances, closing
