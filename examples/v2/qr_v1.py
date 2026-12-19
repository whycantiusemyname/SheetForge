def qr_v1(message: "Text<17>"):
    # QR Model 2, version 1-L, byte mode. The text input is printable ASCII.
    words = codewords(message)
    # All coordinates below are zero-based. -1 marks an unoccupied module.
    base = [[-1] * 21 for _ in range(21)]
    for i in range(21):
        base[6][i] = 1 - i % 2
        base[i][6] = 1 - i % 2
    for corner in range(3):
        cx = 17 if corner == 1 else 3
        cy = 17 if corner == 2 else 3
        for y in range(max(0, cy - 4), min(21, cy + 5)):
            for x in range(max(0, cx - 4), min(21, cx + 5)):
                radius = max(abs(x - cx), abs(y - cy))
                base[y][x] = 0 if radius == 2 or radius == 4 else 1
    base[13][8] = 1
    # Address both copies of the format string, least significant bit first.
    first = [0] * 15
    second = [0] * 15
    for i in range(15):
        if i < 8:
            first[i] = (i if i < 6 else i + 1) * 21 + 8
            second[i] = 8 * 21 + 20 - i
        else:
            first[i] = 8 * 21 + (7 if i == 8 else 14 - i)
            second[i] = (6 + i) * 21 + 8
        base[first[i] // 21][first[i] % 21] = 0
        base[second[i] // 21][second[i] % 21] = 0

    # The placement walk depends only on shape, even when every bit changes.
    position = [[-1] * 21 for _ in range(21)]
    cursor = 0
    for pair in range(10):
        right = 20 - 2 * pair
        if right <= 6:
            right = right - 1
        for step in range(21):
            y = 20 - step if pair % 2 == 0 else step
            for side in range(2):
                x = right - side
                if base[y][x] == -1:
                    position[y][x] = cursor
                    cursor = cursor + 1

    scores = [0] * 8
    best = 99999
    chosen_mask = 0
    matrix = [[0] * 21 for _ in range(21)]
    for mask in range(8):
        candidate = render(base, position, words, mask, first, second)
        score = penalty(candidate)
        scores[mask] = score
        take = score < best
        for y in range(21):
            for x in range(21):
                matrix[y][x] = candidate[y][x] if take else matrix[y][x]
        chosen_mask = mask if take else chosen_mask
        best = score if take else best

    return matrix, chosen_mask, scores, words


def codewords(message: "Text<17>"):
    size = len(message)
    assert size >= 1
    padded = [0] * 18
    for i in range(size):
        code = ord(message[i])
        assert code >= 32 and code <= 126
        padded[i] = code
    words = [0] * 26
    words[0] = 64 + (size >> 4)
    words[1] = ((size & 15) << 4) | (padded[0] >> 4)
    for i in range(2, 19):
        high = (padded[i - 2] & 15) << 4
        low = padded[i - 1] >> 4
        pad = 236 if (i - size) % 2 == 0 else 17
        words[i] = (high | low) if i < size + 2 else pad

    # Seven Reed-Solomon check bytes. Generator coefficients omit the leading 1.
    generator = [127, 122, 154, 164, 11, 68, 117]
    rem = [0] * 8
    power = [0] * 8
    for i in range(19):
        power[0] = words[i] ^ rem[0]
        for k in range(1, 8):
            value = power[k - 1]
            power[k] = ((value << 1) ^ (285 if value >= 128 else 0)) & 255
        for j in range(7):
            v = rem[j + 1]
            for k in range(8):
                if (generator[j] >> k) & 1:
                    v = v ^ power[k]
            rem[j] = v
    for j in range(7):
        words[19 + j] = rem[j]
    return words


def render(
    base: "Int[21,21]",
    position: "Int[21,21]",
    words: "Int[26]",
    mask: int,
    first: "Int[15]",
    second: "Int[15]",
):
    candidate = [[0] * 21 for _ in range(21)]
    for y in range(21):
        for x in range(21):
            bit = position[y][x]
            if bit < 0:
                candidate[y][x] = base[y][x]
            else:
                raw = (words[bit // 8] >> (7 - bit % 8)) & 1
                product = x * y
                if mask == 0:
                    r = (x + y) % 2
                elif mask == 1:
                    r = y % 2
                elif mask == 2:
                    r = x % 3
                elif mask == 3:
                    r = (x + y) % 3
                elif mask == 4:
                    r = (y // 2 + x // 3) % 2
                elif mask == 5:
                    r = product % 2 + product % 3
                elif mask == 6:
                    r = (product % 2 + product % 3) % 2
                else:
                    r = ((x + y) % 2 + product % 3) % 2
                candidate[y][x] = 1 - raw if r == 0 else raw

    # BCH format bits include level L (01), mask index and the fixed XOR.
    prefix = 8 + mask
    remainder = prefix << 10
    for j in range(14, 9, -1):
        if (remainder >> j) & 1:
            remainder = remainder ^ (0x537 << (j - 10))
    fmt = ((prefix << 10) | remainder) ^ 0x5412
    for i in range(15):
        v = (fmt >> i) & 1
        candidate[first[i] // 21][first[i] % 21] = v
        candidate[second[i] // 21][second[i] % 21] = v
    return candidate


def penalty(candidate: "Int[21,21]") -> int:
    # N1 long runs, N3 finder-like eleven-module windows, both axes.
    score = 0
    for axis in range(2):
        for i in range(21):
            previous = -1
            run = 0
            window = 0
            cost = 0
            for j in range(21):
                cell = candidate[i][j] if axis == 0 else candidate[j][i]
                run = run + 1 if cell == previous else 1
                previous = cell
                if j >= 4:
                    cost = cost + (3 if run == 5 else (1 if run > 5 else 0))
                window = ((window << 1) | cell) & 2047
                if j >= 10:
                    match = window == 0b10111010000 or window == 0b00001011101
                    cost = cost + (40 if match else 0)
            score = score + cost

    # N2 monochromatic squares and N4 deviation from 50 percent dark.
    dark = 0
    for y in range(21):
        row_dark = 0
        cost = 0
        for x in range(21):
            row_dark = row_dark + candidate[y][x]
            if y < 20 and x < 20:
                count = candidate[y][x] + candidate[y][x + 1]
                count = count + candidate[y + 1][x] + candidate[y + 1][x + 1]
                cost = cost + (3 if count == 0 or count == 4 else 0)
        score = score + cost
        dark = dark + row_dark
    score = score + 10 * (abs(20 * dark - 4410) // 441)
    return score
