from dataclasses import dataclass

from model.modifier import Modifier


@dataclass
class ActiveModifier:
    modifier: Modifier
    expire_time: float

    def expired(self, now: float):
        return now >= self.expire_time