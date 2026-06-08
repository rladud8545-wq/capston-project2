# 침입자 감지 시스템 — Raspberry Pi 5 (간단 가이드)

목표: PIR 모션 센서로 침입을 감지하면 소형 서보(서브모터)를 움직여 부저를 물리적으로 누르거나 작동시키고, 카메라로 사진/영상을 촬영하여 Telegram으로 전송하는 간단한 보안 알림 시스템입니다.

-- 요약
- 하드웨어: Raspberry Pi 5, PIR 모션 센서, 소형 서보(SG90 계열 권장), 부저(물리 버튼형 또는 소형 피에조), 카메라(USB 웹캠 또는 Pi 카메라), 점퍼/전원
- 주요 흐름: PIR 감지 → 서보 동작(부저 작동) → 카메라 촬영 → Telegram으로 사진/영상 전송

## 안전 및 일반 지침
- Raspberry Pi GPIO는 3.3V 로직입니다. GPIO로 직접 큰 부하(모터·강한 부저)를 구동하지 마세요.
- 모든 외부 전원(서보용 5V 등)을 사용할 때는 반드시 Raspberry Pi GND와 공유(GND 연결)해야 합니다.
- 서보는 기동 전류가 있을 수 있으므로 여러 개 또는 큰 서보는 별도 5V 전원 사용 권장.
- 전원 연결을 변경하기 전에는 항상 전원을 분리하세요.

## 준비물(예시)
- Raspberry Pi 5 (OS 설치, 네트워크 연결)
- PIR 모션 센서 (HC-SR501 등)
- 소형 서보(SG90)
- 부저 또는 물리식 버튼/스위치(서보로 누를 대상)
- 카메라: USB 웹캠 또는 Raspberry Pi 카메라 모듈
- 브레드보드, 점퍼 케이블, 외부 5V 전원(필요 시)

## 배선(BCM 핀 기준 예시)
- PIR VCC -> 5V (또는 PIR이 3.3V 버전이면 3.3V)
- PIR GND -> GND
- PIR OUT -> GPIO17 (BCM 17)
- 서보 VCC -> 5V (권장: 외부 5V)
- 서보 GND -> GND(공통)
- 서보 Signal -> GPIO18 (BCM 18, 하드웨어 PWM 권장)
- 카메라 -> USB 포트 또는 카메라 CSI 리본(설치된 드라이버/설정 필요)

간단 회로 팁:
- 서보의 전원선(5V)과 Raspberry Pi의 GND를 반드시 연결하세요.
- 서보의 전원은 Raspberry Pi의 5V 핀으로도 가능하지만 서보가 흔들리면 외부 전원을 사용하세요.

## Telegram 봇 준비
1. Telegram에서 `@BotFather`에게서 봇 생성 → `BOT_TOKEN` 획득
2. 봇과 메시징을 주고 받을 `CHAT_ID` 얻기 (bot이 사용자/그룹에 참여 후 메시지 전송, 또는 `getUpdates` 사용)

안전: 코드에 토큰을 하드코딩하지 말고 환경변수(`TELEGRAM_TOKEN`, `CHAT_ID`) 사용 권장.

## 의존성 설치
```bash
sudo apt update
sudo apt install -y python3-pip libatlas-base-dev
pip3 install gpiozero opencv-python requests
# Pi 카메라 사용 시: libcamera, picamera2 설치가 필요할 수 있음
```

## 실행 예제: `intruder_notify.py` (간단, 동작 개요)
- 동작: PIR 감지 → 서보로 부저 누름 → 사진 촬영 → Telegram 전송

```python
#!/usr/bin/env python3
import os
from gpiozero import MotionSensor, Servo
from time import sleep
import cv2
import requests

# 설정: 환경변수로 관리 권장
PIR_PIN = int(os.getenv('PIR_PIN', '17'))
SERVO_PIN = int(os.getenv('SERVO_PIN', '18'))
TELEGRAM_TOKEN = os.getenv('TELEGRAM_TOKEN')
CHAT_ID = os.getenv('CHAT_ID')

pir = MotionSensor(PIR_PIN)
servo = Servo(SERVO_PIN)

def capture_image(path='intruder.jpg'):
    cap = cv2.VideoCapture(0)
    if not cap.isOpened():
        cap.release()
        return False
    ret, frame = cap.read()
    if ret:
        cv2.imwrite(path, frame)
    cap.release()
    return ret

def send_photo(path):
    if not TELEGRAM_TOKEN or not CHAT_ID:
        print('Telegram 환경변수 미설정')
        return None
    url = f'https://api.telegram.org/bot{TELEGRAM_TOKEN}/sendPhoto'
    with open(path, 'rb') as f:
        files = {'photo': f}
        data = {'chat_id': CHAT_ID, 'caption': '침입자 감지!'}
        r = requests.post(url, data=data, files=files)
    return r

print('대기중...')
while True:
    pir.wait_for_motion()
    print('모션 감지')
    # 서보 동작: 서보 위치는 서보 종류에 맞게 조정
    try:
        servo.max()
        sleep(0.4)
        servo.min()
        sleep(0.4)
    except Exception as e:
        print('서보 동작 오류:', e)

    # 사진 찍기
    img = 'intruder.jpg'
    if capture_image(img):
        resp = send_photo(img)
        print('Telegram 응답:', getattr(resp, 'status_code', None))
    sleep(1)
```

메모:
- `gpiozero.Servo`는 -1.0 ~ +1.0 범위를 사용하며, SG90 같은 경우 `servo.source_delay`나 각도를 조정해야 할 수 있습니다. 정밀하게 제어하려면 `pigpio`와 함께 사용하는 것을 권장합니다.
- Pi 카메라 모듈을 사용할 경우 OpenCV 대신 `picamera2`/`libcamera`를 사용하는 것이 더 안정적입니다.

## 동영상(mp4) 전송(간단 안내)
- OpenCV로 프레임을 모아 파일로 저장하거나 `ffmpeg`를 이용해 녹화 후 Telegram의 `sendVideo` API로 전송하세요. 파일 크기가 클 경우 업로드 시간이 길고 Telegram 제한(크기)을 확인하세요.

## 트러블슈팅
- 카메라가 작동하지 않으면 `ls /dev/video*` 확인, 권한(issue) 또는 드라이버 확인
- PIR가 과민/무감하면 센서의 민감도/지연(delay) 점검
- Telegram 전송 실패 시 토큰/챗아이디 확인 및 네트워크 연결 확인

---
필요하시면:
- `intruder_notify.py`를 워크스페이스에 파일로 추가해 드립니다.
- `picamera2` 기반 예제나 mp4 녹화+전송 전체 예제를 만들어 드립니다.
- 연결 다이어그램(간단한 ASCII 회로) 또는 업로드하신 사진에 맞춘 배선 피드백을 드립니다.
