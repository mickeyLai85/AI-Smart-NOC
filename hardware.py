"""One GPIO-owning worker. Mock mode never touches physical hardware."""
import threading
import time

class Indicator:
    def __init__(self, mode="simulate", led=11, buzzer=12):
        self.led, self.buzzer = led, buzzer
        self.mode = "simulate"
        self.reason = "設定為模擬"
        self.gpio = self.pwm = None
        self.level, self.muted, self.revision = "unknown", False, 0
        self.lock = threading.Lock()
        self.stop_event = threading.Event()
        if mode == "hardware":
            try:
                import RPi.GPIO as GPIO
                self.gpio = GPIO
                GPIO.setwarnings(False)
                GPIO.setmode(GPIO.BOARD)
                GPIO.setup(led, GPIO.OUT, initial=GPIO.LOW)
                GPIO.setup(buzzer, GPIO.OUT, initial=GPIO.LOW)
                self.pwm = GPIO.PWM(buzzer, 523)
                self.pwm.start(0)
                self.mode, self.reason = "hardware", "GPIO 實體模式"
            except Exception as exc:
                self.reason = "GPIO 初始化失敗，改用模擬：" + str(exc)[:160]
                if self.gpio:
                    try: self.gpio.cleanup([led,buzzer])
                    except Exception: pass
                self.gpio = self.pwm = None
        self.worker = None

    def start(self):
        if not self.worker:
            self.worker = threading.Thread(target=self._loop, name="gpio", daemon=True)
            self.worker.start()

    def set_state(self, level, muted, token=None):
        with self.lock:
            if level != self.level or token != getattr(self,'token',None):
                self.revision += 1
            self.level, self.muted, self.token = level, muted, token

    def status(self):
        with self.lock:
            return {"mode":self.mode,"reason":self.reason,"level":self.level,"muted":self.muted,
                    "led_pin":self.led,"buzzer_pin":self.buzzer}

    def _loop(self):
        last = -1
        start = time.monotonic()
        while not self.stop_event.is_set():
            with self.lock: level, muted, rev = self.level,self.muted,self.revision
            if rev != last:
                start, last = time.monotonic(), rev
            t = time.monotonic()-start
            led = level=="normal" or (level=="warning" and t%1.2<.6) or (level=="critical" and t%.4<.2)
            # Warning sounds two short pulses once; critical repeats short two-pulse groups
            # for at most 60 s per transition. Muting never changes alarm status.
            beep = (level=="warning" and t<.65 and (t<.18 or .36<t<.54)) or (
                level=="critical" and t<60 and (t%8<.18 or .36<t%8<.54))
            if self.gpio:
                try:
                    self.gpio.output(self.led, self.gpio.HIGH if led else self.gpio.LOW)
                    self.pwm.ChangeDutyCycle(50 if beep and not muted else 0)
                except Exception as exc:
                    with self.lock:
                        self.mode, self.reason = "simulate", "GPIO 輸出失敗：" + str(exc)[:150]
                    try: self.pwm.stop(); self.gpio.cleanup([self.led,self.buzzer])
                    except Exception: pass
                    self.gpio=self.pwm=None
            self.stop_event.wait(.05)

    def stop(self):
        self.stop_event.set()
        if self.worker: self.worker.join(timeout=2)
        if self.gpio:
            try:
                self.pwm.stop()
                self.gpio.output(self.led,self.gpio.LOW)
                self.gpio.cleanup([self.led,self.buzzer])
            except Exception: pass
