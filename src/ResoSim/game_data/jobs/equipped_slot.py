from dataclasses import dataclass, field
from typing import Generic, TypeVar

from .slot import Slot

T = TypeVar("T")


@dataclass
class EquippedSlot(Generic[T]):

    definition: Slot[T]

    items: list[T] = field(default_factory=list)


    def add(self, item: T):

        # 凸違いのイマジンは候補のクラスのサブクラス（Imagine.at）なので isinstance で見る
        if not any(isinstance(item, candidate) for candidate in self.definition.candidates):
            raise ValueError(
                f"{item} cannot be equipped."
            )

        if self.is_full():
            raise ValueError(
                f"{self.definition.display_name} is full."
            )

        self.items.append(item)


    def remove(self, item: T):

        self.items.remove(item)


    def is_full(self):

        return len(self.items) >= self.definition.capacity


    def remaining(self):

        return self.definition.capacity - len(self.items)