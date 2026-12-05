/**
 * useCamera – abstracts getUserMedia & JPEG frame capture for live face scanning.
 *
 * Returns { videoRef, stream, error, isReady, captureFrameBlob, stopCamera, restartCamera }.
 */
import { useCallback, useEffect, useRef, useState } from 'react';

export default function useCamera(enabled = true) {
  const videoRef = useRef(null);
  const streamRef = useRef(null);
  const [stream, setStream] = useState(null);
  const [error, setError] = useState(null);
  const [isReady, setIsReady] = useState(false);

  const stopCamera = useCallback(() => {
    if (streamRef.current) {
      streamRef.current.getTracks().forEach((t) => t.stop());
      streamRef.current = null;
    }
    if (videoRef.current) {
      videoRef.current.srcObject = null;
    }
    setStream(null);
    setIsReady(false);
  }, []);

  const startCamera = useCallback(async () => {
    if (!enabled) return;
    if (!navigator.mediaDevices?.getUserMedia) {
      setError('Browser camera API is unavailable. You can upload a face photo instead.');
      return;
    }

    setError(null);
    setIsReady(false);
    stopCamera();

    try {
      const mediaStream = await navigator.mediaDevices.getUserMedia({
        video: { facingMode: 'user', width: { ideal: 720 }, height: { ideal: 540 } },
        audio: false,
      });
      streamRef.current = mediaStream;
      setStream(mediaStream);

      const video = videoRef.current;
      if (video) {
        video.srcObject = mediaStream;
        video.onloadedmetadata = () => {
          video.play().catch(() => {});
          setIsReady(true);
        };
      }
    } catch (err) {
      setError(
        err?.message ||
          'Camera access denied or unavailable. Use "Upload Photo" below instead.',
      );
    }
  }, [enabled, stopCamera]);

  useEffect(() => {
    if (!enabled) {
      stopCamera();
      return undefined;
    }
    startCamera();
    return () => stopCamera();
  }, [enabled, startCamera, stopCamera]);

  /** Capture the current video frame as a high-quality JPEG Blob. */
  const captureFrameBlob = useCallback(async () => {
    const video = videoRef.current;
    if (!video || !video.videoWidth || !video.videoHeight) {
      throw new Error('Camera feed is not ready yet.');
    }
    const canvas = document.createElement('canvas');
    canvas.width = video.videoWidth;
    canvas.height = video.videoHeight;
    const ctx = canvas.getContext('2d');
    ctx.drawImage(video, 0, 0, canvas.width, canvas.height);

    return new Promise((resolve, reject) => {
      canvas.toBlob(
        (blob) => {
          if (blob) resolve(blob);
          else reject(new Error('Failed to capture frame from camera.'));
        },
        'image/jpeg',
        0.92,
      );
    });
  }, []);

  return {
    videoRef,
    stream,
    error,
    isReady,
    captureFrameBlob,
    stopCamera,
    restartCamera: startCamera,
  };
}
