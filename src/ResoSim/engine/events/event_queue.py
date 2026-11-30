import heapq
import itertools

_counter = itertools.count()


class EventQueue:
    def __init__(self):
        self._queue = []

    def schedule(self, event):
        heapq.heappush(
            self._queue,
            (event.time, next(_counter), event)
            )

    def pop(self):
        _, _, event = heapq.heappop(self._queue)
        return event

    def peek_time(self):
        """次に取り出すイベントの時刻（空なら None）。"""
        return self._queue[0][0] if self._queue else None

    def any(self, predicate):
        """`predicate(event)` が真になるイベントが残っているか（順不同で全件を見る）。"""
        return any(predicate(event) for _, _, event in self._queue)

    def empty(self):
        return len(self._queue) == 0

    def clear(self):
        self._queue.clear()