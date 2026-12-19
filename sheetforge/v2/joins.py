"""Find reconvergence points before lowering dynamic Boolean choices to IF."""

from collections import deque

from .layout import Unsupported
from .model import Branch, Edge


def joins(function):
    """Immediate postdominators with a virtual exit. Bit sets keep memory bounded."""
    blocks = function.blocks
    exit_id = len(blocks)
    ids = {b.name: i for i, b in enumerate(blocks)}
    pred = [[] for _ in range(exit_id + 1)]
    succ = []
    for i, b in enumerate(blocks):
        end = b.end
        if isinstance(end, Branch):
            targets = (ids[end.yes.target], ids[end.no.target])
        elif isinstance(end, Edge):
            targets = (ids[end.target],)
        else:
            targets = (exit_id,)
        succ.append(targets)
        for t in targets:
            pred[t].append(i)
    all_nodes = (1 << (exit_id + 1)) - 1
    dominators = [all_nodes] * exit_id + [1 << exit_id]
    queue = deque([exit_id])
    reachable = {exit_id}
    while queue:
        item = queue.popleft()
        for prev in pred[item]:
            common = all_nodes
            for t in succ[prev]:
                common &= dominators[t]
            value = common | (1 << prev)
            if prev not in reachable or value != dominators[prev]:
                reachable.add(prev)
                dominators[prev] = value
                queue.append(prev)
    if len(reachable) <= exit_id:
        raise Unsupported(f"{function.name} has a block with no route to a return.")
    result = {}
    for i, b in enumerate(blocks):
        if not isinstance(b.end, Branch):
            continue
        # Strict postdominators form a chain. The nearest one has the longest suffix.
        mask = dominators[i] & ~(1 << i)
        nearest = exit_id
        while mask:
            bit = mask & -mask
            j = bit.bit_length() - 1
            if dominators[j].bit_count() > dominators[nearest].bit_count():
                nearest = j
            mask ^= bit
        result[b.name] = None if nearest == exit_id else blocks[nearest].name
    return result
