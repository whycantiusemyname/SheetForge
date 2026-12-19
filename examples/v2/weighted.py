def weighted(scores: "Int[4]", weights: "Int[4]") -> tuple[int, bool]:
    valid = (
        0 <= min(scores) and max(scores) <= 100 and min(weights) >= 0 and 0 < max(weights) <= 100
    )
    score = 0
    if valid:
        points = 0
        for mark, weight in zip(scores, weights, strict=True):
            points += mark * weight
        score = points // sum(weights)
    return score, valid
