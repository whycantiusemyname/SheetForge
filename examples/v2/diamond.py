def diamond(radius: int):
    assert 0 <= radius <= 10
    matrix = [[0] * 21 for _ in range(21)]
    for y in range(21):
        for x in range(21):
            if abs(x - 10) + abs(y - 10) == radius:
                matrix[y][x] = 1
    return matrix
