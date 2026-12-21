// 4-direction controller for the iMCLab kit, driven by one ASCII byte per command.
// '1' forward, '2' left, '3' right, '4' back, '0' stop.
//
// Two contracts the host depends on:
//   1. IDEMPOTENT. Repeating the same byte (the 100 ms heartbeat) must not restart a ramp,
//      re-pulse the direction pins, or reset a turn timer.
//   2. WATCHDOG OUTSIDE THE RX BRANCH. If the timeout check lives inside
//      `if (Serial.available())`, it passes every live test and becomes unreachable at the
//      exact instant Python crashes or the cable is pulled - the robot then runs forever.
//
// Edit the pin constants for the kit's wiring before flashing.

constexpr uint32_t WATCHDOG_MS = 450;   // 3-4 missed 100 ms heartbeats
constexpr uint32_t DEADTIME_MS = 150;   // coast gap on 1<->4 and 2<->3
constexpr uint8_t  PWM_DRIVE   = 180;
constexpr uint8_t  PWM_TURN    = 150;

// Avoid strapping pins 0, 1, 2, 3, 12 and the UART0 pins.
constexpr int ENA = 25, IN1 = 26, IN2 = 27;
constexpr int ENB = 14, IN3 = 32, IN4 = 33;

char     currentCmd    = '0';
char     pendingCmd    = 0;
uint32_t lastRxMs      = 0;
uint32_t deadtimeUntil = 0;

bool isValidCmd(char c) { return c >= '0' && c <= '4'; }

bool isOpposing(char a, char b) {
  return (a == '1' && b == '4') || (a == '4' && b == '1') ||
         (a == '2' && b == '3') || (a == '3' && b == '2');
}

void writeMotors(char cmd) {
  switch (cmd) {
    case '1':  // forward
      digitalWrite(IN1, HIGH); digitalWrite(IN2, LOW);
      digitalWrite(IN3, HIGH); digitalWrite(IN4, LOW);
      analogWrite(ENA, PWM_DRIVE); analogWrite(ENB, PWM_DRIVE);
      break;
    case '4':  // backward
      digitalWrite(IN1, LOW);  digitalWrite(IN2, HIGH);
      digitalWrite(IN3, LOW);  digitalWrite(IN4, HIGH);
      analogWrite(ENA, PWM_DRIVE); analogWrite(ENB, PWM_DRIVE);
      break;
    case '2':  // spin left
      digitalWrite(IN1, LOW);  digitalWrite(IN2, HIGH);
      digitalWrite(IN3, HIGH); digitalWrite(IN4, LOW);
      analogWrite(ENA, PWM_TURN); analogWrite(ENB, PWM_TURN);
      break;
    case '3':  // spin right
      digitalWrite(IN1, HIGH); digitalWrite(IN2, LOW);
      digitalWrite(IN3, LOW);  digitalWrite(IN4, HIGH);
      analogWrite(ENA, PWM_TURN); analogWrite(ENB, PWM_TURN);
      break;
    default:   // '0' coast
      analogWrite(ENA, 0); analogWrite(ENB, 0);
      digitalWrite(IN1, LOW); digitalWrite(IN2, LOW);
      digitalWrite(IN3, LOW); digitalWrite(IN4, LOW);
      break;
  }
}

void coastStop() {
  pendingCmd = 0;
  if (currentCmd != '0') {
    writeMotors('0');
    currentCmd = '0';
  }
}

void setup() {
  pinMode(IN1, OUTPUT); pinMode(IN2, OUTPUT);
  pinMode(IN3, OUTPUT); pinMode(IN4, OUTPUT);
  pinMode(ENA, OUTPUT); pinMode(ENB, OUTPUT);
  writeMotors('0');
  Serial.begin(115200);
  lastRxMs = millis();
}

void loop() {
  uint32_t now = millis();

  // Keep only the newest valid byte so a backlog can never mask an incoming '0'.
  char latest = 0;
  while (Serial.available() > 0) {
    char c = static_cast<char>(Serial.read());
    if (isValidCmd(c)) latest = c;
  }

  if (latest != 0) {
    lastRxMs = now;                       // heartbeat feeds the watchdog
    if (latest == '0') {
      coastStop();
    } else if (latest != currentCmd) {    // idempotent: same byte = no-op
      if (isOpposing(currentCmd, latest)) {
        writeMotors('0');
        currentCmd = '0';
        pendingCmd = latest;
        deadtimeUntil = now + DEADTIME_MS;
      } else {
        pendingCmd = 0;
        writeMotors(latest);
        currentCmd = latest;
      }
    }
  }

  if (pendingCmd != 0 && static_cast<int32_t>(now - deadtimeUntil) >= 0) {
    writeMotors(pendingCmd);
    currentCmd = pendingCmd;
    pendingCmd = 0;
  }

  // Top level on purpose - see contract 2.
  if (currentCmd != '0' && (now - lastRxMs) > WATCHDOG_MS) {
    coastStop();
  }
}
