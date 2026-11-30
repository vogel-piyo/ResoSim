from dataclasses import dataclass
from typing import Generic, TypeVar

T = TypeVar("T")


@dataclass(frozen=True)
class Slot(Generic[T]):
    id: str
    display_name: str
    capacity: int
    candidates: tuple[type[T], ...]
    auto_equip: bool = False