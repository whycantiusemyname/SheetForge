def transpose(source: "Int[2,3]") -> tuple["Int[3,2]", "Int[2,3]"]:
    transposed = [[0] * 2 for _ in range(3)]
    for y in range(2):
        for x in range(3):
            transposed[x][y] = source[y][x]
    original = source
    return transposed, original
