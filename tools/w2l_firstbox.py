"""첫 프레임 얼굴 상자(top bottom left right, 아래로 15px 여유)를 출력"""
import sys, cv2
sys.path.insert(0, '/tmp/w2l')
import face_detection
cap = cv2.VideoCapture(sys.argv[1]); ok, fr = cap.read()
det = face_detection.FaceAlignment(face_detection.LandmarksType._2D, flip_input=False, device='cpu')
r = det.get_detections_for_batch(fr[None])[0]
x1, y1, x2, y2 = [int(v) for v in r]
print(y1, min(fr.shape[0], y2 + 15), x1, x2)
