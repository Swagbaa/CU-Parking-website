"""AI direction 1 — SEARCH.

Breadth-first search (BFS) over the parking lot grid. Cars drive on road cells,
starting at the entrance; parking spots are leaves (you can enter one, not drive through it).
Because BFS expands cells in order of distance, the first goal spot it dequeues is the
nearest one, and the parent links give the driving path to it.
"""
from collections import deque

DIRS = ((1, 0), (-1, 0), (0, 1), (0, -1))


def bfs(grid, start, is_goal=lambda cell: False):
    """Return (goal_cell, path, dist). goal_cell is None when no spot satisfies is_goal;
    dist always holds the step distance to every cell explored."""
    rows, cols = len(grid), len(grid[0])
    parent, dist = {start: None}, {start: 0}
    queue = deque([start])
    while queue:
        cell = queue.popleft()
        r, c = cell
        if grid[r][c] == "S":
            if is_goal(cell):
                return cell, _path(parent, cell), dist
            continue  # a parking spot is a dead end
        for dr, dc in DIRS:
            n = (r + dr, c + dc)
            if 0 <= n[0] < rows and 0 <= n[1] < cols and n not in parent and grid[n[0]][n[1]] in ".SE":
                parent[n] = cell
                dist[n] = dist[cell] + 1
                queue.append(n)
    return None, [], dist


def _path(parent, cell):
    path = []
    while cell is not None:
        path.append(cell)
        cell = parent[cell]
    return path[::-1]
