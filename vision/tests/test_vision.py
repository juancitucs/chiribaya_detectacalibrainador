"""Unit tests for the ar_vision modules."""

from __future__ import annotations

import json
import socket
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

import numpy as np

from ar_vision.calibration import (
    build_zone_plane,
    compute_godot_calibration,
    estimate_focal_px,
    is_valid_quad,
    load_calibration_file,
    save_calibration_file,
)
from ar_vision.camera import SimCameraCapture
from ar_vision.cli import parse_args
from ar_vision.config import (
    STATE_BOTH_HANDS_UP,
    STATE_CROUCHING,
    STATE_HAND_RAISED,
    STATE_IDLE,
)
from ar_vision.network import poll_udp_commands, send_udp_payload
from ar_vision.pose import get_body_state, get_foot_pos, track_pose
from ar_vision.segmentation import (
    build_cutout_rgba,
    build_person_canvas,
    build_person_canvas_from_frame,
    finish_shm_sequence,
    write_shm_frame,
    write_shm_sequence,
)
from ar_vision.ui import UnifiedARState


def _make_landmarks(
    shoulder_y: float = 0.4,
    hip_y: float = 0.65,
    left_wrist_y: float = 0.55,
    right_wrist_y: float = 0.55,
    ankle_x: float = 0.5,
    ankle_y: float = 0.9,
) -> list[SimpleNamespace]:
    lms = [SimpleNamespace(x=0.5, y=0.5, z=0.0) for _ in range(33)]
    lms[11] = SimpleNamespace(x=0.45, y=shoulder_y, z=0.0)
    lms[12] = SimpleNamespace(x=0.55, y=shoulder_y, z=0.0)
    lms[15] = SimpleNamespace(x=0.42, y=left_wrist_y, z=0.0)
    lms[16] = SimpleNamespace(x=0.58, y=right_wrist_y, z=0.0)
    lms[23] = SimpleNamespace(x=0.46, y=hip_y, z=0.0)
    lms[24] = SimpleNamespace(x=0.54, y=hip_y, z=0.0)
    lms[27] = SimpleNamespace(x=ankle_x - 0.02, y=ankle_y, z=0.0)
    lms[28] = SimpleNamespace(x=ankle_x + 0.02, y=ankle_y, z=0.0)
    return lms


class _FakeMask:
    def __init__(self, arr: np.ndarray) -> None:
        self._arr = arr

    def numpy_view(self) -> np.ndarray:
        return self._arr


class TestCalibration(unittest.TestCase):
    def test_valid_and_invalid_quads(self) -> None:
        valid = np.array([[400, 520], [880, 520], [1200, 680], [80, 680]], dtype=np.float32)
        self.assertTrue(is_valid_quad(valid))

        bowtie = np.array([[400, 520], [1200, 680], [880, 520], [80, 680]], dtype=np.float32)
        self.assertFalse(is_valid_quad(bowtie))

        collinear = np.array([[0, 0], [100, 0], [200, 0], [300, 0]], dtype=np.float32)
        self.assertFalse(is_valid_quad(collinear))

    def test_compute_godot_calibration(self) -> None:
        pts_m = build_zone_plane(2.0, 1.5)
        pts_px = np.array([[400, 525], [880, 525], [1200, 675], [80, 675]], dtype=np.float64)
        focal = estimate_focal_px(pts_m, pts_px, 1280, 720)
        self.assertGreater(focal, 100.0)

        calib = compute_godot_calibration(pts_px, focal, 1280, 720, 2.0, 1.5)
        self.assertIsNotNone(calib)
        assert calib is not None
        self.assertGreater(calib["fov"], 15.0)
        self.assertLess(calib["fov"], 110.0)
        self.assertEqual(len(calib["pos"]), 3)
        self.assertEqual(len(calib["rot"]), 3)
        self.assertIsNotNone(calib["box"])
        self.assertEqual(calib["box"].shape, (8, 2))

    def test_save_and_load_calibration_roundtrip(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "calib.json"
            pts = [[400.0, 525.0], [880.0, 525.0], [1200.0, 675.0], [80.0, 675.0]]
            ok = save_calibration_file(path, pts, 2.5, 1.8, 950.0, True, camera_index=2)
            self.assertTrue(ok)

            loaded = load_calibration_file(path)
            self.assertIsNotNone(loaded)
            assert loaded is not None
            self.assertEqual(loaded["points"], pts)
            self.assertEqual(loaded["zone_width_m"], 2.5)
            self.assertEqual(loaded["zone_length_m"], 1.8)
            self.assertEqual(loaded["focal_px"], 950.0)
            self.assertTrue(loaded["focal_manual"])
            self.assertEqual(loaded["camera_index"], 2)

            path.write_text("{corrupt", encoding="utf-8")
            self.assertIsNone(load_calibration_file(path))


class TestPose(unittest.TestCase):
    def test_body_states(self) -> None:
        self.assertEqual(get_body_state([])[0], STATE_IDLE)
        self.assertEqual(get_body_state(_make_landmarks()), (STATE_IDLE, False))
        self.assertEqual(
            get_body_state(_make_landmarks(left_wrist_y=0.1)),
            (STATE_HAND_RAISED, True),
        )
        self.assertEqual(
            get_body_state(_make_landmarks(left_wrist_y=0.1, right_wrist_y=0.1)),
            (STATE_BOTH_HANDS_UP, True),
        )
        self.assertEqual(
            get_body_state(_make_landmarks(shoulder_y=0.6, hip_y=0.72, left_wrist_y=0.7, right_wrist_y=0.7)),
            (STATE_CROUCHING, False),
        )

    def test_foot_pos_and_tracking(self) -> None:
        lms = _make_landmarks(ankle_x=0.5, ankle_y=0.75)
        self.assertEqual(get_foot_pos(lms, 1280, 720), (640, 540))

        tracked: dict[int, tuple[float, float]] = {}
        assigned: set[int] = set()
        pid, smoothed = track_pose(50.0, 50.0, tracked, assigned)
        self.assertEqual(pid, 0)
        self.assertEqual(smoothed, (50.0, 50.0))

        assigned2: set[int] = set()
        pid2, smoothed2 = track_pose(60.0, 50.0, tracked, assigned2)
        self.assertEqual(pid2, 0)
        self.assertAlmostEqual(smoothed2[0], 53.0)


class TestSegmentation(unittest.TestCase):
    def test_cutout_and_person_canvas_and_shm(self) -> None:
        rgba_full = np.full((100, 120, 4), (10, 20, 30, 255), dtype=np.uint8)
        empty = build_cutout_rgba(rgba_full, None, [0], 0.5, 3)
        self.assertEqual(int(empty[:, :, 3].sum()), 0)

        mask = np.zeros((100, 120), dtype=np.float32)
        mask[20:80, 40:70] = 1.0
        cutout = build_cutout_rgba(rgba_full, [_FakeMask(mask)], [0], 0.5, feather_px=0)
        self.assertEqual(int(cutout[50, 55, 3]), 255)
        self.assertEqual(int(cutout[5, 5, 3]), 0)

        color_test = np.full((30, 30, 4), (120, 120, 120, 255), dtype=np.uint8)
        color_test[10:20, 10:20, :3] = (220, 40, 60)
        small_mask = np.zeros((30, 30), dtype=np.float32)
        small_mask[10:20, 10:20] = 1.0
        color_cutout = build_cutout_rgba(
            color_test, [_FakeMask(small_mask)], [0], 0.5, feather_px=0
        )
        self.assertEqual(int(color_cutout[9, 15, 3]), 0)
        self.assertGreater(int(color_cutout[9, 15, 0]), 130)
        self.assertLess(int(color_cutout[9, 15, 1]), 120)

        canvas, meta = build_person_canvas(cutout, canvas_size=512)
        self.assertEqual(canvas.shape, (512, 512, 4))
        self.assertTrue(meta["visible"])
        self.assertGreater(meta["fill"], 0.9)
        self.assertAlmostEqual(meta["aspect"], 30.0 / 60.0, places=2)

        direct_canvas, direct_meta = build_person_canvas_from_frame(
            frame_bgr=np.full((100, 120, 3), (30, 20, 10), dtype=np.uint8),
            segmentation_masks=[_FakeMask(mask)],
            allowed_indices=[0],
            threshold=0.5,
            feather_px=0,
            canvas_size=512,
        )
        self.assertEqual(direct_canvas.shape, (512, 512, 4))
        self.assertEqual(direct_meta, meta)
        self.assertTrue(np.array_equal(direct_canvas, canvas))

        rgba_inplace = rgba_full.copy()
        result_inplace = build_cutout_rgba(
            rgba_inplace,
            [_FakeMask(mask)],
            [0],
            0.5,
            feather_px=0,
            inplace=True,
        )
        self.assertIs(result_inplace, rgba_inplace)
        self.assertTrue(np.array_equal(result_inplace, cutout))

        with tempfile.TemporaryDirectory() as tmp:
            raw = Path(tmp) / "frame.raw"
            tmp_f = Path(tmp) / "frame.tmp"
            write_shm_frame(canvas, raw, tmp_f)
            self.assertTrue(raw.is_file())
            self.assertFalse(tmp_f.exists())
            self.assertEqual(raw.stat().st_size, 512 * 512 * 4)

            sequence = Path(tmp) / "frame.seq"
            next_sequence = write_shm_sequence(sequence)
            self.assertEqual(sequence.read_text(encoding="ascii").strip(), "1")
            finish_shm_sequence(sequence, next_sequence)
            self.assertEqual(sequence.read_text(encoding="ascii").strip(), "2")


class TestNetwork(unittest.TestCase):
    def test_udp_roundtrip(self) -> None:
        recv_sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        recv_sock.bind(("127.0.0.1", 0))
        recv_sock.setblocking(False)
        port = recv_sock.getsockname()[1]

        sender = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        ui = UnifiedARState(1280, 720, start_empty_calib=False)

        try:
            sender.sendto(b"ACTO_2", ("127.0.0.1", port))
            sender.sendto(b"CALIB", ("127.0.0.1", port))
            poll_udp_commands(recv_sock, ui)
            self.assertEqual(ui.acto, 2)
            self.assertTrue(ui.pending_send_calib)

            send_udp_payload(
                sender,
                ("127.0.0.1", port),
                acto=2,
                poses_payload=[{"id": 0, "state": STATE_IDLE, "in_zone": True}],
                udp_format="json",
                person_meta={"visible": True, "fill": 0.9, "aspect": 0.4},
            )
            data, _ = recv_sock.recvfrom(4096)
            decoded = json.loads(data.decode("utf-8"))
            self.assertEqual(decoded["acto"], 2)
            self.assertEqual(decoded["person"]["visible"], True)
        finally:
            sender.close()
            recv_sock.close()


class TestUIAndCLI(unittest.TestCase):
    def test_ui_state_focal_and_invalid_quad(self) -> None:
        ui = UnifiedARState(1280, 720, start_empty_calib=False)
        self.assertIsNotNone(ui.calib_data)
        self.assertIsNotNone(ui.h_matrix)

        prev_focal = ui.focal_px
        ui.adjust_focal(1.05)
        self.assertTrue(ui.focal_manual)
        self.assertIsNotNone(ui.focal_px)
        assert prev_focal is not None and ui.focal_px is not None
        self.assertGreater(ui.focal_px, prev_focal)

        px = ui.pct_to_pixel(50.0, 50.0)
        self.assertIsNotNone(px)
        assert px is not None
        mapped = ui.pixel_to_map(float(px[0]), float(px[1]))
        self.assertIsNotNone(mapped)

        old_points = [point.copy() for point in ui.points]
        ui.set_frame_size(1920, 1080)
        self.assertEqual((ui.width, ui.height), (1920, 1080))
        for before, after in zip(old_points, ui.points):
            self.assertAlmostEqual(after[0], before[0] * 1.5)
            self.assertAlmostEqual(after[1], before[1] * 1.5)

        # Dragging into a self-intersecting bowtie must clear stale calibration.
        ui.points[1], ui.points[2] = ui.points[2], ui.points[1]
        ui.recalculate_calibration()
        self.assertIsNone(ui.calib_data)
        self.assertIsNone(ui.h_matrix)

    def test_cli_parse_args_and_sim_capture(self) -> None:
        args = parse_args(["--sim", "--headless", "--acto", "2"])
        self.assertTrue(args.sim)
        self.assertTrue(args.headless)
        self.assertEqual(args.acto, 2)
        self.assertFalse(args.keep_act2_full_cutouts)
        self.assertIsNone(args.width)
        self.assertIsNone(args.height)
        self.assertIsNone(args.ask_camera)

        auto_args = parse_args(["--sim", "--auto-camera"])
        self.assertFalse(auto_args.ask_camera)
        fixed_args = parse_args(["--width", "1920", "--height", "1080"])
        self.assertEqual((fixed_args.width, fixed_args.height), (1920, 1080))
        self.assertEqual(fixed_args.threshold, 0.58)
        self.assertEqual(fixed_args.feather, 1)

        sim = SimCameraCapture(320, 240, fps=60)
        self.assertTrue(sim.isOpened())
        ok, frame = sim.read()
        self.assertTrue(ok)
        self.assertIsNotNone(frame)
        assert frame is not None
        self.assertEqual(frame.shape, (240, 320, 3))
        sim.release()
        self.assertFalse(sim.isOpened())


if __name__ == "__main__":
    unittest.main()
