"""
Face-to-Pay · Biometric Pipeline
=================================

Production-grade face-detection, liveness-verification, embedding-extraction,
and template-matching module built on **OpenCV** and **InsightFace**.

Classes:
    BiometricPipeline   – stateful pipeline (loads models once, reuses across frames)

Typical usage:
    >>> pipe = BiometricPipeline()
    >>> ok, msg = pipe.check_image_quality(frame)
    >>> if ok:
    ...     live, meta = pipe.detect_and_check_liveness(frame)
    ...     if live:
    ...         emb = pipe.extract_embedding(meta["aligned_face"])
    ...         match = pipe.find_best_match(emb, stored_templates)

Author:  Face-to-Pay Engineering
Licence: MIT
"""

from __future__ import annotations

import logging
import math
import os
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

import cv2
import numpy as np

logger = logging.getLogger(__name__)

# ────────────────────────────────────────────────────────────
# Configuration dataclass
# ────────────────────────────────────────────────────────────

@dataclass(frozen=True)
class PipelineConfig:
    """Tuneable knobs for every stage of the pipeline."""

    # ── image-quality thresholds ─────────────────────────────
    min_resolution: Tuple[int, int] = (320, 240)          # (width, height)
    blur_laplacian_threshold: float = 8.0                  # variance below → blurry
    underexposure_threshold: float = 40.0                  # mean intensity below → dark
    overexposure_threshold: float = 220.0                  # mean intensity above → blown
    dark_pixel_ratio_limit: float = 0.50                   # >50 % pixels < 50 → underexposed
    bright_pixel_ratio_limit: float = 0.50                 # >50 % pixels > 230 → overexposed

    # ── face detection & pose ────────────────────────────────
    detection_model: str = field(
        default_factory=lambda: os.getenv("INSIGHTFACE_MODEL", "buffalo_l")
    )
    detection_ctx_id: int = 0                              # -1 = CPU, 0 = GPU:0
    detection_det_size: Tuple[int, int] = field(
        default_factory=lambda: (
            int(os.getenv("INSIGHTFACE_DET_SIZE", "640")),
            int(os.getenv("INSIGHTFACE_DET_SIZE", "640")),
        )
    )
    detection_det_thresh: float = 0.65                     # min face-detection confidence
    min_face_size: int = 80                                # min face bbox width/height (px)
    max_pose_yaw: float = 30.0                             # max horizontal head turn (deg)
    max_pose_pitch: float = 25.0                           # max vertical head tilt (deg)
    max_pose_roll: float = 25.0                            # max in-plane head tilt (deg)

    # ── liveness / anti-spoof / eye openness ─────────────────
    spoof_freq_threshold: float = 0.005                    # high-freq energy ratio floor
    spoof_lbp_variance_threshold: float = 12.0             # LBP texture variance floor
    spoof_laplacian_threshold: float = 8.0                 # face-crop blur threshold
    eye_openness_min_score: float = 0.030                  # min sclera-iris dip per eye
    eye_openness_mean_score: float = 0.045                 # min average dip across both eyes

    # ── embedding ────────────────────────────────────────────
    embedding_dim: int = 512

    # ── matching ─────────────────────────────────────────────
    match_threshold: float = 0.65                          # cosine-similarity floor
    min_match_margin: float = 0.05                         # min gap over 2nd-best match


# ────────────────────────────────────────────────────────────
# Pipeline
# ────────────────────────────────────────────────────────────

class BiometricPipeline:
    """End-to-end biometric pipeline: quality → liveness → embed → match.

    The class loads heavy models **once** at construction time and exposes
    four deterministic, fail-safe public methods — each returns a clear
    success/failure signal plus diagnostics so the caller never has to
    catch exceptions to handle normal "no-match" or "bad-frame" cases.

    Parameters
    ----------
    config : PipelineConfig, optional
        Override any threshold or model setting.
    """

    # ── construction ─────────────────────────────────────────

    def __init__(self, config: Optional[PipelineConfig] = None) -> None:
        self.cfg = config or PipelineConfig()
        self._app = None                 # lazy-loaded InsightFace FaceAnalysis
        self._model_ready: bool = False
        self._load_models()

    def _load_models(self) -> None:
        """Attempt to load InsightFace models; degrade gracefully."""
        try:
            import insightface                                      # type: ignore[import-untyped]
            from insightface.app import FaceAnalysis                # type: ignore[import-untyped]

            self._app = FaceAnalysis(
                name=self.cfg.detection_model,
                allowed_modules=["detection", "landmark_2d_106", "recognition"],
                providers=[
                    "CUDAExecutionProvider",
                    "CPUExecutionProvider",
                ],
            )
            self._app.prepare(
                ctx_id=self.cfg.detection_ctx_id,
                det_size=self.cfg.detection_det_size,
                det_thresh=self.cfg.detection_det_thresh,
            )
            self._model_ready = True
            logger.info(
                "InsightFace model '%s' loaded (det_size=%s, ctx=%d)",
                self.cfg.detection_model,
                self.cfg.detection_det_size,
                self.cfg.detection_ctx_id,
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning(
                "InsightFace unavailable (%s); pipeline will use OpenCV "
                "Haar cascades as a fallback (no embedding extraction).",
                exc,
            )
            self._model_ready = False

    @property
    def is_model_ready(self) -> bool:
        """Whether the full InsightFace model pack is loaded."""
        return self._model_ready

    # ────────────────────────────────────────────────────────
    # 1. IMAGE QUALITY
    # ────────────────────────────────────────────────────────

    def check_image_quality(
        self,
        frame: np.ndarray,
    ) -> Tuple[bool, str]:
        """Validate that *frame* meets minimum quality for biometric use.

        Checks performed (in order, short-circuits on first failure):
            1. Non-empty frame with ≥ 2 dimensions
            2. Minimum spatial resolution
            3. Underexposure via mean intensity + dark-pixel ratio
            4. Overexposure via mean intensity + bright-pixel ratio
            5. Blur via Laplacian variance

        Parameters
        ----------
        frame : np.ndarray
            BGR image (as returned by ``cv2.imread`` or a camera grab).

        Returns
        -------
        (passed, reason) : Tuple[bool, str]
            ``passed`` is ``True`` when the frame is usable; ``reason``
            is a human-readable diagnostic.
        """
        # -- sanity -------------------------------------------------------
        if frame is None or not isinstance(frame, np.ndarray) or frame.ndim < 2:
            return False, "Frame is empty or not a valid image array."

        h, w = frame.shape[:2]
        min_w, min_h = self.cfg.min_resolution

        # -- resolution ---------------------------------------------------
        if w < min_w or h < min_h:
            return (
                False,
                f"Resolution too low: {w}×{h} (minimum {min_w}×{min_h}).",
            )

        # -- convert to grayscale for intensity / blur analysis -----------
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY) if frame.ndim == 3 else frame

        # -- exposure (histogram) -----------------------------------------
        mean_intensity = float(np.mean(gray))
        dark_ratio = float(np.sum(gray < 50)) / gray.size
        bright_ratio = float(np.sum(gray > 230)) / gray.size

        if mean_intensity < self.cfg.underexposure_threshold:
            return (
                False,
                f"Underexposed: mean intensity {mean_intensity:.1f} "
                f"(threshold {self.cfg.underexposure_threshold}).",
            )
        if dark_ratio > self.cfg.dark_pixel_ratio_limit:
            return (
                False,
                f"Underexposed: {dark_ratio * 100:.0f}% of pixels are very dark.",
            )
        if mean_intensity > self.cfg.overexposure_threshold:
            return (
                False,
                f"Overexposed: mean intensity {mean_intensity:.1f} "
                f"(threshold {self.cfg.overexposure_threshold}).",
            )
        if bright_ratio > self.cfg.bright_pixel_ratio_limit:
            return (
                False,
                f"Overexposed: {bright_ratio * 100:.0f}% of pixels are blown out.",
            )

        # -- blur (Laplacian variance) ------------------------------------
        # Evaluate both full frame and central subject region so portraits with
        # smooth/bokeh backgrounds are not falsely rejected as blurry.
        laplacian_var = float(cv2.Laplacian(gray, cv2.CV_64F).var())
        cy1, cy2 = h // 4, (3 * h) // 4
        cx1, cx2 = w // 4, (3 * w) // 4
        center_gray = gray[cy1:cy2, cx1:cx2]
        if center_gray.size > 0:
            center_lap = float(cv2.Laplacian(center_gray, cv2.CV_64F).var())
            laplacian_var = max(laplacian_var, center_lap)
        if laplacian_var < self.cfg.blur_laplacian_threshold:
            return (
                False,
                f"Image too blurry: Laplacian variance {laplacian_var:.1f} "
                f"(threshold {self.cfg.blur_laplacian_threshold}).",
            )

        return True, "Image quality OK."

    # ────────────────────────────────────────────────────────
    # 2. FACE DETECTION + LIVENESS
    # ────────────────────────────────────────────────────────

    def detect_and_check_liveness(
        self,
        frame: np.ndarray,
    ) -> Tuple[bool, Dict[str, Any]]:
        """Detect exactly one face and run passive anti-spoof checks.

        Detection
        ---------
        Uses InsightFace (primary) or OpenCV Haar cascade (fallback).
        Fails immediately if **zero** or **more than one** face is found
        (multi-face → ambiguous recipient → security reject).

        Anti-Spoof (passive liveness)
        -----------------------------
        Three complementary heuristics applied to the detected face crop:

        * **Frequency analysis (DCT)** — printed photos & screens tend to
          have less high-frequency energy than live faces because printers
          smooth fine skin texture and screens add a moiré low-pass.
        * **Texture analysis (LBP variance)** — live skin has richer
          micro-texture than a flat printout.
        * **Sharpness (Laplacian)** — replay-attack frames captured off a
          screen are frequently softer than the original live feed.

        A face must pass **all three** checks to be considered live.

        Parameters
        ----------
        frame : np.ndarray
            BGR image.

        Returns
        -------
        (is_live, metadata) : Tuple[bool, dict]
            ``metadata`` always contains:
                - ``face_count``   : int
                - ``reason``       : str
            On success it also contains:
                - ``bbox``         : list[int]  — [x1, y1, x2, y2]
                - ``det_score``    : float
                - ``aligned_face`` : np.ndarray — 112×112 aligned crop (from InsightFace)
                - ``freq_ratio``   : float
                - ``lbp_variance`` : float
                - ``laplacian_var``: float
        """
        meta: Dict[str, Any] = {"face_count": 0, "reason": ""}

        if frame is None or not isinstance(frame, np.ndarray) or frame.ndim < 2:
            meta["reason"] = "Invalid frame."
            return False, meta

        # ── detect ──────────────────────────────────────────
        faces: list = []
        aligned_face: Optional[np.ndarray] = None

        if self._model_ready and self._app is not None:
            try:
                faces = self._app.get(frame)
            except Exception as exc:  # noqa: BLE001
                logger.error("InsightFace detection error: %s", exc)
                meta["reason"] = f"Detection model error: {exc}"
                return False, meta
        else:
            # Haar-cascade fallback (no alignment / embedding)
            faces = self._haar_detect(frame)

        meta["face_count"] = len(faces)

        if len(faces) == 0:
            meta["reason"] = "No face detected in the frame."
            return False, meta

        if len(faces) > 1:
            meta["reason"] = (
                f"Multiple faces detected ({len(faces)}). "
                "Exactly one face is required for recipient discovery."
            )
            return False, meta

        # ── extract face crop ───────────────────────────────
        face = faces[0]
        if self._model_ready:
            # InsightFace Face object
            bbox = face.bbox.astype(int).tolist()
            det_score = float(face.det_score)
            normed_emb = getattr(face, "normed_embedding", None)
            if isinstance(normed_emb, np.ndarray) and normed_emb.shape == (self.cfg.embedding_dim,):
                e = normed_emb.astype(np.float32)
                e_norm = float(np.linalg.norm(e))
                if e_norm > 1e-10:
                    meta["embedding"] = e / e_norm

            # True 5-point similarity-aligned 112x112 crop for recognition
            aligned_img = getattr(face, "aimg", None)
            if aligned_img is None and getattr(face, "kps", None) is not None:
                try:
                    from insightface.utils import face_align  # type: ignore[import-untyped]
                    aligned_img = face_align.norm_crop(frame, face.kps, image_size=112)
                except Exception:  # noqa: BLE001
                    aligned_img = None
            if aligned_img is None:
                x1, y1, x2, y2 = bbox
                aligned_img = self._safe_crop(frame, x1, y1, x2, y2)
        else:
            # Haar fallback: face is (x, y, w, h)
            x, y, fw, fh = face
            bbox = [int(x), int(y), int(x + fw), int(y + fh)]
            det_score = 1.0  # Haar doesn't give confidence
            aligned_img = self._safe_crop(frame, *bbox)

        meta["bbox"] = bbox
        meta["det_score"] = det_score

        if aligned_img is not None:
            meta["aligned_face"] = aligned_img

        # ── anti-spoof + pose + eye-openness checks ────────
        x1, y1, x2, y2 = bbox
        face_w = x2 - x1
        face_h = y2 - y1
        if face_w < self.cfg.min_face_size or face_h < self.cfg.min_face_size:
            meta["reason"] = (
                f"Face too small ({face_w}×{face_h} px, minimum {self.cfg.min_face_size}×{self.cfg.min_face_size}). "
                "Move closer to the camera."
            )
            return False, meta

        if det_score < self.cfg.detection_det_thresh:
            meta["reason"] = (
                f"Low face detection confidence ({det_score:.2f} < {self.cfg.detection_det_thresh:.2f}). "
                "Improve lighting and face the camera."
            )
            return False, meta

        face_crop = self._safe_crop(frame, x1, y1, x2, y2)
        if face_crop is None or face_crop.size == 0:
            meta["reason"] = "Failed to extract face region from frame."
            return False, meta

        gray_crop = cv2.cvtColor(face_crop, cv2.COLOR_BGR2GRAY) if face_crop.ndim == 3 else face_crop

        # Check 1: DCT frequency analysis
        freq_ratio = self._frequency_energy_ratio(gray_crop)
        meta["freq_ratio"] = freq_ratio

        # Check 2: LBP texture variance
        lbp_var = self._lbp_variance(gray_crop)
        meta["lbp_variance"] = lbp_var

        # Check 3: Laplacian sharpness of face crop
        lap_var = float(cv2.Laplacian(gray_crop, cv2.CV_64F).var())
        meta["laplacian_var"] = lap_var

        # ── verdict ─────────────────────────────────────────
        fail_reasons: list[str] = []

        if self._model_ready:
            # Check 4: Frontal head pose gate (improves matching accuracy & eye visibility)
            pose = getattr(face, "pose", None)
            if pose is not None and len(pose) >= 3:
                pitch, yaw, roll = float(pose[0]), float(pose[1]), float(pose[2])
                meta["pose"] = [round(pitch, 1), round(yaw, 1), round(roll, 1)]
                if (
                    abs(yaw) > self.cfg.max_pose_yaw
                    or abs(pitch) > self.cfg.max_pose_pitch
                    or abs(roll) > self.cfg.max_pose_roll
                ):
                    fail_reasons.append(
                        f"Please look directly at the camera (head angle yaw={yaw:.0f}°, pitch={pitch:.0f}°, roll={roll:.0f}°)."
                    )
            else:
                kps = getattr(face, "kps", None)
                if kps is not None and len(kps) >= 3:
                    le = np.asarray(kps[0], dtype=np.float32)
                    re = np.asarray(kps[1], dtype=np.float32)
                    nose = np.asarray(kps[2], dtype=np.float32)
                    eye_vec = re - le
                    eye_dist = float(np.linalg.norm(eye_vec))
                    if eye_dist > 1e-4:
                        roll = float(math.degrees(math.atan2(float(eye_vec[1]), float(eye_vec[0]))))
                        unit_eye = eye_vec / eye_dist
                        proj_l = float(np.dot(nose - le, unit_eye))
                        proj_r = float(np.dot(re - nose, unit_eye))
                        yaw_asym = abs(proj_l - proj_r) / eye_dist
                        meta["pose_kps"] = {"roll": round(roll, 1), "yaw_asym": round(yaw_asym, 3)}
                        if abs(roll) > self.cfg.max_pose_roll or yaw_asym > 0.60:
                            fail_reasons.append(
                                "Please look directly at the camera (head turned or tilted too far)."
                            )

            # Check 5: Both eyes open (rejects closed eyes, winking, or obscured eyes)
            eye_ok, eye_meta = self._check_eyes_open(frame, face, bbox)
            meta.update(eye_meta)
            if not eye_ok:
                fail_reasons.append(
                    "Eyes appear closed — please keep both eyes open and look directly at the camera."
                )

        if freq_ratio < self.cfg.spoof_freq_threshold:
            fail_reasons.append(
                f"Low high-frequency energy ({freq_ratio:.3f} < "
                f"{self.cfg.spoof_freq_threshold}) — possible print/screen."
            )

        if lbp_var < self.cfg.spoof_lbp_variance_threshold:
            fail_reasons.append(
                f"Low LBP texture variance ({lbp_var:.2f} < "
                f"{self.cfg.spoof_lbp_variance_threshold}) — flat surface."
            )

        if lap_var < self.cfg.spoof_laplacian_threshold:
            fail_reasons.append(
                f"Face crop too blurry ({lap_var:.1f} < "
                f"{self.cfg.spoof_laplacian_threshold}) — possible replay."
            )

        if fail_reasons:
            meta["reason"] = "Liveness check failed: " + "; ".join(fail_reasons)
            return False, meta

        meta["reason"] = "Live face verified."
        return True, meta

    # ────────────────────────────────────────────────────────
    # 3. EMBEDDING EXTRACTION
    # ────────────────────────────────────────────────────────

    def extract_embedding(
        self,
        face_img: np.ndarray,
    ) -> np.ndarray:
        """Extract and L2-normalise a 512-d facial embedding.

        Parameters
        ----------
        face_img : np.ndarray
            A BGR face crop — ideally the ``aligned_face`` from
            :meth:`detect_and_check_liveness` (112×112 aligned).
            If larger, the image is resized internally.

        Returns
        -------
        np.ndarray
            Unit-length float32 vector of shape ``(512,)``.

        Raises
        ------
        RuntimeError
            If the InsightFace model is not loaded.
        ValueError
            If no face can be found in the supplied crop.
        """
        if not self._model_ready or self._app is None:
            raise RuntimeError(
                "InsightFace model is not loaded; embedding extraction "
                "requires a full model pack (e.g. 'buffalo_l')."
            )

        if face_img is None or not isinstance(face_img, np.ndarray) or face_img.size == 0:
            raise ValueError("face_img is empty or not a valid array.")

        # Direct recognition inference when given an already-aligned 112x112 crop
        app_models = getattr(self._app, "models", None)
        if (
            face_img.shape[:2] == (112, 112)
            and isinstance(app_models, dict)
            and "recognition" in app_models
        ):
            try:
                feat = app_models["recognition"].get_feat(face_img)
                raw_embedding = np.asarray(feat).reshape(-1)
            except Exception as exc:
                raise RuntimeError(f"Embedding extraction failed: {exc}") from exc
        else:
            try:
                faces = self._app.get(face_img)
            except Exception as exc:
                raise RuntimeError(f"Embedding extraction failed: {exc}") from exc

            if not faces:
                raise ValueError(
                    "No face detected in the supplied crop. "
                    "Ensure the image contains a clearly visible face."
                )

            # Use the first (highest-confidence) detection
            raw_embedding = faces[0].normed_embedding

        # Validate dimensionality
        if raw_embedding.shape != (self.cfg.embedding_dim,):
            logger.warning(
                "Unexpected embedding dim %s (expected %d); reshaping.",
                raw_embedding.shape,
                self.cfg.embedding_dim,
            )

        # L2-normalise (InsightFace usually returns normalised vectors,
        # but we enforce it to guarantee cosine-similarity correctness)
        embedding = raw_embedding.astype(np.float32)
        norm = float(np.linalg.norm(embedding))
        if norm < 1e-10:
            raise ValueError(
                "Degenerate embedding (near-zero norm); the face crop "
                "may be corrupt or adversarially crafted."
            )
        embedding = embedding / norm

        return embedding

    # ────────────────────────────────────────────────────────
    # 4. TEMPLATE MATCHING
    # ────────────────────────────────────────────────────────

    def find_best_match(
        self,
        query_embedding: np.ndarray,
        candidate_templates: List[Dict[str, Any]],
        threshold: Optional[float] = None,
    ) -> Optional[Dict[str, Any]]:
        """Find the best-matching enrolled template via cosine similarity.

        Parameters
        ----------
        query_embedding : np.ndarray
            Unit-length float32 vector of shape ``(512,)`` (from
            :meth:`extract_embedding`).
        candidate_templates : list[dict]
            Each dict **must** contain an ``"embedding"`` key whose value
            is an ``np.ndarray`` of the same dimensionality.  All other
            keys (``user_id``, ``display_name``, …) are passed through
            unchanged in the result.
        threshold : float, optional
            Cosine-similarity floor.  Defaults to
            ``self.cfg.match_threshold`` (0.65).

        Returns
        -------
        dict | None
            The best-matching template dict **augmented** with a
            ``"similarity"`` key, or ``None`` if no candidate meets the
            threshold.
        """
        if threshold is None:
            threshold = self.cfg.match_threshold

        # ── input validation ────────────────────────────────
        if query_embedding is None or not isinstance(query_embedding, np.ndarray):
            logger.error("query_embedding is not a valid ndarray.")
            return None

        if query_embedding.ndim != 1:
            logger.error("query_embedding must be 1-D (got shape %s).", query_embedding.shape)
            return None

        if not candidate_templates:
            logger.info("Empty candidate list — no match possible.")
            return None

        # Normalise query (defensive)
        q = query_embedding.astype(np.float64)
        q_norm = np.linalg.norm(q)
        if q_norm < 1e-10:
            logger.error("Degenerate query embedding (near-zero norm).")
            return None
        q = q / q_norm

        # ── scan candidates ─────────────────────────────────
        best_sim: float = -1.0
        second_best_sim: float = -1.0
        best_candidate: Optional[Dict[str, Any]] = None

        for idx, tpl in enumerate(candidate_templates):
            emb = tpl.get("embedding")
            if emb is None or not isinstance(emb, np.ndarray):
                logger.warning("Candidate %d has no valid 'embedding'; skipping.", idx)
                continue

            if emb.ndim != 1 or emb.shape[0] != q.shape[0]:
                logger.warning(
                    "Candidate %d embedding shape %s incompatible with query %s; skipping.",
                    idx,
                    emb.shape,
                    q.shape,
                )
                continue

            c = emb.astype(np.float64)
            c_norm = np.linalg.norm(c)
            if c_norm < 1e-10:
                continue
            c = c / c_norm

            similarity = float(np.dot(q, c))

            if similarity > best_sim:
                second_best_sim = best_sim
                best_sim = similarity
                best_candidate = tpl
            elif similarity > second_best_sim:
                second_best_sim = similarity

        # ── threshold & ambiguity gate ───────────────────────
        if best_candidate is None or best_sim < threshold:
            logger.info(
                "No match above threshold %.3f (best similarity: %.4f).",
                threshold,
                best_sim if best_sim > -1.0 else 0.0,
            )
            return None

        if second_best_sim > -1.0 and (best_sim - second_best_sim) < self.cfg.min_match_margin:
            logger.info(
                "Ambiguous match rejected: best=%.4f, second=%.4f, margin=%.4f < %.4f.",
                best_sim,
                second_best_sim,
                best_sim - second_best_sim,
                self.cfg.min_match_margin,
            )
            return None

        # Return a copy with similarity attached
        result = {**best_candidate, "similarity": round(best_sim, 6)}
        logger.info(
            "Match found: similarity %.4f (threshold %.3f).",
            best_sim,
            threshold,
        )
        return result

    def find_duplicate_match(
        self,
        query_embedding: np.ndarray,
        candidate_templates: List[Dict[str, Any]],
        threshold: Optional[float] = None,
    ) -> Optional[Dict[str, Any]]:
        """Check whether *query_embedding* already matches any enrolled template.

        Unlike :meth:`find_best_match`, this intentionally skips the
        second-best ambiguity margin so that a duplicate face is still caught
        even if legacy records contain multiple similar templates.
        """
        if threshold is None:
            threshold = self.cfg.match_threshold
        if (
            query_embedding is None
            or not isinstance(query_embedding, np.ndarray)
            or query_embedding.ndim != 1
            or not candidate_templates
        ):
            return None

        q = query_embedding.astype(np.float64)
        q_norm = np.linalg.norm(q)
        if q_norm < 1e-10:
            return None
        q = q / q_norm

        best_sim = -1.0
        best_candidate: Optional[Dict[str, Any]] = None
        for tpl in candidate_templates:
            emb = tpl.get("embedding")
            if emb is None or not isinstance(emb, np.ndarray):
                continue
            if emb.ndim != 1 or emb.shape[0] != q.shape[0]:
                continue
            c = emb.astype(np.float64)
            c_norm = np.linalg.norm(c)
            if c_norm < 1e-10:
                continue
            sim = float(np.dot(q, c / c_norm))
            if sim > best_sim:
                best_sim = sim
                best_candidate = tpl

        if best_candidate is None or best_sim < threshold:
            return None
        return {**best_candidate, "similarity": round(best_sim, 6)}

    # ────────────────────────────────────────────────────────
    # Private helpers
    # ────────────────────────────────────────────────────────

    @staticmethod
    def _extract_eye_patch(
        frame: np.ndarray,
        p_left: np.ndarray,
        p_right: np.ndarray,
        out_w: int = 40,
        out_h: int = 16,
    ) -> Optional[np.ndarray]:
        """Warp an eye region horizontally between its two corners."""
        v_src = p_right - p_left
        len_src = float(np.linalg.norm(v_src))
        if len_src < 4.0:
            return None
        scale = (out_w - 8.0) / len_src
        ang = float(-np.arctan2(v_src[1], v_src[0]))
        c, s = math.cos(ang) * scale, math.sin(ang) * scale
        tx = 4.0 - (c * float(p_left[0]) - s * float(p_left[1]))
        ty = (out_h / 2.0) - (s * float(p_left[0]) + c * float(p_left[1]))
        mat = np.array([[c, -s, tx], [s, c, ty]], dtype=np.float32)
        return cv2.warpAffine(
            frame,
            mat,
            (out_w, out_h),
            flags=cv2.INTER_LINEAR,
            borderMode=cv2.BORDER_REPLICATE,
        )

    @staticmethod
    def _eye_open_score(patch_bgr: Optional[np.ndarray], cheek_med: float) -> float:
        """Measure sclera-iris-sclera horizontal U-dip normalised by skin brightness."""
        if patch_bgr is None or patch_bgr.size == 0:
            return 0.0
        gray = cv2.cvtColor(patch_bgr, cv2.COLOR_BGR2GRAY).astype(np.float32) if patch_bgr.ndim == 3 else patch_bgr.astype(np.float32)
        slit = gray[4:12, 6:34]
        if slit.shape[0] < 6 or slit.shape[1] < 24:
            return 0.0
        prof = np.mean(slit[1:7, :], axis=0)
        left_flank = float(np.percentile(prof[:9], 75))
        right_flank = float(np.percentile(prof[-9:], 75))
        mid_min = float(np.min(prof[7:21]))
        u_dip = min(left_flank, right_flank) - mid_min
        return u_dip / max(cheek_med, 30.0)

    def _check_eyes_open(
        self,
        frame: np.ndarray,
        face: Any,
        bbox: List[int],
    ) -> Tuple[bool, Dict[str, Any]]:
        """Verify both eyes are open using eye-corner-aligned iris/sclera contrast."""
        lmk = getattr(face, "landmark_2d_106", None)
        if lmk is None or len(lmk) < 94:
            return False, {"eye_open_left": 0.0, "eye_open_right": 0.0, "eye_open_min": 0.0}

        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY) if frame.ndim == 3 else frame
        x1, y1, x2, y2 = bbox
        h_img, w_img = gray.shape[:2]
        cy1 = max(0, y1 + int((y2 - y1) * 0.55))
        cy2 = min(h_img, y1 + int((y2 - y1) * 0.75))
        cx1 = max(0, x1 + int((x2 - x1) * 0.20))
        cx2 = min(w_img, x1 + int((x2 - x1) * 0.80))
        cheek = gray[cy1:cy2, cx1:cx2]
        cheek_med = float(np.median(cheek)) if cheek.size else 128.0

        patch_l = self._extract_eye_patch(frame, np.asarray(lmk[35]), np.asarray(lmk[39]))
        patch_r = self._extract_eye_patch(frame, np.asarray(lmk[89]), np.asarray(lmk[93]))
        score_l = self._eye_open_score(patch_l, cheek_med)
        score_r = self._eye_open_score(patch_r, cheek_med)
        min_score = min(score_l, score_r)
        mean_score = (score_l + score_r) / 2.0

        eye_meta = {
            "eye_open_left": round(score_l, 4),
            "eye_open_right": round(score_r, 4),
            "eye_open_min": round(min_score, 4),
        }
        is_open = (
            min_score >= self.cfg.eye_openness_min_score
            and mean_score >= self.cfg.eye_openness_mean_score
        )
        return is_open, eye_meta

    @staticmethod
    def _safe_crop(
        frame: np.ndarray,
        x1: int,
        y1: int,
        x2: int,
        y2: int,
    ) -> Optional[np.ndarray]:
        """Clamp bbox to frame bounds and return the crop, or None."""
        h, w = frame.shape[:2]
        x1 = max(0, int(x1))
        y1 = max(0, int(y1))
        x2 = min(w, int(x2))
        y2 = min(h, int(y2))
        if x2 <= x1 or y2 <= y1:
            return None
        return frame[y1:y2, x1:x2].copy()

    @staticmethod
    def _frequency_energy_ratio(gray: np.ndarray) -> float:
        """Compute the ratio of high-frequency energy via 2-D DCT.

        Live faces exhibit richer high-frequency texture (pores, fine
        wrinkles) compared to printed photos or screen replays which
        lose detail through the capture → print/display → re-capture
        pipeline.

        Returns a value in [0, 1]; higher = more high-frequency content.
        """
        try:
            # Resize to fixed size for consistent analysis
            resized = cv2.resize(gray, (128, 128), interpolation=cv2.INTER_AREA)
            f32 = np.float32(resized)

            # 2-D DCT
            dct = cv2.dct(f32)

            # Total energy (excluding DC component)
            total_energy = float(np.sum(np.abs(dct))) - abs(float(dct[0, 0]))
            if total_energy < 1e-10:
                return 0.0

            # High-frequency energy: bottom-right quadrant
            h, w = dct.shape
            hf_energy = float(np.sum(np.abs(dct[h // 2 :, w // 2 :])))

            return hf_energy / total_energy
        except Exception:  # noqa: BLE001
            logger.warning("DCT frequency analysis failed; returning 0.")
            return 0.0

    @staticmethod
    def _lbp_variance(gray: np.ndarray) -> float:
        """Compute variance of a simplified Local Binary Pattern (LBP).

        A flat printed surface produces a much more uniform LBP
        histogram (lower variance) than real skin with its natural
        micro-texture variability.

        Uses the 8-neighbour ring at radius 1.
        """
        try:
            resized = cv2.resize(gray, (128, 128), interpolation=cv2.INTER_AREA)
            rows, cols = resized.shape
            if rows < 3 or cols < 3:
                return 0.0

            # Offsets for 8 neighbours (clockwise from top-left)
            offsets = [
                (-1, -1), (-1, 0), (-1, 1),
                ( 0,  1), ( 1, 1), ( 1, 0),
                ( 1, -1), ( 0, -1),
            ]

            center = resized[1:-1, 1:-1].astype(np.int16)
            lbp = np.zeros_like(center, dtype=np.uint8)

            for bit, (dy, dx) in enumerate(offsets):
                neighbour = resized[
                    1 + dy : rows - 1 + dy,
                    1 + dx : cols - 1 + dx,
                ].astype(np.int16)
                lbp |= ((neighbour >= center).astype(np.uint8)) << bit

            return float(np.var(lbp))
        except Exception:  # noqa: BLE001
            logger.warning("LBP variance computation failed; returning 0.")
            return 0.0

    @staticmethod
    def _haar_detect(frame: np.ndarray) -> list:
        """Fallback face detection using OpenCV's Haar cascade.

        Returns a list of ``(x, y, w, h)`` tuples (may be empty).
        """
        try:
            cascade_path = cv2.data.haarcascades + "haarcascade_frontalface_default.xml"  # type: ignore[attr-defined]
            cascade = cv2.CascadeClassifier(cascade_path)
            gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY) if frame.ndim == 3 else frame
            detections = cascade.detectMultiScale(
                gray,
                scaleFactor=1.1,
                minNeighbors=5,
                minSize=(80, 80),
            )
            if isinstance(detections, np.ndarray):
                return detections.tolist()
            return []
        except Exception as exc:  # noqa: BLE001
            logger.error("Haar cascade detection failed: %s", exc)
            return []


# ────────────────────────────────────────────────────────────
# Convenience: module-level singleton
# ────────────────────────────────────────────────────────────

_default_pipeline: Optional[BiometricPipeline] = None


def get_pipeline(config: Optional[PipelineConfig] = None) -> BiometricPipeline:
    """Return (or create) a module-level singleton pipeline.

    Useful when the pipeline is called from multiple places (e.g.
    FastAPI dependency injection) and you want to avoid re-loading
    the models on every request.
    """
    global _default_pipeline
    if _default_pipeline is None:
        _default_pipeline = BiometricPipeline(config=config)
    return _default_pipeline
