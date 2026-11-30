from enum import Enum, auto


class FactorType(Enum):

    POLARITY = auto()

    STASIS = auto()

    JOB = auto()

    REALITY = auto()

    JOB_STASIS = auto()

    # S4（祈願心相晶）。第六感は JOB、共通防御は STASIS、クラス防御は JOB_STASIS をそのまま使う
    SINGULARITY = auto()
