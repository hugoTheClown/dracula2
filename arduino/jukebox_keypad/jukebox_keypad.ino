// DRACULA NUMERIC KEYPAD v.2
// Vychazi z puvodniho programu v.1 (arduino/original/flash.hex), zrekonstruovaneho
// z jeho prekladu. Navic ceka na odpoved jukeboxu a ukaze, jestli pisen prosla:
//   OK = zarazeno, CEKA = uz je ve fronte, HRAJE = prave hraje, 9 m = pujde za 9 minut,
//   PLNO = plna fronta, NENI = takove cislo neni, CHYBA = jukebox neodpovida
//
// Arduino Nano (ATmega328P, stary bootloader 57600 Bd)
//   A0             klavesnice na jednom analogovem pinu, kazde tlacitko ma sve napeti
//   D10 CS, D11 DIN, D13 CLK   LED matice 4x 8x8 s MAX7219 (typ FC16)
//
// Knihovny: MD_MAX72XX, MD_MAXPanel (majicDesigns). Font5x3.h je z prikladu MD_MAXPanel.
#include <MD_MAXPanel.h>
#include <SPI.h>
#include "Font5x3.h"

const uint8_t CS_PIN = 10, X_DEVICES = 4, Y_DEVICES = 1;
MD_MAXPanel panel(MD_MAX72XX::FC16_HW, CS_PIN, X_DEVICES, Y_DEVICES);

const int KEY_CONFIRM = 100, KEY_CANCEL = 1000;
const uint8_t KEYS = 12;
// Tlacitko i je stisknute, kdyz LOWER[i] <= A0 <= UPPER[i].
const int keyCode[KEYS] = {1, 2, 3, 4, 5, 6, 7, 8, 9, 0, KEY_CONFIRM, KEY_CANCEL};
const int upper[KEYS] = {1023, 949, 859, 771, 685, 600, 517, 434, 352, 270, 188, 104};
const int lower[KEYS] = {1003, 909, 819, 731, 645, 560, 477, 394, 312, 230, 148, 64};
const int RELEASED_BELOW = 64;
const unsigned long REPLY_TIMEOUT = 2000;

const int weight[4] = {100, 10, 1, 0};  // ctvrta a dalsi cislice uz nic nemeni
int digits[4] = {-1, -1, -1, -1};       // -1 = jeste nezadano, ukazuje se pomlcka
int position = 0;
int number = 0;
bool pressed = false;

void reset() {
  number = 0;
  position = -1;  // hned po zpracovani klavesy se zvysi na 0
  for (uint8_t i = 0; i < 4; i++) digits[i] = -1;
}

int readKey(int value) {
  for (uint8_t i = 0; i < KEYS; i++) {
    if (value >= lower[i] && value <= upper[i]) return keyCode[i];
  }
  return -1;
}

void showDigits() {
  char text[2] = "-";
  panel.clear();
  for (uint8_t i = 0; i < 3; i++) {
    text[0] = digits[i] < 0 ? '-' : '0' + digits[i];
    panel.drawText(2 + 8 * i, panel.getYMax() - 1, text);
  }
}

void showText(const char *text) {
  panel.clear();
  panel.drawText(1, panel.getYMax() - 1, text);
}

// Precte radek od jukeboxu. Vrati false, kdyz do limitu neprijde.
bool readReply(char *line, uint8_t size) {
  uint8_t length = 0;
  unsigned long start = millis();
  while (millis() - start < REPLY_TIMEOUT) {
    if (!Serial.available()) continue;
    char c = Serial.read();
    if (c == '\n') {
      line[length] = '\0';
      return true;
    }
    if (length < size - 1) line[length++] = c;
  }
  return false;
}

void sendSong() {
  char reply[16], text[8];
  while (Serial.available()) Serial.read();  // zahodit pripadny zbytek
  Serial.print("SONG:");
  Serial.println(number);

  if (!readReply(reply, sizeof(reply))) {
    showText("CHYBA");
  } else if (strncmp(reply, "OK", 2) == 0) {
    showText("OK");
  } else if (strncmp(reply, "QUEUED", 6) == 0) {
    showText("CEKA");
  } else if (strncmp(reply, "PLAYING", 7) == 0) {
    showText("HRAJE");
  } else if (strncmp(reply, "WAIT ", 5) == 0) {
    long minutes = (atol(reply + 5) + 59) / 60;
    snprintf(text, sizeof(text), "%d m", (int)constrain(minutes, 1, 999));
    showText(text);
  } else if (strncmp(reply, "FULL", 4) == 0) {
    showText("PLNO");
  } else if (strncmp(reply, "NONE", 4) == 0) {
    showText("NENI");
  } else {
    showText("CHYBA");
  }
  delay(1500);
}

void handleKey(int key) {
  if (key == KEY_CONFIRM) {
    if (number > 0) {
      sendSong();
      reset();
    }
  } else if (key == KEY_CANCEL) {
    reset();
  } else {
    digits[position] = key;
    number += key * weight[position];
  }
  if (position < 3) position++;
  showDigits();
}

void setup() {
  Serial.begin(9600);
  for (uint8_t i = 0; i < 12; i++) Serial.print(".");
  Serial.println();
  Serial.println("DRACULA NUMERIC KEYPAD .... v.2");

  panel.begin();
  panel.setFont(_Fixed_5x3);
  panel.drawText(2, panel.getYMax() - 2, "DRACULA");
  panel.setFont(nullptr);
}

void loop() {
  int value = analogRead(A0);
  if (value < RELEASED_BELOW) {
    pressed = false;
  } else if (!pressed) {
    // Pri stisku napeti chvili kolisa, proto musi dve mereni vyjit stejne.
    int key = readKey(value);
    delay(10);
    if (key >= 0 && key == readKey(analogRead(A0))) {
      pressed = true;
      handleKey(key);
    }
  }
  delay(20);
}
