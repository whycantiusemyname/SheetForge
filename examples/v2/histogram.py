def histogram(items: "Int[4]") -> tuple["Int[3]", int]:
    bins = [0] * 3
    maximum = 0
    for i in range(len(items)):
        key = items[i]
        bins[key] += 1
        maximum = max(maximum, bins[key])
    return bins, maximum
