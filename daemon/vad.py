import math
import struct
from collections import deque

RATE = 16000
FRAME_MS = 30
FRAME_BYTES = RATE * FRAME_MS // 1000 * 2

MIN_LEVEL = 100
START_RATIO = 4.0
KEEP_RATIO = 0.6
START_FRAMES = 3
END_SILENCE_MS = 1000
PREROLL_MS = 300
MIN_SPEECH_MS = 150
MAX_UTTERANCE_MS = 30000
FLOOR_ADAPTATION = 0.03
FLOOR_FALL = 0.5
LOUDNESS_SPAN = 4


def rms(frame):
    samples = struct.unpack(f"<{len(frame) // 2}h", frame)
    return math.sqrt(sum(sample * sample for sample in samples) / len(samples))


class Segmenter:
    def __init__(self):
        self.floor = None
        self.preroll = deque(maxlen=PREROLL_MS // FRAME_MS)
        self.loud_run = 0
        self.speaking = False
        self.audio = []
        self.voiced = 0
        self.silent_run = 0
        self.level = 0

    def threshold(self):
        return max(MIN_LEVEL, self.floor * START_RATIO)

    def loudness(self):
        return min(1, self.level / (self.threshold() * LOUDNESS_SPAN))

    def feed(self, frame):
        level = rms(frame)
        self.level = level
        if self.floor is None:
            self.floor = level
        if self.speaking:
            return self._continue(frame, level)
        rate = FLOOR_FALL if level < self.floor else FLOOR_ADAPTATION
        self.floor += (level - self.floor) * rate
        self.preroll.append(frame)
        self.loud_run = self.loud_run + 1 if level > self.threshold() else 0
        if self.loud_run < START_FRAMES:
            return []
        self.speaking = True
        self.audio = list(self.preroll)
        self.voiced = self.loud_run
        self.silent_run = 0
        self.preroll.clear()
        self.loud_run = 0
        return [("start",)]

    def _continue(self, frame, level):
        self.audio.append(frame)
        if level > self.threshold() * KEEP_RATIO:
            self.voiced += 1
            self.silent_run = 0
        else:
            self.silent_run += 1
        too_long = len(self.audio) * FRAME_MS >= MAX_UTTERANCE_MS
        if self.silent_run * FRAME_MS < END_SILENCE_MS and not too_long:
            return []
        self.speaking = False
        if self.voiced * FRAME_MS < MIN_SPEECH_MS:
            return [("discard",)]
        return [("utterance", b"".join(self.audio))]
