"""64-Maze Blitz: fastest exact shortest-path solver for grid mazes.

Reads one batch of mazes from /input/<id>.in and writes one line per maze
to /output/<id>.out: the minimum number of 4-directional steps from 'S'
to 'E', or -1 if unreachable. (Grading closes stdin and never reads
stdout, so file I/O is mandatory.)

Two engines, picked per maze by a cheap statistic (wall count, C-level):

  * BITSET BFS -- when the maze is mostly open (open fraction >= 0.60).
    The whole grid is one Python int; each BFS level is a handful of
    big-int ops, so a level costs ~the same whether the frontier holds
    10 cells or 10,000. Dominates on open / lightly-walled grids, where
    the frontier is wide. Aborts after 300 levels and falls back to the
    cell engine (bounds the damage on open grids with a long forced
    detour, where the shortest path is long despite few walls).
  * CELL BFS -- otherwise (dense walls, perfect mazes, corridors).
    Single-source BFS, level by level, on a padded grid with a bytearray
    visited map (wall / visited / target markers), unrolled neighbours.
    Its cost scales with cells visited, not with path length, so it wins
    exactly where the bitset loses (long winding paths, narrow corridors).

Both engines are exact; the choice only affects speed, never the answer.
CPU time is what is ranked (one CPU, stdlib only), so every hot path
uses C-level primitives (bytes.split / translate / count / find,
int(bitstring, 2)) and avoids per-cell Python overhead where possible.
"""

import os

# row bytes -> bitmask chars: '.'/'S'/'E' -> '1', '#' -> '0'
_BIT_TABLE = bytes.maketrans(b'.SE#', b'1110')
# padded-grid bytes -> vis flags: '#' -> 1 (wall/blocked), else 0
_VIS_TABLE = bytes(1 if i == 35 else 0 for i in range(256))

OPEN_FRAC_BITSET = 0.60   # open fraction at/above which bitset BFS is used
BITSET_MAX_LEVELS = 300   # abort bitset after this many levels, use cell BFS


def _cell_bfs(grid, s, e, W):
    """Single-source BFS on the padded grid (bytes). vis: 0 open, 1 blocked/
    visited, 2 target. Returns distance or -1."""
    vis = bytearray(grid.translate(_VIS_TABLE))
    vis[s] = 1
    vis[e] = 2
    frontier = [s]
    d = 0
    while frontier:
        d += 1
        nxt = []
        ap = nxt.append
        for u in frontier:
            v = u - W
            b = vis[v]
            if b == 0:
                vis[v] = 1
                ap(v)
            elif b == 2:
                return d
            v = u + W
            b = vis[v]
            if b == 0:
                vis[v] = 1
                ap(v)
            elif b == 2:
                return d
            v = u - 1
            b = vis[v]
            if b == 0:
                vis[v] = 1
                ap(v)
            elif b == 2:
                return d
            v = u + 1
            b = vis[v]
            if b == 0:
                vis[v] = 1
                ap(v)
            elif b == 2:
                return d
        frontier = nxt
    return -1


def _bitset_bfs(open_mask, R, C, si, ei):
    """Whole-grid bitset BFS. open_mask is the precomputed bitmask (bit
    (R-1-r)*C + (C-1-c) is cell (r, c)); si/ei are the flat indices of S
    and E in the joined rows. Returns distance, or None if the level
    budget ran out (caller falls back to cell BFS), or -1 if unreachable.

    Bit layout: int(bitstring, 2) puts the first char at the highest bit.
    Right move == bit-1, left == bit+1, vertical == bit+/-C. A right shift
    wraps into the FIRST column of the row above, a left shift into the
    LAST column of the row below; both are killed by the column masks
    on the result.
    """
    N = R * C
    full = (1 << N) - 1
    rep = full // ((1 << C) - 1)      # bits 0, C, 2C, ... (last column)
    not_last_col = full ^ rep
    not_first_col = full ^ (rep << (C - 1))

    sr, sc = divmod(si, C)
    er, ec = divmod(ei, C)
    s_bit = 1 << ((R - 1 - sr) * C + (C - 1 - sc))
    e_bit = 1 << ((R - 1 - er) * C + (C - 1 - ec))

    f = s_bit
    seen = s_bit
    d = 0
    while f:
        d += 1
        if d > BITSET_MAX_LEVELS:
            return None
        new = (((f >> 1) & not_first_col) | ((f << 1) & not_last_col)
               | (f >> C) | (f << C)) & open_mask & ~seen
        if new & e_bit:
            return d
        seen |= new
        f = new
    return -1


def solve() -> None:
    # File I/O only: grading reads /input/<id>.in and expects
    # /output/<id>.out; stdin is closed and stdout is never read.
    names = sorted(f for f in os.listdir('/input') if f.endswith('.in'))
    if not names:
        return
    in_name = names[0]
    with open('/input/' + in_name, 'rb') as fh:
        data = fh.read().split()
    if not data:
        return
    t = int(data[0])
    pos = 1
    out = []
    for _ in range(t):
        R = int(data[pos])
        C = int(data[pos + 1])
        pos += 2
        rows = data[pos:pos + R]
        pos += R

        raw = b''.join(rows)
        n = R * C
        si = raw.find(b'S')
        ei = raw.find(b'E')
        if si < 0 or ei < 0:
            out.append('-1')
            continue
        if si == ei:
            out.append('0')
            continue

        ans = None
        # Cheap gate: the bitset setup itself (C-level translate + int
        # parse, ~35us for 120x120) doubles as an exact open-cell count.
        # NOTE: bytes.count() is NOT used here -- it scans with one memchr
        # per match, so counting '#' in a dense maze costs ~110us.
        # Bitset wins on mostly-open mazes (open fraction >= 0.60).
        open_mask = int(raw.translate(_BIT_TABLE), 2)
        if open_mask.bit_count() / n >= OPEN_FRAC_BITSET:
            ans = _bitset_bfs(open_mask, R, C, si, ei)
        if ans is None:
            # Cell BFS fallback (bitset not chosen, or budget exceeded).
            W = C + 2
            pad = b'#' * W
            grid = pad + b''.join(b'#' + row + b'#' for row in rows) + pad
            sr, sc = divmod(si, C)
            er, ec = divmod(ei, C)
            s = (sr + 1) * W + (sc + 1)
            e = (er + 1) * W + (ec + 1)
            ans = _cell_bfs(grid, s, e, W)
        out.append(str(ans))

    os.makedirs('/output', exist_ok=True)
    out_name = in_name[:-3] + '.out'
    with open('/output/' + out_name, 'wb') as fh:
        fh.write(('\n'.join(out) + '\n').encode())


if __name__ == '__main__':
    solve()
