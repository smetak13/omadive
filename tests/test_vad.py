import math
import struct
import unittest

from daemon.vad import FRAME_BYTES, Segmenter

SAMPLES = FRAME_BYTES // 2


def frame(amplitude):
    return struct.pack(f"<{SAMPLES}h", *(int(amplitude * math.sin(i * 0.3)) for i in range(SAMPLES)))


def feed(segmenter, frames):
    events = []
    for chunk in frames:
        events += segmenter.feed(chunk)
    return events


class SegmenterTest(unittest.TestCase):
    def setUp(self):
        self.segmenter = Segmenter()
        feed(self.segmenter, [frame(60)] * 30)

    def test_silence_produces_nothing(self):
        events = feed(self.segmenter, [frame(60)] * 100)

        self.assertEqual(events, [])

    def test_speech_followed_by_a_pause_is_one_utterance(self):
        events = feed(self.segmenter, [frame(5000)] * 40 + [frame(60)] * 40)

        kinds = [event[0] for event in events]
        self.assertEqual(kinds, ["start", "utterance"])

    def test_utterance_keeps_some_audio_from_before_the_start(self):
        events = feed(self.segmenter, [frame(5000)] * 40 + [frame(60)] * 40)

        audio = events[-1][1]
        self.assertGreater(len(audio), 40 * FRAME_BYTES)

    def test_short_pause_does_not_split_the_utterance(self):
        events = feed(self.segmenter, [frame(5000)] * 20 + [frame(60)] * 28 + [frame(5000)] * 20 + [frame(60)] * 40)

        self.assertEqual([event[0] for event in events], ["start", "utterance"])

    def test_a_short_word_like_yes_is_speech(self):
        events = feed(self.segmenter, [frame(5000)] * 6 + [frame(60)] * 40)

        self.assertEqual([event[0] for event in events], ["start", "utterance"])

    def test_a_click_is_too_short_to_be_speech(self):
        events = feed(self.segmenter, [frame(5000)] * 3 + [frame(60)] * 40)

        self.assertEqual([event[0] for event in events], ["start", "discard"])

    def test_steady_background_noise_raises_the_threshold(self):
        segmenter = Segmenter()
        feed(segmenter, [frame(1500)] * 200)

        events = feed(segmenter, [frame(1500)] * 50)

        self.assertEqual(events, [])

    def test_normal_speech_on_a_quiet_low_gain_microphone_is_heard(self):
        segmenter = Segmenter()
        feed(segmenter, [frame(21)] * 100)

        events = feed(segmenter, [frame(280)] * 30 + [frame(21)] * 40)

        self.assertEqual([event[0] for event in events], ["start", "utterance"])

    def test_loudness_is_near_zero_in_silence_and_rises_with_the_voice(self):
        segmenter = Segmenter()
        feed(segmenter, [frame(21)] * 100)
        silent = segmenter.loudness()

        feed(segmenter, [frame(280)] * 5)
        speaking = segmenter.loudness()
        feed(segmenter, [frame(5000)] * 5)

        self.assertLess(silent, 0.1)
        self.assertGreater(speaking, 0.3)
        self.assertEqual(segmenter.loudness(), 1)

    def test_speech_right_after_the_microphone_start_up_burst_is_heard_from_its_first_word(self):
        segmenter = Segmenter()
        start_up_burst = [frame(32000 - i * 1000) for i in range(30)]
        feed(segmenter, start_up_burst + [frame(400)] * 10)

        events = feed(segmenter, [frame(3000)] * 40 + [frame(400)] * 40)

        self.assertEqual([event[0] for event in events], ["start", "utterance"])
        self.assertGreaterEqual(len(events[-1][1]), 40 * FRAME_BYTES)

    def test_very_long_speech_is_cut(self):
        events = feed(self.segmenter, [frame(5000)] * 1200)

        self.assertIn("utterance", [event[0] for event in events])


if __name__ == "__main__":
    unittest.main()
