def routes(edges: "Int[12,12]", start: int) -> "Int[12]":
    assert 0 <= start < len(edges)
    queue = [0] * 12
    distance = [-1] * 12
    queue[0] = start
    distance[start] = 0
    head, tail = 0, 1
    while head < tail:
        node = queue[head]
        head += 1
        for neighbor in range(len(edges)):
            if edges[node][neighbor] != 0 and distance[neighbor] == -1:
                distance[neighbor] = distance[node] + 1
                queue[tail] = neighbor
                tail += 1
    return distance
