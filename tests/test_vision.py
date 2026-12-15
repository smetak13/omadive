import subprocess
import tempfile
import unittest
from pathlib import Path

from daemon.vision import change_ratio, sample_interval, tile, video_keyframes

JPEG_START = b"\xff\xd8"


def ppm(width, height, pixels):
    return f"P6\n{width} {height}\n255\n".encode() + bytes(pixels)


class ChangeRatioTest(unittest.TestCase):
    def test_identical_frames_have_no_change(self):
        frame = ppm(2, 1, [10, 10, 10, 200, 200, 200])

        self.assertEqual(change_ratio(frame, frame), 0)

    def test_counts_the_share_of_changed_pixels(self):
        before = ppm(2, 1, [10, 10, 10, 200, 200, 200])
        after = ppm(2, 1, [10, 10, 10, 20, 20, 20])

        self.assertEqual(change_ratio(before, after), 0.5)

    def test_tiny_noise_is_not_change(self):
        before = ppm(1, 1, [100, 100, 100])
        after = ppm(1, 1, [104, 98, 101])

        self.assertEqual(change_ratio(before, after), 0)

    def test_changes_inside_the_ignored_area_do_not_count(self):
        before = ppm(2, 1, [10, 10, 10, 200, 200, 200])
        after = ppm(2, 1, [10, 10, 10, 20, 20, 20])

        self.assertEqual(change_ratio(before, after, ignore=(1, 0, 2, 1)), 0)

    def test_frames_of_different_size_are_fully_changed(self):
        self.assertEqual(change_ratio(ppm(1, 1, [0, 0, 0]), ppm(2, 1, [0] * 6)), 1)


class SampleIntervalTest(unittest.TestCase):
    def test_spreads_frames_over_a_long_video(self):
        self.assertEqual(sample_interval(duration=600, max_frames=24), 25)

    def test_short_videos_are_sampled_at_least_every_two_seconds(self):
        self.assertEqual(sample_interval(duration=10, max_frames=24), 2)


class MediaTest(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.root = Path(self.directory.name)

    def tearDown(self):
        self.directory.cleanup()

    def test_tile_joins_labelled_frames_into_one_jpeg(self):
        frames = []
        for index, color in enumerate(["red", "green", "blue"]):
            path = self.root / f"{index}.jpg"
            subprocess.run(["magick", "-size", "64x40", f"xc:{color}", str(path)], check=True)
            frames.append((f"{index * 0.25:.2f}s", path))

        image = tile(frames, columns=2)

        self.assertTrue(image.startswith(JPEG_START))

    def test_tile_labels_are_readable(self):
        path = self.root / "gray.jpg"
        subprocess.run(["magick", "-size", "200x120", "xc:gray", str(path)], check=True)
        tiled = self.root / "tiled.jpg"

        tiled.write_bytes(tile([("0:42", path)], columns=1))

        text = subprocess.run(["tesseract", str(tiled), "stdout", "--psm", "11"], capture_output=True, text=True).stdout
        self.assertIn("0:42", text)

    def test_video_keyframes_returns_timestamped_grids(self):
        video = self.root / "clip.mp4"
        subprocess.run(
            ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc=duration=6:size=320x240:rate=10", str(video)],
            check=True,
        )

        grids = video_keyframes(str(video), self.root / "work")

        self.assertGreaterEqual(len(grids), 1)
        self.assertTrue(all(grid.startswith(JPEG_START) for grid in grids))


if __name__ == "__main__":
    unittest.main()
