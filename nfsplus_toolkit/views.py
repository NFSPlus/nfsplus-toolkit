# The numpy part of the livery (livery.py): the view of each painted face, and a free place in UV 2 for each window. No Blender here.
#
# The wrap editor of the game has flat views: the top, the sides, the front and the rear. On the cars of the game, the borders between the
# views follow the panel gaps: a fender is all side, and only the hood, the roof and the trunk are top. The
# numbers of this file come from a comparison with 13 cars of the game.
import heapq

import numpy as np

TOP, LEFT, RIGHT, FRONT, REAR, OFF = 1, 2, 3, 4, 5, 6  # OFF: no decals

BEND = np.cos(np.radians(30))   # a sharper edge is the end of a panel
UP_SHARE = 1.2                  # a panel with less area to the top than this part of its largest other view has no top view ...
UP_AREA = 0.6                   # ... unless its area to the top is larger than this (m^2)
SMALL = 0.1                     # a small panel (m^2): a mirror or a thin blade of a bumper
BUMPER = 0.18                   # a panel that lies fully in this part of the length at an end is a part of a bumper: all front or all rear ...
BELOW = 0.5, 0.6                # ... when it is under the first part of the height, or under the second one with sides: a trunk lid has no sides
FLAT = 3                        # ... and its area from above is less than this times the area of its walls: not a headlight cover
STRIP = 0.1                     # a longer bumper has a larger end than this (m^2): not the edge of a wheel arch
DOWN = 0.6                      # the top view counts a face that looks down as this part of one that looks up
ENDS = 0.3                      # the front view and the rear view reach over this part of the length
WIDTH = 0.1                     # a strip that is narrower than about this goes to the view beside it (m)
CREASE = 0.6                    # a border along a crease costs this part of a border on a smooth face
CORNER = 0.35                   # the same for a border between a side and the front or the rear: a smooth corner of a bumper is a good border
STEPS = 40                      # the steps that make the borders straight
CENTER = 0.21                   # the packer gives no side view to a piece this near to the center line (m)
SURE = 0.5                      # a face with a larger difference between its two best views keeps its view
LARGE = 0.3                     # a group with more area (m^2) that the other view sees this much worse does not go there: a whole fender


def roots(n, a, b):
    """The number of the group of each of n items. a[i] and b[i] are in one group."""
    group = np.arange(n)
    while True:
        low, old = np.minimum(group[a], group[b]), group
        group = group.copy()
        for at in (a, b, old[a], old[b]):
            np.minimum.at(group, at, low)
        group = group[group]
        group = group[group]
        if (group == old).all():
            return np.unique(group, return_inverse=True)[1].reshape(-1)


def weld(co, step=1e-4):
    """One number for all points at the same place."""
    return np.unique(np.round(co / step).astype(np.int64), axis=0, return_inverse=True)[1].reshape(-1)


def faces_of(co, vert, total):
    """The normal, the area and the middle of each face."""
    first = np.cumsum(total) - total
    following = np.arange(len(vert)) + 1
    following[first + total - 1] = first
    p = co[vert]
    middle = np.add.reduceat(p, first) / total[:, None]
    q = p - np.repeat(middle, total, 0)
    n = np.add.reduceat(np.cross(q, q[following]), first) / 2
    area = np.linalg.norm(n, axis=1)
    return n / np.maximum(area, 1e-12)[:, None], area, middle, following


def label(co, vert, total):
    """The view of each face (TOP to REAR). co: the points in the frame of Blender (the front looks to -Y), vert and total: the faces as
    in a mesh of Blender. The two sides of a face count the same, thus a wrong normal and the inside of a panel do no harm."""
    if not len(total):
        return np.zeros(0, np.int32)
    co = co.astype(float)
    n, area, middle, following = faces_of(co, vert, total)
    count, every = len(total), np.arange(len(total))
    low, high = co[vert].min(0), co[vert].max(0)
    x, y = middle[:, 0] - (low[0] + high[0]) / 2, (middle[:, 1] - low[1]) / max(high[1] - low[1], 1e-6)

    # The pairs of faces with a common edge.
    point = weld(co)[vert]
    edge, owner = np.sort(np.stack([point, point[following]], 1), 1), np.repeat(every, total)
    real = edge[:, 0] != edge[:, 1]
    edge, owner = edge[real], owner[real]
    order = np.lexsort((edge[:, 1], edge[:, 0]))
    edge, owner = edge[order], owner[order]
    same = (edge[1:] == edge[:-1]).all(1)
    a, b = owner[:-1][same], owner[1:][same]
    place = np.zeros((point.max() + 1, 3))
    place[point] = co[vert]
    length = np.linalg.norm(place[edge[:-1][same][:, 0]] - place[edge[:-1][same][:, 1]], axis=1)
    bend = np.abs((n[a] * n[b]).sum(1))

    # How well each view sees each face. -1: not possible at this place of the car.
    see = np.stack([np.where(n[:, 2] > 0, n[:, 2], -DOWN * n[:, 2]), np.abs(n[:, 0]), np.abs(n[:, 0]), np.abs(n[:, 1]), np.abs(n[:, 1])], 1)
    see[x < 0, 1] = see[x >= 0, 2] = see[y > ENDS, 3] = see[y < 1 - ENDS, 4] = -1
    see[np.abs(x) < CENTER, 1:3] = -1

    # The panels.
    smooth = bend > BEND
    panel = roots(count, a[smooth], b[smooth])
    k = panel.max() + 1
    total_of = lambda values: np.bincount(panel, values, k)
    views = np.stack([total_of(area * np.maximum(see[:, j], 0)) for j in range(5)], 1)
    size = np.maximum(total_of(area), 1e-12)
    aside = total_of(area * np.abs(x)) / size > 0.4 * (high[0] - low[0])
    at_end = np.abs(total_of(area * y) / size - 0.5) > 0.44
    back, ahead, top = np.zeros(k), np.ones(k), np.full(k, low[2])
    np.maximum.at(back, panel, y)
    np.minimum.at(ahead, panel, y)
    np.maximum.at(top, panel, middle[:, 2])
    in_front, in_rear = back < BUMPER, ahead > 1 - BUMPER
    # A longer piece with a larger end than sides: a bumper with a part of the wheel arch.
    side_part = total_of(area * np.abs(n[:, 0]) * (np.abs(n[:, 0]) > np.abs(n[:, 1])))
    end_part = total_of(area * np.abs(n[:, 1]) * (np.abs(n[:, 0]) <= np.abs(n[:, 1])))
    long = end_part > np.maximum(side_part, STRIP)
    in_front |= (back < ENDS) & long
    in_rear |= (ahead > 1 - ENDS) & long
    top = (top - low[2]) / max(high[2] - low[2], 1e-6)
    bumper = (in_front | in_rear) & (end_part >= 0.2 * side_part) & ((top < BELOW[0]) | (top < BELOW[1]) & (side_part > 0.2 * end_part))
    bumper &= views[:, 0] < FLAT * (side_part + end_part)
    walls = np.maximum(views[:, 1] + views[:, 2], np.maximum(views[:, 3], views[:, 4]))  # a bumper has both sides
    not_up = ((views[:, 0] < UP_SHARE * walls) & (views[:, 0] < UP_AREA)) | ((size < SMALL) & (aside | at_end) & (views[:, 1:].max(1) > 0)) | bumper
    see[not_up[panel], 0] = -1
    whole = bumper[panel]
    see[whole] = -1
    see[whole, np.where(in_front[panel[whole]], 3, 4)] = 1
    only_up = (views[:, 1:].sum(1) < 0.15 * views[:, 0]) & ~not_up
    see[only_up[panel], 1:] = -1
    # On a panel with no top view, a face that looks up has no good view. It takes the main view of its panel.
    level = np.flatnonzero(not_up[panel] & ~whole & (np.abs(n[:, 2]) > 0.6))
    main = views[:, 1:].argmax(1)[panel[level]] + 1
    see[level] = np.where(see[level] < 0, -1, see[level] * 0.3)
    see[level, main] = np.where(see[level, main] < 0, -1, 0.6)

    cost, border = (1 - see) * area[:, None], length * np.where(bend > np.cos(np.radians(25)), 1, CREASE) * WIDTH

    def merge(view):
        """Give each group of faces with one view to the view beside it, when the shorter border is worth more than the better view."""
        for _ in range(60):
            inside = view[a] == view[b]
            group = roots(count, a[inside], b[inside])
            m, out = group.max() + 1, ~inside
            of = np.zeros(m, int)
            of[group] = view
            costs = np.stack([np.bincount(group, cost[:, j], m) for j in range(5)], 1)
            ga, gb, va, vb = group[a[out]], group[b[out]], view[a[out]], view[b[out]]
            weight = border[out] * np.where((va == 0) | (vb == 0), 1, CORNER)
            beside = np.bincount(np.concatenate([ga * 5 + vb, gb * 5 + va]), np.concatenate([weight, weight]), m * 5).reshape(m, 5)
            rows = np.arange(m)
            gain = np.where(beside > 0, costs[rows, of][:, None] - costs + beside, -1)
            worse = see[np.arange(count), view][:, None] - see > SURE
            gain[np.stack([np.bincount(group, area * worse[:, j], m) for j in range(5)], 1) > LARGE] = -1
            gain[rows, of] = 0
            best = gain.argmax(1)
            moves = gain[rows, best] > 1e-9
            if not moves.any():
                break
            # Two groups side by side do not change in the same step: the smaller one goes first.
            rank = np.empty(m, int)
            rank[np.lexsort((rows, np.bincount(group, area, m)))] = rows
            both = moves[ga] & moves[gb]
            wait = np.zeros(m, bool)
            wait[np.where(rank[ga[both]] > rank[gb[both]], ga[both], gb[both])] = True
            view = np.where(moves & ~wait, best, of)[group]
        return view

    def smoothed(view, steps):
        """Make the borders between the views straight: a face takes the view that most of its edges touch."""
        ends, others = np.concatenate([a, b]), np.concatenate([b, a])
        weight = np.tile(length * np.where(bend > BEND, 1, 0.1), 2)
        for i in range(steps):
            beside = np.bincount(ends * 5 + view[others], weight, count * 5).reshape(count, 5) - 0.05 * cost / np.sqrt(np.maximum(area, 1e-12))[:, None]
            beside[see < 0] = -1e9
            best = beside.argmax(1)
            better = beside[every, best] > beside[every, view] + 1e-9
            view = np.where(better & ((every + i) % 2 == 0), best, view)  # half of the faces in each step: two neighbors must not change places
        return view

    view = merge(see.argmax(1))
    # A border on a round corner goes to the sharpest edge that is near. The faces with a clear view stay.
    others = see.copy()
    others[every, view] = -9
    clear = see[every, view] - others.max(1) > SURE
    step = 0.5 * np.linalg.norm(middle[a] - middle[b], axis=1) + np.degrees(np.arccos(np.clip(bend, 0, 1))) / 180
    open_ = ~clear
    pairs = np.flatnonzero(open_[a] | open_[b])
    near = {}
    for i, p, q in zip(pairs.tolist(), a[pairs].tolist(), b[pairs].tolist()):
        near.setdefault(p, []).append((q, i))
        near.setdefault(q, []).append((p, i))
    out, step = np.where(clear, view, -1).tolist(), step.tolist()
    heap = [(step[i], q, out[p]) for p, links in near.items() if out[p] >= 0 for q, i in links if out[q] < 0]
    heapq.heapify(heap)
    while heap:
        far, p, v = heapq.heappop(heap)
        if out[p] >= 0 or see[p, v] < 0:
            continue
        out[p] = v
        for q, i in near[p]:
            if out[q] < 0:
                heapq.heappush(heap, (far + step[i], q, v))
    out = np.array(out)
    return (merge(smoothed(merge(np.where(out < 0, view, out)), STEPS)) + 1).astype(np.int32)


# ---- the layout -----------------------------------------------------------------------------------------------------------------------------

def flat(co, view):
    """The points in the flat view, not mirrored and turned as in the layouts of the game: the front of the car to the left, the roof of
    the sides toward the top view."""
    x, y, z = co[:, 0], co[:, 1], co[:, 2]
    return np.stack({TOP: (y, -x), LEFT: (y, z), RIGHT: (y, -z), FRONT: (x, z), REAR: (-x, z)}[view], 1)


GAP = 0.05  # m between the views and around them


def arrange(bounds):
    """The place of each view in UV 2. bounds: {view: (low, high)} in m. Returns (UV units for each meter, {view: the UV of the point 0, 0})."""
    column = [v for v in (LEFT, TOP, RIGHT) if v in bounds]
    ends = [v for v in (FRONT, REAR) if v in bounds]
    size = {v: high - low for v, (low, high) in bounds.items()}
    left, right = min((bounds[v][0][0] for v in column), default=0), max((bounds[v][1][0] for v in column), default=0)
    row = sum(size[v][0] for v in ends) + GAP * max(len(ends) - 1, 0)
    heights = ([max(size[v][1] for v in ends)] if ends else []) + [size[v][1] for v in column]
    side = max(right - left, row, sum(heights) + GAP * (len(heights) - 1)) + 2 * GAP
    space = (side - sum(heights)) / (len(heights) + 1)
    at, v = {}, space
    if ends:
        wide = (side - sum(size[e][0] for e in ends)) / (len(ends) + 1)
        u = wide
        for e in ends:
            at[e] = np.array((u, v)) - bounds[e][0]
            u += size[e][0] + wide
        v += heights[0] + space
    for c in column:
        at[c] = np.array(((side - (right - left)) / 2 - left, v - bounds[c][0][1]))
        v += size[c][1] + space
    return 1 / side, {c: p / side for c, p in at.items()}


CELLS = 512  # the grid of the search for the windows: 4 pixels of the wrap for each cell


def fill(grid, uv):
    """Mark the cells of the triangles (n, 3, 2). A triangle gets points that are less than a cell apart."""
    p = uv * len(grid)
    edge = np.max(np.linalg.norm(p - np.roll(p, 1, 1), axis=2), 1)
    parts = np.maximum(np.ceil(np.log2(np.maximum(edge * 1.5, 1))), 0).astype(int)
    for k in np.unique(parts):
        n = 1 << int(k)
        i, j = (g.ravel() for g in np.meshgrid(np.arange(n + 1), np.arange(n + 1)))
        inside = i + j <= n
        w = np.stack([i, j, n - i - j], 1)[inside] / n
        group = p[parts == k]
        for start in range(0, len(group), max(1, 4_000_000 // len(w))):
            at = np.floor(np.einsum("wc,tcd->twd", w, group[start:start + max(1, 4_000_000 // len(w))])).astype(int).reshape(-1, 2)
            at = np.clip(at, 0, len(grid) - 1)
            grid[at[:, 1], at[:, 0]] = True
    return grid


def grow(grid, steps):
    for _ in range(steps):
        out = grid.copy()
        out[1:] |= grid[:-1]
        out[:-1] |= grid[1:]
        out[:, 1:] |= grid[:, :-1]
        out[:, :-1] |= grid[:, 1:]
        grid = out
    return grid


def free_place(taken, uv):
    """The free place of a window that is nearest to its own place. taken: the grid with the paint, uv: the triangles (n, 3, 2). Returns the new
    triangles and marks the grid. A window that fits nowhere becomes smaller."""
    middle = (uv.reshape(-1, 2).min(0) + uv.reshape(-1, 2).max(0)) / 2
    blocked = np.fft.rfft2(taken)
    for scale in (1, 0.95, 0.9, 0.85, 0.8, 0.7, 0.6, 0.5, 0.4, 0.3, 0.2, 0.1):
        best = None
        for turn in (0, 1):
            p = (uv - middle) * scale
            p = np.stack([-p[..., 1], p[..., 0]], -1) if turn else p
            low, high = p.reshape(-1, 2).min(0), p.reshape(-1, 2).max(0)
            w, h = (np.ceil((high - low) * CELLS).astype(int) + 5)
            if w >= CELLS or h >= CELLS:
                continue
            shape = np.zeros((CELLS, CELLS), bool)
            fill(shape, p - low + 2 / CELLS)
            shape = grow(shape, 2)
            hits = np.fft.irfft2(blocked * np.conj(np.fft.rfft2(shape)), (CELLS, CELLS))[:CELLS - h, :CELLS - w]
            rows, cols = np.nonzero(hits < 0.5)
            if not len(rows):
                continue
            at = np.stack([cols, rows], 1) / CELLS + 2 / CELLS - low  # the new middle of the window
            far = np.linalg.norm(at - middle, axis=1) + 0.5 * turn
            i = far.argmin()
            if best is None or far[i] < best[0]:
                best = far[i], p + at[i], np.roll(np.roll(shape, rows[i], 0), cols[i], 1)
        if best:
            taken |= best[2]
            return best[1]
    return np.zeros_like(uv)
