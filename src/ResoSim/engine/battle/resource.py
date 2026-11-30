from dataclasses import dataclass

@dataclass
class Resource:
    name: str
    current: float
    maximum: float

    @property
    def percent(self):
        """割合表示用。crimson_gauge のように内部値は HP スケールだが
        表示はパーセント、というリソースを表示側で吸収するためのもの。"""
        if not self.maximum:
            return 0.0
        return self.current / self.maximum * 100