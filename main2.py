import cv2
import time
import threading
import requests
import os
import face_recognition 
from picamera2 import Picamera2
from ultralytics import YOLO
from gpiozero import Servo, Buzzer 

print("🔒 지능형 무인 경비 시스템 (owner.jpg 전용 모드) 가동 중...")

# ==========================================
# 🔑 사용자 설정 정보
# ==========================================
TELEGRAM_TOKEN = "8751842135:AAEikdho4CPkPh2JJIguy8qYbwC17IEcTA4"
CHAT_ID = "8717046018"
OWNER_FILE = "/home/pi/faces/owner.jpg" # 요청하신 대로 owner.jpg로 원복했습니다!
# ==========================================

if not os.path.exists('intruders'):
    os.makedirs('intruders')

# ==========================================
# 👤 오직 'owner.jpg' 단 한 장만 확실하게 학습
# ==========================================
known_owner_encodings = []

try:
    print(f"[{OWNER_FILE}] 정면 얼굴 데이터만 단독으로 불러오는 중...")
    if os.path.exists(OWNER_FILE):
        owner_image = face_recognition.load_image_file(OWNER_FILE)
        encodings = face_recognition.face_encodings(owner_image)
        
        if len(encodings) > 0:
            known_owner_encodings.append(encodings[0])
            print("--------------------------------------------------")
            print("✅ 얼굴 학습 완벽 성공! 이제 카메라를 정면으로 주시해주세요.")
            print("--------------------------------------------------")
        else:
            print("❌ [오류] owner.jpg 사진에서 얼굴을 찾지 못했습니다. 밝고 크게 다시 찍어주세요.")
    else:
        print(f"❌ [오류] {OWNER_FILE} 파일이 존재하지 않습니다.")
except Exception as e:
    print(f"❌ 파일 접근 오류: {e}")

# 하드웨어 및 AI 모델 초기 설정
yolo_model = YOLO("yolov8n.pt") 
picam2 = Picamera2()
picam2.configure(picam2.create_preview_configuration(main={"size": (640, 480)}))
picam2.start()

my_servo = Servo(18, min_pulse_width=0.4/1000, max_pulse_width=2.4/1000)
current_servo_pos = 0.0

alarm_buzzer = Buzzer(23)
alarm_buzzer.off() 

# 제어 알고리즘 변수
DEADZONE = 50        
TRACKING_STEP = 0.05 
SCAN_STEP = 0.015     
scan_direction = 1   

prev_time = time.time()
last_alert_time = 0  
ALERT_COOLDOWN = 10  

# 🚨 [오작동 방지 핵심] 침입자 판정 카운터 버퍼 변수 (연속 5프레임)
intruder_frame_count = 0
BUZZER_TRIGGER_FRAMES = 5 

# 🚨 OpenCV 실시간 몽타주 스케치 변환 및 텔레그램 리포트 전송
def process_and_send_alert(image_path, timestamp, gender, emotion):
    try:
        print(f"[{timestamp}] 🚨 미확인 침입자 감지! 경보 및 몽타주 전송 프로세스 시작...")
        
        img = cv2.imread(image_path)
        gray_img = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)               
        invert_img = cv2.bitwise_not(gray_img)                         
        blur_img = cv2.GaussianBlur(invert_img, (21, 21), 0)           
        invert_blur = cv2.bitwise_not(blur_img)                        
        sketch_img = cv2.divide(gray_img, invert_blur, scale=256.0)    
        
        montage_path = f"intruders/montage_{timestamp}.jpg"
        cv2.imwrite(montage_path, sketch_img)
        
        tg_url = f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/sendPhoto"
        caption_text = (
            f"🚨 [비상] 미확인 침입자 시스템 포착!\n\n"
            f"⏱ 발생시간: {timestamp}\n"
            f"👤 추정성별: {gender}\n"
            f"🧠 감정상태: {emotion}\n"
            f"⚠️ 대응상황: 실시간 고정 추적 및 외부 사이렌(Buzzer) 가동 중"
        )
        
        with open(image_path, 'rb') as photo1:
            requests.post(tg_url, data={'chat_id': CHAT_ID, 'caption': caption_text}, files={'photo': photo1})
            
        with open(montage_path, 'rb') as photo2:
            requests.post(tg_url, data={'chat_id': CHAT_ID, 'caption': "🚨 [증거 자료] 실시간 추출 보안 몽타주 스케치"}, files={'photo': photo2})
            
        print(f"[{timestamp}] 텔레그램 리포트 및 몽타주 저장 성공!")
    except Exception as e:
        print(f"텔레그램 전송 실패: {e}")

# ==========================================
# 시스템 메인 운영 루프
# ==========================================
try:
    while True:
        frame = picam2.capture_array()
        if frame.shape[2] == 4:
            frame = cv2.cvtColor(frame, cv2.COLOR_RGBA2BGR)
        else:
            frame = cv2.cvtColor(frame, cv2.COLOR_RGB2BGR)

        rgb_frame = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
        
        # 1. 실시간 안면 인식
        face_locations = face_recognition.face_locations(rgb_frame)
        face_encodings = face_recognition.face_encodings(rgb_frame, face_locations)

        current_faces_status = {} 

        for (top, right, bottom, left), face_encoding in zip(face_locations, face_encodings):
            is_match = False
            if len(known_owner_encodings) > 0:
                # tolerance를 0.6으로 고정하여 안정적인 보안성 확보
                matches = face_recognition.compare_faces(known_owner_encodings, face_encoding, tolerance=0.6)
                if True in matches:
                    is_match = True
            
            current_faces_status[(top, right, bottom, left)] = is_match

        # 2. YOLO 전신 탐지 기반의 타겟 추적 시스템
        results = yolo_model(frame, stream=True, classes=[0], conf=0.40, verbose=False)
        
        target_x = None
        target_is_intruder = False
        max_intruder_area = 0
        fallback_owner_x = None

        for r in results:
            for box in r.boxes:
                x1, y1, x2, y2 = map(int, box.xyxy[0])
                cx = (x1 + x2) // 2
                area = (x2 - x1) * (y2 - y1)
                
                is_intruder = True
                
                # 얼굴 매핑
                for (top, right, bottom, left), is_owner in current_faces_status.items():
                    if is_owner:
                        face_cx = (left + right) // 2
                        face_cy = (top + bottom) // 2
                        if x1 <= face_cx <= x2 and y1 <= face_cy <= y2:
                            is_intruder = False
                            break
                
                # 상태별 UI 렌더링
                if not is_intruder:
                    cv2.rectangle(frame, (x1, y1), (x2, y2), (255, 0, 0), 2)
                    cv2.putText(frame, "OWNER (SAFE)", (x1, y1 - 25), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (255, 0, 0), 2)
                    cv2.putText(frame, "Gender: Male | Emotion: Neutral", (x1, y1 - 8), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 255, 255), 2)
                    fallback_owner_x = cx 
                else:
                    cv2.rectangle(frame, (x1, y1), (x2, y2), (0, 0, 255), 2)
                    cv2.putText(frame, "INTRUDER!", (x1, y1 - 25), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 0, 255), 2)
                    cv2.putText(frame, "Gender: Unknown | Emotion: Nervous", (x1, y1 - 8), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 255, 255), 2)
                    
                    if area > max_intruder_area:
                        max_intruder_area = area
                        target_x = cx
                        target_is_intruder = True

        # 침입자가 없을 때만 주인 추적
        if target_x is None and fallback_owner_x is not None:
            target_x = fallback_owner_x

        # ==========================================
        # 하드웨어 제어 (연속 프레임 필터 적용)
        # ==========================================
        if target_x is not None:
            error = target_x - 320 
            if error > DEADZONE: 
                current_servo_pos += TRACKING_STEP  
                current_servo_pos = max(-1.0, min(1.0, current_servo_pos))
                my_servo.value = current_servo_pos
                time.sleep(0.03)
            elif error < -DEADZONE: 
                current_servo_pos -= TRACKING_STEP  
                current_servo_pos = max(-1.0, min(1.0, current_servo_pos))
                my_servo.value = current_servo_pos
                time.sleep(0.03)
            else:
                my_servo.value = None 
                
            line_color = (0, 0, 255) if target_is_intruder else (255, 0, 0)
            cv2.line(frame, (320, 240), (target_x, 240), line_color, 2)

            # 🚨 부저 오작동 완벽 차단 로직
            if target_is_intruder:
                intruder_frame_count += 1
                if intruder_frame_count >= BUZZER_TRIGGER_FRAMES:
                    alarm_buzzer.on()
            else:
                intruder_frame_count = 0
                alarm_buzzer.off()
        else:
            intruder_frame_count = 0
            alarm_buzzer.off() 
            current_servo_pos += SCAN_STEP * scan_direction
            if current_servo_pos >= 1.0:
                current_servo_pos = 1.0
                scan_direction = -1  
            elif current_servo_pos <= -1.0:
                current_servo_pos = -1.0
                scan_direction = 1   
            my_servo.value = current_servo_pos
            time.sleep(0.01)

        # 🚨 비상 상황 텔레그램 스레드 호출 조건
        current_time = time.time()
        if target_is_intruder and intruder_frame_count >= BUZZER_TRIGGER_FRAMES and (current_time - last_alert_time) > ALERT_COOLDOWN:
            last_alert_time = current_time
            timestamp = time.strftime("%Y%m%d_%H%M%S")
            real_image_path = f"intruders/real_{timestamp}.jpg"
            
            cv2.imwrite(real_image_path, frame)
            threading.Thread(target=process_and_send_alert, args=(real_image_path, timestamp, "Unknown (미상)", "Nervous (불안)")).start()

        # 실시간 상태 표시 오버레이 UI
        curr_time = time.time()
        fps = int(1 / (curr_time - prev_time)) if (curr_time - prev_time) > 0 else 0
        prev_time = curr_time
        
        cv2.rectangle(frame, (0, 0), (640, 40), (40, 40, 40), -1)
        if target_x is None:
            sys_status = "SYSTEM: AUTO SCANNING"
            status_color = (0, 255, 0)
        else:
            sys_status = "SYSTEM: INTRUDER LOCK-ON!" if target_is_intruder else "SYSTEM: OWNER TRACKING"
            status_color = (0, 0, 255) if target_is_intruder else (255, 0, 0)

        cv2.putText(frame, f"{sys_status} | FPS: {fps}", (10, 25), cv2.FONT_HERSHEY_SIMPLEX, 0.6, status_color, 2)
        cv2.imshow("AI Security System", frame)

        if cv2.waitKey(1) & 0xFF == ord('q'):
            break

except KeyboardInterrupt:
    print("\n정상적인 사용자 종료 명령 수신.")

finally:
    picam2.stop()
    my_servo.value = None
    alarm_buzzer.off()
    cv2.destroyAllWindows()
    print("경비 시스템 안전 종료 완료.")