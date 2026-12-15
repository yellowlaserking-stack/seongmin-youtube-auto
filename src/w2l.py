"""무료 립싱크 (Wav2Lip, CPU). 유료 서비스 호출 없음.

준비(워크플로): Wav2Lip 코드 W2L_DIR(기본 /tmp/w2l), 가중치 W2L_CKPT.
얼굴 위치는 OpenCV YuNet(assets/yunet.onnx)으로 프레임마다 빠르게 찾고 부드럽게 이어 붙임.
입 주변(얼굴 아래쪽)만 부드러운 경계로 덮어 눈·이마는 원본 그대로 선명하게 둠.
"""
import os, sys, subprocess
import numpy as np, cv2

W2L_DIR = os.environ.get('W2L_DIR', '/tmp/w2l')
CKPT = os.environ.get('W2L_CKPT', os.path.join(W2L_DIR, 'checkpoints', 'wav2lip_gan.pth'))
YUNET = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'assets', 'yunet.onnx')
BATCH = 64
_model = None


def available():
    return os.path.exists(CKPT) and os.path.isdir(os.path.join(W2L_DIR, 'models'))


def _load():
    global _model
    if _model is None:
        import torch
        torch.set_num_threads(os.cpu_count() or 4)
        sys.path.insert(0, W2L_DIR)
        from models import Wav2Lip
        m = Wav2Lip()
        ck = torch.load(CKPT, map_location='cpu')
        sd = {k.replace('module.', ''): v for k, v in ck['state_dict'].items()}
        m.load_state_dict(sd); m.eval(); _model = m
    return _model


def _mel(wav_path):
    """Wav2Lip hparams 와 같은 80밴드 멜 스펙트로그램."""
    import librosa, scipy.signal
    y, _ = librosa.load(wav_path, sr=16000)
    y = scipy.signal.lfilter([1, -0.97], [1], y)
    D = librosa.stft(y=y, n_fft=800, hop_length=200, win_length=800)
    M = librosa.filters.mel(sr=16000, n_fft=800, n_mels=80, fmin=55, fmax=7600)
    S = 20 * np.log10(np.maximum(1e-5, M @ np.abs(D))) - 20
    S = np.clip((2 * 4) * ((S + 100) / 100) - 4, -4, 4)
    return S


def _feather(h, w):
    """얼굴 상자 안에서 아래쪽(입 주변)만 1, 위로 갈수록 0, 좌우 가장자리도 부드럽게."""
    yy = np.linspace(0, 1, h)[:, None]; xx = np.linspace(0, 1, w)[None, :]
    v = np.clip((yy - 0.42) / 0.18, 0, 1)
    hx = np.clip(np.minimum(xx, 1 - xx) / 0.12, 0, 1)
    vb = np.clip((1 - yy) / 0.06, 0, 1)
    return (v * hx * vb)[..., None].astype(np.float32)


def sync(src, wav, out, d, fps):
    """src 영상(무음)의 입을 wav 에 맞춰 out 으로. 성공하면 out, 실패하면 None."""
    import torch
    try:
        model = _load()
        mel = _mel(wav)
        n = int(round(d * fps))
        mult = 80.0 / fps
        chunks = []
        for i in range(n):
            s = int(i * mult)
            chunks.append(mel[:, s:s + 16] if s + 16 <= mel.shape[1] else mel[:, -16:])
        cap = cv2.VideoCapture(src)
        W = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)); H = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
        sc = 640.0 / W
        det = cv2.FaceDetectorYN.create(YUNET, '', (640, int(H * sc)), 0.6, 0.3, 50)
        enc = subprocess.Popen(['ffmpeg', '-y', '-loglevel', 'error', '-f', 'rawvideo', '-pix_fmt', 'bgr24',
                                '-s', f'{W}x{H}', '-r', str(fps), '-i', '-', '-an', '-c:v', 'libx264',
                                '-preset', 'veryfast', '-crf', '18', '-pix_fmt', 'yuv420p', '-r', str(fps),
                                '-g', '12', out], stdin=subprocess.PIPE)
        frames, last, box = [], None, None
        def flush(buf):
            if not buf: return
            faces = np.stack([cv2.resize(f[y1:y2, x1:x2], (96, 96)) for f, (x1, y1, x2, y2), _ in buf])
            masked = faces.copy(); masked[:, 48:] = 0
            img = np.concatenate([masked, faces], axis=3) / 255.0
            mb = np.stack([c for _, _, c in buf])[..., None]
            with torch.no_grad():
                p = model(torch.FloatTensor(np.transpose(mb, (0, 3, 1, 2))),
                          torch.FloatTensor(np.transpose(img, (0, 3, 1, 2))))
            p = (p.cpu().numpy().transpose(0, 2, 3, 1) * 255.0)
            for (f, (x1, y1, x2, y2), _), q in zip(buf, p):
                q = cv2.resize(q.astype(np.float32), (x2 - x1, y2 - y1))
                a = _feather(y2 - y1, x2 - x1)
                reg = f[y1:y2, x1:x2].astype(np.float32)
                f[y1:y2, x1:x2] = np.clip(reg * (1 - a) + q * a, 0, 255).astype(np.uint8)
                enc.stdin.write(f.tobytes())
        for i in range(n):
            ok, fr = cap.read()
            if not ok:
                fr = last.copy() if last is not None else None
                if fr is None: raise RuntimeError('빈 영상')
            last = fr
            _, fs = det.detect(cv2.resize(fr, (640, int(H * sc))))
            if fs is not None and len(fs):
                x, y, w, h = [v / sc for v in fs[0][:4]]
                b = np.array([x, y, x + w, y + h * 1.1])
                box = b if box is None else 0.6 * box + 0.4 * b  # 흔들림 줄이기
            if box is None: raise RuntimeError('얼굴 못 찾음')
            x1, y1, x2, y2 = [int(v) for v in box]
            x1, y1 = max(0, x1), max(0, y1); x2, y2 = min(W, x2), min(H, y2)
            frames.append((fr, (x1, y1, x2, y2), chunks[i]))
            if len(frames) >= BATCH: flush(frames); frames = []
        flush(frames)
        enc.stdin.close(); enc.wait(); cap.release()
        return out if enc.returncode == 0 else None
    except Exception as e:
        print('w2l 실패:', type(e).__name__, str(e)[:300], flush=True)
        return None
