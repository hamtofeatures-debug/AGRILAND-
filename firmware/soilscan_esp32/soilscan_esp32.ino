/*
 * AGRILAND SoilScan Mini Firmware  (v1.3)
 * Microcontroller: ESP32-S3
 *
 * Three ways to get readings to the AGRILAND app:
 *   1. USB       : the app (Chrome/Edge) talks to the board over the USB cable.
 *   2. Bluetooth : the app talks to the board over Bluetooth LE (Nordic UART service).
 *   3. Wi-Fi     : press the button on the board; it posts the reading to the server (needs a device key).
 *
 * USB and Bluetooth use the same text protocol. The app sends one command per line and the board
 * answers with one JSON line:
 *   PING      -> {"cmd":"PING","ok":true,"device":"SOILSCAN-MINI-0042","fw":"v1.2.0","caps":["PH","EC","MOISTURE","NPK"]}
 *   PH        -> {"cmd":"PH","ok":true,"ph":6.42}
 *   EC        -> {"cmd":"EC","ok":true,"ec_ds_m":0.45}
 *   MOISTURE  -> {"cmd":"MOISTURE","ok":true,"moisture_pct":23.5}
 *   NPK       -> {"cmd":"NPK","ok":true,"nitrate_n_ppm":14,"phosphorus_ppm":9,"potassium_ppm":120}
 *   error     -> {"cmd":"NPK","ok":false,"error":"NPK module not fitted"}
 * Button press   -> pushes {"cmd":"READING","ok":true,"ph":..,"ec_ds_m":..,"moisture_pct":..,
 *                   "nitrate_n_ppm":..,"phosphorus_ppm":..,"potassium_ppm":..,"cal":".."} over USB
 *                   serial and BLE, and (when Wi-Fi is configured) also posts to the server.
 *                   When the Wi-Fi upload succeeded, "uploaded":true is included so the phone
 *                   shows the values without saving the same scan a second time.
 *
 * Calibration (done by an admin in the app, Admin -> SoilScan Calibration):
 *   RAW PH|EC|MOISTURE|NPK        -> uncorrected reading, used to measure the standards
 *   CALSET <PH|EC|MOISTURE|N|P|K> <gain> <offset>   -> store the correction  corrected = gain * raw + offset
 *   CALTOKEN <id>                 -> store the calibration id issued by the server
 *   CALGET                        -> {"cmd":"CALGET","ok":true,"token":"..","ph":[gain,offset],...}
 *   CALCLEAR                      -> remove the correction (device is then uncalibrated)
 * PH / EC / MOISTURE / NPK readings and PING carry "cal":"<id>". The server only accepts readings from a device
 * whose id belongs to a passed, unexpired calibration. The correction lives in flash and survives power-off.
 *
 * GPS is NOT read by the board. The app records the phone's GPS position with each reading.
 *
 * Needs: ESP32 board support for Arduino (includes WiFi, HTTPClient and BLE). Not tested on hardware yet.
 * Sensor scaling is still the original placeholder maths: calibrate against reference solutions.
 */

#include <WiFi.h>
#include <HTTPClient.h>
#include <WiFiClientSecure.h>
#include <BLEDevice.h>
#include <BLEServer.h>
#include <BLEUtils.h>
#include <BLE2902.h>
#include <Preferences.h>

// ===================== SETTINGS =====================
const char* DEVICE_SERIAL = "SOILSCAN-MINI-0042";   // as registered in the app (My Devices)
const char* FIRMWARE_VER  = "v1.3.0";

// --- Wi-Fi sync (optional). Set ENABLE_WIFI_SYNC to 0 for Bluetooth/USB only.
#define ENABLE_WIFI_SYNC 1
const char* WIFI_SSID     = "AGRILAND_FIELD_NET";
const char* WIFI_PASSWORD = "agrilandpassword";
const char* SERVER_URL    = "http://192.168.1.100:5000";   // computer's LAN IP, or https://... when online
const char* DEVICE_KEY    = "agl_PASTE_YOUR_KEY_HERE";

// --- Sensor pins. These must be ADC-capable pins on YOUR board.
// ESP32-S3: ADC1 = GPIO 1..10, ADC2 = GPIO 11..20. (GPIO 32/34/35 from the old ESP32 wiring are NOT ADC pins on the S3.)
// Change these to match how the probes are wired.
#define PIN_PH_ANALOG        1
#define PIN_EC_ANALOG        2
#define PIN_MOISTURE_ANALOG  3
#define PIN_BUTTON           0      // BOOT button on most ESP32-S3 boards (pressed = LOW)

// --- Optional NPK probe on RS485 (a common 3-in-1 soil NPK sensor: address 1, 4800 baud, registers 0x1E-0x20).
// Remove the two slashes to switch it on. Needs a MAX485 (or similar) transceiver.
// #define HAS_NPK_RS485
#define NPK_RX_PIN   18
#define NPK_TX_PIN   17
#define NPK_DE_RE    16
// ====================================================

#define NUS_SERVICE_UUID "6E400001-B5A3-F393-E0A9-E50E24DCCA9E"
#define NUS_RX_UUID      "6E400002-B5A3-F393-E0A9-E50E24DCCA9E"   // app -> board (commands)
#define NUS_TX_UUID      "6E400003-B5A3-F393-E0A9-E50E24DCCA9E"   // board -> app (replies)

const int SAMPLES = 16;   // readings averaged per measurement

// ---------------------------------------------------------------- calibration (stored in flash)
struct Cal { float gain = 1.0f; float offset = 0.0f; };
Cal calPh, calEc, calMoist, calN, calP, calK;
String calToken = "";
Preferences prefs;

Cal* calFor(const String& name) {
  if (name == "PH") return &calPh;
  if (name == "EC") return &calEc;
  if (name == "MOISTURE") return &calMoist;
  if (name == "N") return &calN;
  if (name == "P") return &calP;
  if (name == "K") return &calK;
  return nullptr;
}
float applyCal(const Cal& c, float raw) { return c.gain * raw + c.offset; }

void loadCalibration() {
  prefs.begin("soilcal", true);
  const char* names[] = {"PH", "EC", "MOISTURE", "N", "P", "K"};
  for (auto n : names) {
    Cal* c = calFor(n);
    c->gain   = prefs.getFloat((String(n) + "_g").c_str(), 1.0f);
    c->offset = prefs.getFloat((String(n) + "_o").c_str(), 0.0f);
  }
  calToken = prefs.getString("tok", "");
  prefs.end();
}
void saveCal(const String& name, const Cal& c) {
  prefs.begin("soilcal", false);
  prefs.putFloat((name + "_g").c_str(), c.gain);
  prefs.putFloat((name + "_o").c_str(), c.offset);
  prefs.end();
}
void saveToken(const String& t) { prefs.begin("soilcal", false); prefs.putString("tok", t); prefs.end(); }
void clearCalibration() {
  prefs.begin("soilcal", false); prefs.clear(); prefs.end();
  const char* names[] = {"PH", "EC", "MOISTURE", "N", "P", "K"};
  for (auto n : names) { *calFor(n) = Cal(); }
  calToken = "";
}

// ---------------------------------------------------------------- sensors
// analogReadMilliVolts() uses the chip's factory ADC calibration, which is far more accurate than count * 3.3 / 4095.
float readAveragedVolts(int pin) {
  long sum = 0;
  for (int i = 0; i < SAMPLES; i++) { sum += analogReadMilliVolts(pin); delay(10); }
  return ((float)sum / SAMPLES) / 1000.0f;
}
// Raw = what the probe says before any calibration. The scaling below is only a starting point.
float rawPh()       { return readAveragedVolts(PIN_PH_ANALOG) * 3.5f; }
float rawEc()       { return readAveragedVolts(PIN_EC_ANALOG) * 1.2f; }
float rawMoisture() { return readAveragedVolts(PIN_MOISTURE_ANALOG) * (100.0f / 3.3f); }
// Corrected = raw + stored calibration. These are the values the app and server use.
float readPh()       { return applyCal(calPh, rawPh()); }
float readEc()       { return applyCal(calEc, rawEc()); }
float readMoisture() { return applyCal(calMoist, rawMoisture()); }

#ifdef HAS_NPK_RS485
HardwareSerial npkSerial(1);

uint16_t modbusCrc(const uint8_t* d, size_t n) {
  uint16_t crc = 0xFFFF;
  for (size_t i = 0; i < n; i++) {
    crc ^= d[i];
    for (int b = 0; b < 8; b++) crc = (crc & 1) ? (crc >> 1) ^ 0xA001 : (crc >> 1);
  }
  return crc;
}

bool readNpk(float &n, float &p, float &k) {
  uint8_t req[8] = {0x01, 0x03, 0x00, 0x1E, 0x00, 0x03, 0, 0};
  uint16_t crc = modbusCrc(req, 6);
  req[6] = crc & 0xFF; req[7] = crc >> 8;

  while (npkSerial.available()) npkSerial.read();
  digitalWrite(NPK_DE_RE, HIGH);                 // transmit
  npkSerial.write(req, 8); npkSerial.flush();
  digitalWrite(NPK_DE_RE, LOW);                  // receive

  uint8_t resp[11]; size_t got = 0;
  unsigned long t0 = millis();
  while (got < 11 && millis() - t0 < 1000) {
    if (npkSerial.available()) resp[got++] = npkSerial.read();
  }
  if (got < 11 || resp[0] != 0x01 || resp[1] != 0x03) return false;
  uint16_t rc = modbusCrc(resp, 9);
  if (resp[9] != (rc & 0xFF) || resp[10] != (rc >> 8)) return false;

  n = (resp[3] << 8) | resp[4];                  // mg/kg, used as ppm
  p = (resp[5] << 8) | resp[6];
  k = (resp[7] << 8) | resp[8];
  return true;
}
#endif

// ---------------------------------------------------------------- protocol
String num(float v, int dec) { return String(v, dec); }

String reply(const char* cmd, const String& fields) {
  return String("{\"cmd\":\"") + cmd + "\",\"ok\":true" + (fields.length() ? "," + fields : "") + "}";
}
String fail(const char* cmd, const char* msg) {
  return String("{\"cmd\":\"") + cmd + "\",\"ok\":false,\"error\":\"" + msg + "\"}";
}

String calField() { return String("\"cal\":\"") + calToken + "\""; }
String pair(const char* key, const Cal& c) { return String("\"") + key + "\":[" + String(c.gain, 6) + "," + String(c.offset, 6) + "]"; }

#ifdef HAS_NPK_RS485
const char* NPK_ERR = "NPK probe did not answer";
#else
const char* NPK_ERR = "NPK module not fitted";
#endif

bool readNpkRaw(float &n, float &p, float &k) {
#ifdef HAS_NPK_RS485
  return readNpk(n, p, k);
#else
  return false;
#endif
}

String handleCommand(String line) {
  line.trim(); line.toUpperCase();
  int sp = line.indexOf(' ');
  String c = sp < 0 ? line : line.substring(0, sp);              // command word, echoed in the reply
  String rest = sp < 0 ? "" : line.substring(sp + 1);
  rest.trim();

  if (c == "PING") {
    String caps = "\"PH\",\"EC\",\"MOISTURE\"";
#ifdef HAS_NPK_RS485
    caps += ",\"NPK\"";
#endif
    return reply("PING", String("\"device\":\"") + DEVICE_SERIAL + "\",\"fw\":\"" + FIRMWARE_VER + "\",\"caps\":[" + caps + "]," + calField());
  }
  if (c == "PH")       return reply("PH",       "\"ph\":" + num(readPh(), 2) + "," + calField());
  if (c == "EC")       return reply("EC",       "\"ec_ds_m\":" + num(readEc(), 3) + "," + calField());
  if (c == "MOISTURE") return reply("MOISTURE", "\"moisture_pct\":" + num(readMoisture(), 2) + "," + calField());
  if (c == "NPK") {
    float n, p, k;
    if (!readNpkRaw(n, p, k)) return fail("NPK", NPK_ERR);
    return reply("NPK", "\"nitrate_n_ppm\":" + num(applyCal(calN, n), 1) + ",\"phosphorus_ppm\":" + num(applyCal(calP, p), 1) +
                        ",\"potassium_ppm\":" + num(applyCal(calK, k), 1) + "," + calField());
  }

  // ---- calibration commands
  if (c == "RAW") {
    if (rest == "PH")       return reply("RAW", "\"param\":\"PH\",\"ph\":" + num(rawPh(), 3));
    if (rest == "EC")       return reply("RAW", "\"param\":\"EC\",\"ec_ds_m\":" + num(rawEc(), 4));
    if (rest == "MOISTURE") return reply("RAW", "\"param\":\"MOISTURE\",\"moisture_pct\":" + num(rawMoisture(), 3));
    if (rest == "NPK") {
      float n, p, k;
      if (!readNpkRaw(n, p, k)) return fail("RAW", NPK_ERR);
      return reply("RAW", "\"param\":\"NPK\",\"nitrate_n_ppm\":" + num(n, 1) + ",\"phosphorus_ppm\":" + num(p, 1) + ",\"potassium_ppm\":" + num(k, 1));
    }
    return fail("RAW", "use RAW PH, EC, MOISTURE or NPK");
  }
  if (c == "CALSET") {                         // CALSET <PH|EC|MOISTURE|N|P|K> <gain> <offset>
    int a = rest.indexOf(' '), b = a < 0 ? -1 : rest.indexOf(' ', a + 1);
    if (a < 0 || b < 0) return fail("CALSET", "use CALSET <name> <gain> <offset>");
    String name = rest.substring(0, a);
    float gain = rest.substring(a + 1, b).toFloat(), offset = rest.substring(b + 1).toFloat();
    Cal* cal = calFor(name);
    if (!cal) return fail("CALSET", "unknown name");
    if (!(gain > 0.05f || gain < -0.05f) || gain > 20.0f || gain < -20.0f) return fail("CALSET", "gain out of range");
    cal->gain = gain; cal->offset = offset;
    saveCal(name, *cal);
    return reply("CALSET", String("\"param\":\"") + name + "\",\"gain\":" + String(gain, 6) + ",\"offset\":" + String(offset, 6));
  }
  if (c == "CALTOKEN") {
    if (rest.length() < 4 || rest.length() > 16) return fail("CALTOKEN", "bad id");
    calToken = rest; saveToken(calToken);
    return reply("CALTOKEN", String("\"token\":\"") + calToken + "\"");
  }
  if (c == "CALCLEAR") { clearCalibration(); return reply("CALCLEAR", ""); }
  if (c == "CALGET") {
    return reply("CALGET", String("\"token\":\"") + calToken + "\"," + pair("ph", calPh) + "," + pair("ec", calEc) + "," +
                           pair("moisture", calMoist) + "," + pair("n", calN) + "," + pair("p", calP) + "," + pair("k", calK));
  }
  return fail(c.c_str(), "unknown command");
}

// ---------------------------------------------------------------- USB serial
String usbLine;

void pollUsb() {
  while (Serial.available()) {
    char ch = Serial.read();
    if (ch == '\n') {
      if (usbLine.length()) Serial.println(handleCommand(usbLine));
      usbLine = "";
    } else if (ch != '\r' && usbLine.length() < 64) {
      usbLine += ch;
    }
  }
}

// ---------------------------------------------------------------- Bluetooth LE (Nordic UART)
BLECharacteristic* txChar = nullptr;
bool bleConnected = false;
String bleLine, blePendingCmd;
volatile bool blePending = false;

class ServerCallbacks : public BLEServerCallbacks {
  void onConnect(BLEServer*) override { bleConnected = true; }
  void onDisconnect(BLEServer*) override { bleConnected = false; BLEDevice::startAdvertising(); }
};

class RxCallbacks : public BLECharacteristicCallbacks {
  void onWrite(BLECharacteristic* c) override {
    auto v = c->getValue();                       // std::string or String depending on core version
    for (size_t i = 0; i < v.length(); i++) {
      char ch = v[i];
      if (ch == '\n') { blePendingCmd = bleLine; bleLine = ""; blePending = true; }
      else if (ch != '\r' && bleLine.length() < 64) bleLine += ch;
    }
  }
};

void setupBle() {
  String serial = DEVICE_SERIAL;
  String name = "SOILSCAN-" + serial.substring(serial.length() > 4 ? serial.length() - 4 : 0);
  BLEDevice::init(name.c_str());
  BLEServer* server = BLEDevice::createServer();
  server->setCallbacks(new ServerCallbacks());
  BLEService* svc = server->createService(NUS_SERVICE_UUID);

  txChar = svc->createCharacteristic(NUS_TX_UUID, BLECharacteristic::PROPERTY_NOTIFY);
  txChar->addDescriptor(new BLE2902());

  BLECharacteristic* rx = svc->createCharacteristic(NUS_RX_UUID,
      BLECharacteristic::PROPERTY_WRITE | BLECharacteristic::PROPERTY_WRITE_NR);
  rx->setCallbacks(new RxCallbacks());

  svc->start();
  BLEAdvertising* adv = BLEDevice::getAdvertising();
  adv->addServiceUUID(NUS_SERVICE_UUID);
  adv->setScanResponse(true);
  BLEDevice::startAdvertising();
}

void sendBle(const String& line) {
  if (!bleConnected || !txChar) return;
  String s = line + "\n";
  for (size_t i = 0; i < s.length(); i += 20) {   // default BLE packet is 20 bytes
    String part = s.substring(i, i + 20);
    txChar->setValue((uint8_t*)part.c_str(), part.length());
    txChar->notify();
    delay(8);
  }
}

void pollBle() {
  if (!blePending) return;
  String cmd = blePendingCmd;
  blePending = false;
  if (cmd.length()) sendBle(handleCommand(cmd));
}

// ---------------------------------------------------------------- Wi-Fi sync (button on the board)
#if ENABLE_WIFI_SYNC
void connectWifi() {
  if (WiFi.status() == WL_CONNECTED) return;
  WiFi.begin(WIFI_SSID, WIFI_PASSWORD);
  unsigned long start = millis();
  while (WiFi.status() != WL_CONNECTED && millis() - start < 15000) delay(250);
}

bool sendReading(float ph, float ec, float moisture) {
  connectWifi();
  if (WiFi.status() != WL_CONNECTED) return false;

  String url = String(SERVER_URL) + "/api/v1/soilscan/sync";
  String payload = String("{\"device_id\":\"") + DEVICE_SERIAL +
                   "\",\"firmware_version\":\"" + FIRMWARE_VER +
                   "\",\"measurement_mode\":\"Direct Probe\"" +
                   ",\"ph\":" + String(ph, 2) + ",\"ec_ds_m\":" + String(ec, 3) +
                   ",\"moisture_pct\":" + String(moisture, 2) +
                   ",\"cal_token\":\"" + calToken + "\"}";

  HTTPClient http;
  WiFiClientSecure secure;
  if (url.startsWith("https://")) {
    secure.setInsecure();          // TODO before production: pin the server certificate
    http.begin(secure, url);
  } else {
    http.begin(url);
  }
  http.addHeader("Content-Type", "application/json");
  http.addHeader("X-Device-Key", DEVICE_KEY);
  int code = http.POST(payload);
  http.end();
  // 201 saved, 409 = no sampling point chosen in the app, 401/403 = bad key or disabled device
  return code == 201;
}
#endif

// ---------------------------------------------------------------- button-press scan (screenless)
// After a button press the probe pushes one JSON line over USB serial and BLE, so a connected phone
// shows the values and saves the reading even when the board has no display of its own.
// When the same scan was already uploaded over Wi-Fi, "uploaded":true is included so the phone
// shows the values without saving a duplicate record.
void pushReading(float ph, float ec, float moisture, bool alreadyUploaded) {
  String fields = "\"ph\":" + String(ph, 2) + ",\"ec_ds_m\":" + String(ec, 3) +
                  ",\"moisture_pct\":" + String(moisture, 2);
  float n, p, k;
  if (readNpkRaw(n, p, k)) {
    // Same calibration as the NPK command handler: raw Modbus values -> corrected ppm.
    fields += ",\"nitrate_n_ppm\":" + String(applyCal(calN, n), 1) + ",\"phosphorus_ppm\":" + String(applyCal(calP, p), 1) +
              ",\"potassium_ppm\":" + String(applyCal(calK, k), 1);
  }
  fields += "," + calField();
  if (alreadyUploaded) fields += ",\"uploaded\":true";
  String line = reply("READING", fields);
  Serial.println(line);          // USB serial to the phone
  sendBle(line);                 // Bluetooth LE to the phone
}

void pollButton() {
  if (digitalRead(PIN_BUTTON) != LOW) return;
  delay(50);
  if (digitalRead(PIN_BUTTON) != LOW) return;
  float ph = readPh(), ec = readEc(), moisture = readMoisture();
  bool uploaded = false;
#if ENABLE_WIFI_SYNC
  uploaded = sendReading(ph, ec, moisture);      // direct upload to the server
#endif
  pushReading(ph, ec, moisture, uploaded);       // live push to a connected phone
  while (digitalRead(PIN_BUTTON) == LOW) delay(10);
}

// ---------------------------------------------------------------- main
void setup() {
  Serial.begin(115200);
  pinMode(PIN_BUTTON, INPUT_PULLUP);
  loadCalibration();
#ifdef HAS_NPK_RS485
  pinMode(NPK_DE_RE, OUTPUT); digitalWrite(NPK_DE_RE, LOW);
  npkSerial.begin(4800, SERIAL_8N1, NPK_RX_PIN, NPK_TX_PIN);
#endif
  setupBle();
}

void loop() {
  pollUsb();
  pollBle();
  pollButton();
  delay(10);
}
