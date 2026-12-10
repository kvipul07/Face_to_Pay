"""
Unit tests for BiometricPipeline.

These tests use synthetic images (no real faces or GPU needed) to verify
that every public method handles edge cases, bad inputs, and threshold
boundaries correctly.

Run:  pytest backend/tests/test_face_pipeline.py -v
"""

from __future__ import annotations

import uuid
from unittest.mock import MagicMock, patch

import cv2
import numpy as np
import pytest

from backend.face_pipeline import BiometricPipeline, PipelineConfig


# ────────────────────────────────────────────────────────────
# Fixtures
# ────────────────────────────────────────────────────────────

@pytest.fixture
def pipe() -> BiometricPipeline:
    """Pipeline with InsightFace intentionally unavailable (Haar fallback)."""
    with patch("backend.face_pipeline.BiometricPipeline._load_models"):
        p = BiometricPipeline.__new__(BiometricPipeline)
        p.cfg = PipelineConfig()
        p._app = None
        p._model_ready = False
        return p


@pytest.fixture
def good_frame() -> np.ndarray:
    """640×480 BGR frame with moderate intensity and sharp edges."""
    frame = np.random.randint(60, 200, (480, 640, 3), dtype=np.uint8)
    # Add sharp edges to pass blur check
    cv2.rectangle(frame, (100, 100), (300, 300), (255, 255, 255), 2)
    cv2.rectangle(frame, (150, 150), (250, 250), (0, 0, 0), 2)
    for i in range(10):
        y = 120 + i * 15
        cv2.line(frame, (110, y), (290, y), (255, 0, 0), 1)
    return frame


@pytest.fixture
def dark_frame() -> np.ndarray:
    """A nearly black 640×480 frame."""
    return np.full((480, 640, 3), 10, dtype=np.uint8)


@pytest.fixture
def bright_frame() -> np.ndarray:
    """A nearly white 640×480 frame."""
    return np.full((480, 640, 3), 245, dtype=np.uint8)


@pytest.fixture
def blurry_frame() -> np.ndarray:
    """A heavily blurred frame."""
    frame = np.random.randint(60, 200, (480, 640, 3), dtype=np.uint8)
    return cv2.GaussianBlur(frame, (51, 51), 0)


@pytest.fixture
def small_frame() -> np.ndarray:
    """Frame below minimum resolution."""
    return np.random.randint(0, 255, (100, 100, 3), dtype=np.uint8)


def _make_embedding(dim: int = 512, seed: int = 42) -> np.ndarray:
    rng = np.random.RandomState(seed)
    v = rng.randn(dim).astype(np.float32)
    return v / np.linalg.norm(v)


# ────────────────────────────────────────────────────────────
# 1. check_image_quality
# ────────────────────────────────────────────────────────────

class TestCheckImageQuality:

    def test_none_frame(self, pipe: BiometricPipeline) -> None:
        ok, reason = pipe.check_image_quality(None)  # type: ignore[arg-type]
        assert ok is False
        assert "empty" in reason.lower() or "valid" in reason.lower()

    def test_empty_array(self, pipe: BiometricPipeline) -> None:
        ok, reason = pipe.check_image_quality(np.array([]))
        assert ok is False

    def test_low_resolution(self, pipe: BiometricPipeline, small_frame: np.ndarray) -> None:
        ok, reason = pipe.check_image_quality(small_frame)
        assert ok is False
        assert "resolution" in reason.lower()

    def test_underexposed(self, pipe: BiometricPipeline, dark_frame: np.ndarray) -> None:
        ok, reason = pipe.check_image_quality(dark_frame)
        assert ok is False
        assert "underexposed" in reason.lower() or "dark" in reason.lower()

    def test_overexposed(self, pipe: BiometricPipeline, bright_frame: np.ndarray) -> None:
        ok, reason = pipe.check_image_quality(bright_frame)
        assert ok is False
        assert "overexposed" in reason.lower() or "blown" in reason.lower()

    def test_blurry(self, pipe: BiometricPipeline, blurry_frame: np.ndarray) -> None:
        ok, reason = pipe.check_image_quality(blurry_frame)
        assert ok is False
        assert "blur" in reason.lower()

    def test_good_frame_passes(self, pipe: BiometricPipeline, good_frame: np.ndarray) -> None:
        ok, reason = pipe.check_image_quality(good_frame)
        assert ok is True
        assert "OK" in reason

    def test_webcam_soft_frame_passes(self, pipe: BiometricPipeline) -> None:
        """Typical webcam frame (Laplacian variance ~15-25) should pass quality check."""
        rng = np.random.RandomState(42)
        frame = rng.randint(60, 200, (480, 640, 3), dtype=np.uint8)
        soft = cv2.GaussianBlur(frame, (7, 7), 0)
        lap = float(cv2.Laplacian(cv2.cvtColor(soft, cv2.COLOR_BGR2GRAY), cv2.CV_64F).var())
        assert 10.0 <= lap < 30.0
        ok, reason = pipe.check_image_quality(soft)
        assert ok is True, reason

    def test_portrait_bokeh_background_passes(self, pipe: BiometricPipeline) -> None:
        """Portrait with smooth background and sharp central subject should pass."""
        frame = np.full((480, 640, 3), 140, dtype=np.uint8)
        cv2.rectangle(frame, (240, 160), (400, 320), (60, 60, 60), 2)
        for y in range(175, 310, 12):
            cv2.line(frame, (255, y), (385, y), (200, 200, 200), 1)
        ok, reason = pipe.check_image_quality(frame)
        assert ok is True, reason

    def test_grayscale_input(self, pipe: BiometricPipeline) -> None:
        """Grayscale frames (2-D arrays) should also work."""
        gray = np.random.randint(60, 200, (480, 640), dtype=np.uint8)
        cv2.rectangle(gray, (100, 100), (300, 300), 255, 2)
        for i in range(10):
            cv2.line(gray, (110, 120 + i * 15), (290, 120 + i * 15), 200, 1)
        ok, _ = pipe.check_image_quality(gray)
        assert ok is True


# ────────────────────────────────────────────────────────────
# 2. detect_and_check_liveness
# ────────────────────────────────────────────────────────────

class TestDetectAndCheckLiveness:

    def test_none_frame(self, pipe: BiometricPipeline) -> None:
        ok, meta = pipe.detect_and_check_liveness(None)  # type: ignore[arg-type]
        assert ok is False
        assert meta["face_count"] == 0
        assert "invalid" in meta["reason"].lower()

    def test_no_face_detected(self, pipe: BiometricPipeline) -> None:
        """A plain white frame should yield 0 faces."""
        frame = np.full((480, 640, 3), 200, dtype=np.uint8)
        ok, meta = pipe.detect_and_check_liveness(frame)
        assert ok is False
        assert meta["face_count"] == 0
        assert "no face" in meta["reason"].lower()

    def test_multiple_faces_rejected(self, pipe: BiometricPipeline) -> None:
        """Patch Haar to return 2 detections → must reject."""
        fake_dets = [(100, 100, 120, 120), (300, 100, 120, 120)]
        with patch.object(pipe, "_haar_detect", return_value=fake_dets):
            frame = np.random.randint(60, 200, (480, 640, 3), dtype=np.uint8)
            ok, meta = pipe.detect_and_check_liveness(frame)
        assert ok is False
        assert meta["face_count"] == 2
        assert "multiple" in meta["reason"].lower()

    def test_single_face_liveness_checks_run(self, pipe: BiometricPipeline) -> None:
        """Patch Haar to return 1 detection → liveness checks execute."""
        fake_dets = [(150, 100, 150, 180)]
        frame = np.random.randint(60, 200, (480, 640, 3), dtype=np.uint8)
        # Add texture to the face region to help pass anti-spoof
        cv2.rectangle(frame, (150, 100), (300, 280), (128, 128, 128), -1)
        for y in range(110, 270, 5):
            cv2.line(frame, (155, y), (295, y), (200, 200, 200), 1)

        with patch.object(pipe, "_haar_detect", return_value=fake_dets):
            ok, meta = pipe.detect_and_check_liveness(frame)

        # Even if liveness fails (synthetic image), the metadata should be populated
        assert meta["face_count"] == 1
        assert "freq_ratio" in meta
        assert "lbp_variance" in meta
        assert "laplacian_var" in meta

    def _mock_insight_face(
        self,
        *,
        pose=(0.0, 0.0, 0.0),
        det_score: float = 0.92,
        bbox=(200, 100, 400, 340),
    ) -> MagicMock:
        face = MagicMock()
        face.bbox = np.array(bbox, dtype=np.float32)
        face.det_score = det_score
        face.pose = np.array(pose, dtype=np.float32)
        face.aimg = None
        face.kps = None
        face.normed_embedding = _make_embedding(seed=11)
        lmk = np.zeros((106, 2), dtype=np.float32)
        lmk[35] = [245.0, 185.0]
        lmk[39] = [285.0, 185.0]
        lmk[89] = [315.0, 185.0]
        lmk[93] = [355.0, 185.0]
        face.landmark_2d_106 = lmk
        return face

    def test_closed_eyes_rejected(self, pipe: BiometricPipeline) -> None:
        """Closed eyes (uniform skin over eye sockets) must fail liveness."""
        frame = np.random.randint(135, 145, (480, 640, 3), dtype=np.uint8)
        # Keep textured face perimeter to pass texture checks while eyes remain closed skin
        for y in range(110, 330, 8):
            cv2.line(frame, (210, y), (225, y), (80, 80, 80), 1)
            cv2.line(frame, (375, y), (390, y), (80, 80, 80), 1)
        mock_face = self._mock_insight_face()
        pipe._model_ready = True
        pipe._app = MagicMock()
        pipe._app.get.return_value = [mock_face]

        ok, meta = pipe.detect_and_check_liveness(frame)
        assert ok is False
        assert "closed" in meta["reason"].lower()

    def test_open_eyes_pass(self, pipe: BiometricPipeline) -> None:
        """Open eyes (bright sclera flanking dark iris) pass eye-openness check."""
        frame = np.full((480, 640, 3), 140, dtype=np.uint8)
        for y in range(110, 330, 8):
            cv2.line(frame, (210, y), (225, y), (60, 60, 60), 2)
            cv2.line(frame, (375, y), (390, y), (60, 60, 60), 2)
        # Draw left & right open eyes: white sclera with dark central iris
        for cx in (265, 335):
            cv2.ellipse(frame, (cx, 185), (18, 8), 0, 0, 360, (235, 235, 235), -1)
            cv2.circle(frame, (cx, 185), 6, (25, 25, 25), -1)

        mock_face = self._mock_insight_face()
        pipe._model_ready = True
        pipe._app = MagicMock()
        pipe._app.get.return_value = [mock_face]

        ok, meta = pipe.detect_and_check_liveness(frame)
        assert ok is True, meta["reason"]
        assert meta["eye_open_min"] >= pipe.cfg.eye_openness_min_score

    def test_extreme_head_pose_rejected(self, pipe: BiometricPipeline) -> None:
        """Sideways head pose must fail liveness to protect matching accuracy."""
        frame = np.full((480, 640, 3), 140, dtype=np.uint8)
        for cx in (265, 335):
            cv2.ellipse(frame, (cx, 185), (18, 8), 0, 0, 360, (235, 235, 235), -1)
            cv2.circle(frame, (cx, 185), 6, (25, 25, 25), -1)
        mock_face = self._mock_insight_face(pose=(0.0, 48.0, 0.0))
        pipe._model_ready = True
        pipe._app = MagicMock()
        pipe._app.get.return_value = [mock_face]

        ok, meta = pipe.detect_and_check_liveness(frame)
        assert ok is False
        assert "angle" in meta["reason"].lower()

    def test_small_face_rejected(self, pipe: BiometricPipeline) -> None:
        """Tiny distant face bbox (< min_face_size) must be rejected."""
        frame = np.full((480, 640, 3), 140, dtype=np.uint8)
        mock_face = self._mock_insight_face(bbox=(200, 100, 240, 145))
        pipe._model_ready = True
        pipe._app = MagicMock()
        pipe._app.get.return_value = [mock_face]

        ok, meta = pipe.detect_and_check_liveness(frame)
        assert ok is False
        assert "too small" in meta["reason"].lower()


# ────────────────────────────────────────────────────────────
# 3. extract_embedding
# ────────────────────────────────────────────────────────────

class TestExtractEmbedding:

    def test_no_model_raises(self, pipe: BiometricPipeline) -> None:
        """Without InsightFace, extraction must raise RuntimeError."""
        face = np.random.randint(0, 255, (112, 112, 3), dtype=np.uint8)
        with pytest.raises(RuntimeError, match="not loaded"):
            pipe.extract_embedding(face)

    def test_none_input_raises(self, pipe: BiometricPipeline) -> None:
        pipe._model_ready = True
        pipe._app = MagicMock()
        with pytest.raises(ValueError, match="empty"):
            pipe.extract_embedding(None)  # type: ignore[arg-type]

    def test_successful_extraction(self, pipe: BiometricPipeline) -> None:
        """Mock InsightFace to return a known embedding."""
        raw = np.random.randn(512).astype(np.float32)
        mock_face = MagicMock()
        mock_face.normed_embedding = raw

        pipe._model_ready = True
        pipe._app = MagicMock()
        pipe._app.get.return_value = [mock_face]

        face = np.random.randint(0, 255, (112, 112, 3), dtype=np.uint8)
        emb = pipe.extract_embedding(face)

        assert emb.shape == (512,)
        assert emb.dtype == np.float32
        # Must be L2-normalised
        assert abs(np.linalg.norm(emb) - 1.0) < 1e-5

    def test_no_face_in_crop_raises(self, pipe: BiometricPipeline) -> None:
        pipe._model_ready = True
        pipe._app = MagicMock()
        pipe._app.get.return_value = []  # no detections

        face = np.random.randint(0, 255, (112, 112, 3), dtype=np.uint8)
        with pytest.raises(ValueError, match="No face"):
            pipe.extract_embedding(face)


# ────────────────────────────────────────────────────────────
# 4. find_best_match
# ────────────────────────────────────────────────────────────

class TestFindBestMatch:

    def test_empty_candidates(self, pipe: BiometricPipeline) -> None:
        query = _make_embedding()
        result = pipe.find_best_match(query, [])
        assert result is None

    def test_none_query(self, pipe: BiometricPipeline) -> None:
        result = pipe.find_best_match(None, [{"embedding": _make_embedding()}])  # type: ignore[arg-type]
        assert result is None

    def test_exact_match(self, pipe: BiometricPipeline) -> None:
        emb = _make_embedding(seed=7)
        candidates = [
            {"user_id": "u1", "display_name": "Alice", "embedding": emb.copy()},
        ]
        result = pipe.find_best_match(emb, candidates, threshold=0.99)
        assert result is not None
        assert result["user_id"] == "u1"
        assert abs(result["similarity"] - 1.0) < 1e-4

    def test_below_threshold(self, pipe: BiometricPipeline) -> None:
        q = _make_embedding(seed=1)
        c = _make_embedding(seed=999)  # unrelated vector
        candidates = [{"embedding": c, "user_id": "u2"}]
        result = pipe.find_best_match(q, candidates, threshold=0.99)
        assert result is None

    def test_best_of_multiple(self, pipe: BiometricPipeline) -> None:
        q = _make_embedding(seed=10)
        c1 = _make_embedding(seed=10)   # identical → sim ≈ 1.0
        c2 = _make_embedding(seed=20)   # different
        c3 = _make_embedding(seed=30)   # different

        candidates = [
            {"embedding": c2, "user_id": "u2"},
            {"embedding": c1, "user_id": "u1"},
            {"embedding": c3, "user_id": "u3"},
        ]
        result = pipe.find_best_match(q, candidates, threshold=0.5)
        assert result is not None
        assert result["user_id"] == "u1"

    def test_candidate_missing_embedding_skipped(self, pipe: BiometricPipeline) -> None:
        q = _make_embedding()
        candidates = [
            {"user_id": "bad", "embedding": None},
            {"user_id": "good", "embedding": q.copy()},
        ]
        result = pipe.find_best_match(q, candidates, threshold=0.5)
        assert result is not None
        assert result["user_id"] == "good"

    def test_incompatible_dimensions_skipped(self, pipe: BiometricPipeline) -> None:
        q = _make_embedding(dim=512)
        bad_emb = np.random.randn(256).astype(np.float32)
        candidates = [
            {"user_id": "wrong_dim", "embedding": bad_emb},
        ]
        result = pipe.find_best_match(q, candidates, threshold=0.5)
        assert result is None

    def test_2d_query_rejected(self, pipe: BiometricPipeline) -> None:
        q = np.random.randn(2, 512).astype(np.float32)
        result = pipe.find_best_match(q, [{"embedding": _make_embedding()}])
        assert result is None

    def test_ambiguous_close_candidates_rejected(self, pipe: BiometricPipeline) -> None:
        """Top-2 candidates within min_match_margin must be rejected as ambiguous."""
        q = _make_embedding(seed=10)
        noise1 = _make_embedding(seed=99)
        noise2 = _make_embedding(seed=100)
        c1 = q + 0.25 * noise1
        c1 = c1 / np.linalg.norm(c1)
        c2 = q + 0.27 * noise2
        c2 = c2 / np.linalg.norm(c2)

        result = pipe.find_best_match(
            q,
            [{"user_id": "u1", "embedding": c1}, {"user_id": "u2", "embedding": c2}],
            threshold=0.5,
        )
        assert result is None


# ────────────────────────────────────────────────────────────
# Private helpers
# ────────────────────────────────────────────────────────────

class TestPrivateHelpers:

    def test_safe_crop_clamps(self, pipe: BiometricPipeline) -> None:
        frame = np.zeros((100, 100, 3), dtype=np.uint8)
        crop = pipe._safe_crop(frame, -10, -10, 50, 50)
        assert crop is not None
        assert crop.shape == (50, 50, 3)

    def test_safe_crop_invalid(self, pipe: BiometricPipeline) -> None:
        frame = np.zeros((100, 100, 3), dtype=np.uint8)
        crop = pipe._safe_crop(frame, 200, 200, 300, 300)  # fully outside
        assert crop is None

    def test_frequency_energy_ratio_range(self) -> None:
        gray = np.random.randint(0, 255, (128, 128), dtype=np.uint8)
        ratio = BiometricPipeline._frequency_energy_ratio(gray)
        assert 0.0 <= ratio <= 1.0

    def test_lbp_variance_non_negative(self) -> None:
        gray = np.random.randint(0, 255, (128, 128), dtype=np.uint8)
        var = BiometricPipeline._lbp_variance(gray)
        assert var >= 0.0
