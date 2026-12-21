def qr_v3(message: "Text<53>"):
    # QR Model 2, version 3-L, byte mode. The text input is printable ASCII.
    words = codewords(message)
    # All coordinates below are zero-based. -1 marks an unoccupied module.
    base = [[-1] * 29 for _ in range(29)]
    for i in range(29):
        base[6][i] = 1 - i % 2
        base[i][6] = 1 - i % 2
    for corner in range(3):
        cx = 25 if corner == 1 else 3
        cy = 25 if corner == 2 else 3
        for y in range(max(0, cy - 4), min(29, cy + 5)):
            for x in range(max(0, cx - 4), min(29, cx + 5)):
                radius = max(abs(x - cx), abs(y - cy))
                base[y][x] = 0 if radius == 2 or radius == 4 else 1
    # Version 3 has one alignment pattern clear of the three finders.
    for y in range(20, 25):
        for x in range(20, 25):
            radius = max(abs(x - 22), abs(y - 22))
            base[y][x] = 0 if radius == 1 else 1
    base[21][8] = 1
    # Address both copies of the format string, least significant bit first.
    first = [0] * 15
    second = [0] * 15
    for i in range(15):
        if i < 8:
            first[i] = (i if i < 6 else i + 1) * 29 + 8
            second[i] = 8 * 29 + 28 - i
        else:
            first[i] = 8 * 29 + (7 if i == 8 else 14 - i)
            second[i] = (29 - 15 + i) * 29 + 8
        base[first[i] // 29][first[i] % 29] = 0
        base[second[i] // 29][second[i] % 29] = 0

    # The placement walk depends only on shape, even when every bit changes.
    position = [[-1] * 29 for _ in range(29)]
    cursor = 0
    for pair in range(14):
        right = 28 - 2 * pair
        if right <= 6:
            right = right - 1
        for step in range(29):
            y = 28 - step if pair % 2 == 0 else step
            for side in range(2):
                x = right - side
                if base[y][x] == -1:
                    position[y][x] = cursor
                    cursor = cursor + 1

    assert cursor == 567  # 70 codewords and seven remainder bits.
    scores = [0] * 8
    best = 99999
    chosen_mask = 0
    matrix = [[0] * 29 for _ in range(29)]
    for mask in range(8):
        candidate = render(base, position, words, mask, first, second)
        score = penalty(candidate)
        scores[mask] = score
        take = score < best
        for y in range(29):
            for x in range(29):
                new = candidate[y][x]
                old = matrix[y][x]
                matrix[y][x] = new if take else old
        chosen_mask = mask if take else chosen_mask
        best = score if take else best

    return matrix, chosen_mask, scores, words


def codewords(message: "Text<53>"):
    size = len(message)
    assert size >= 1
    padded = [0] * 54
    for i in range(53):
        if i < size:
            code = ord(message[i])
            assert code >= 32 and code <= 126
            padded[i] = code
    words = [0] * 70
    words[0] = 64 + (size >> 4)
    words[1] = ((size & 15) << 4) | (padded[0] >> 4)
    for i in range(2, 55):
        high = (padded[i - 2] & 15) << 4
        low = padded[i - 1] >> 4
        pad = 236 if (i - size) % 2 == 0 else 17
        words[i] = (high | low) if i < size + 2 else pad

    # Fifteen Reed-Solomon check bytes. Generator coefficients omit the leading 1.
    generator = [29, 196, 111, 163, 112, 74, 10, 105, 105, 139, 132, 151, 32, 134, 26]
    rem = [0] * 16
    power = [0] * 8
    for i in range(55):
        power[0] = words[i] ^ rem[0]
        for k in range(1, 8):
            value = power[k - 1]
            power[k] = ((value << 1) ^ (285 if value >= 128 else 0)) & 255
        for j in range(15):
            v = rem[j + 1]
            for k in range(8):
                if (generator[j] >> k) & 1:
                    v = v ^ power[k]
            rem[j] = v
    for j in range(15):
        words[55 + j] = rem[j]
    return words


def render(
    base: "Int[29,29]",
    position: "Int[29,29]",
    words: "Int[70]",
    mask: int,
    first: "Int[15]",
    second: "Int[15]",
):
    candidate = [[0] * 29 for _ in range(29)]
    for y in range(29):
        for x in range(29):
            bit = position[y][x]
            if bit < 0:
                candidate[y][x] = base[y][x]
            else:
                raw = (words[bit // 8] >> (7 - bit % 8)) & 1 if bit < 560 else 0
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
        candidate[first[i] // 29][first[i] % 29] = v
        candidate[second[i] // 29][second[i] % 29] = v
    return candidate


def penalty(candidate: "Int[29,29]") -> int:
    # N1 long runs, N3 finder-like eleven-module windows, both axes.
    score = 0
    for axis in range(2):
        for i in range(29):
            previous = -1
            run = 0
            window = 0
            cost = 0
            for j in range(29):
                across = candidate[i][j]
                down = candidate[j][i]
                cell = across if axis == 0 else down
                longer = run + 1
                run = longer if cell == previous else 1
                previous = cell
                if j >= 4:
                    extra = 1 if run > 5 else 0
                    cost = cost + (3 if run == 5 else extra)
                window = (2 * window + cell) % 2048
                if j >= 10:
                    reverse = window == 0b00001011101
                    match = True if window == 0b10111010000 else reverse
                    cost = cost + (40 if match else 0)
            score = score + cost

    # N2 monochromatic squares and N4 deviation from 50 percent dark.
    dark = 0
    for y in range(29):
        row_dark = 0
        cost = 0
        for x in range(29):
            row_dark = row_dark + candidate[y][x]
            if y < 28 and x < 28:
                count = candidate[y][x] + candidate[y][x + 1]
                count = count + candidate[y + 1][x] + candidate[y + 1][x + 1]
                black = count == 4
                uniform = True if count == 0 else black
                cost = cost + (3 if uniform else 0)
        score = score + cost
        dark = dark + row_dark
    score = score + 10 * (abs(20 * dark - 8410) // 841)
    return score
