// Klavesnice jukeboxu: 0-9 = cislo pisne, # = odeslat, * = smazat.
// Po # posle cele cislo na seriovy port ("125\n"), odpovedi viz jukebox/keypad.py.
// Potrebuje knihovnu "Keypad" (Mark Stanley, Alexander Brevig) ze spravce knihoven.
#include <Keypad.h>

const byte ROWS = 4, COLS = 3;
char keys[ROWS][COLS] = {
  {'1', '2', '3'},
  {'4', '5', '6'},
  {'7', '8', '9'},
  {'*', '0', '#'},
};
// Piny uprav podle skutecneho zapojeni.
byte rowPins[ROWS] = {5, 4, 3, 2};
byte colPins[COLS] = {8, 7, 6};
Keypad keypad = Keypad(makeKeymap(keys), rowPins, colPins, ROWS, COLS);

const byte MAX_DIGITS = 3;
const unsigned long FORGET_MS = 10000;  // rozepsane cislo se po 10 s zahodi

char number[MAX_DIGITS + 1];
byte length = 0;
unsigned long lastKey = 0;

char reply[16];
byte replyLength = 0;

void blink(byte times, unsigned int ms) {
  for (byte i = 0; i < times; i++) {
    digitalWrite(LED_BUILTIN, HIGH);
    delay(ms);
    digitalWrite(LED_BUILTIN, LOW);
    delay(ms);
  }
}

void setup() {
  pinMode(LED_BUILTIN, OUTPUT);
  Serial.begin(9600);
}

void loop() {
  char key = keypad.getKey();
  if (key) {
    lastKey = millis();
    if (key == '*') {
      length = 0;
    } else if (key == '#') {
      if (length > 0) {
        number[length] = '\0';
        Serial.print(number);
        Serial.print('\n');
        length = 0;
      }
    } else if (length < MAX_DIGITS) {
      number[length++] = key;
    }
  }
  if (length > 0 && millis() - lastKey > FORGET_MS) length = 0;

  // Odpoved jukeboxu: jedno dlouhe bliknuti = zarazeno, tri kratka = nejde to.
  while (Serial.available()) {
    char c = Serial.read();
    if (c == '\n') {
      reply[replyLength] = '\0';
      if (strncmp(reply, "OK", 2) == 0) blink(1, 400);
      else blink(3, 100);
      replyLength = 0;
    } else if (replyLength < sizeof(reply) - 1) {
      reply[replyLength++] = c;
    }
  }
}
