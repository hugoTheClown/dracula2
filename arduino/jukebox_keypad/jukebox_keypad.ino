// DRACULA NUMERIC KEYPAD v.1
// Zdrojovy kod zrekonstruovany z programu precteneho z puvodniho Arduina
// (arduino/original/flash.hex). Chovani ma byt stejne, jmena promennych jsou nova.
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

void handleKey(int key) {
  if (key == KEY_CONFIRM) {
    if (number > 0) {
      panel.clear();
      panel.drawText(2, panel.getYMax() - 1, "OK");
      delay(1000);
      Serial.print("SONG:");
      Serial.println(number);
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
  Serial.println("DRACULA NUMERIC KEYPAD .... v.1");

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
    pressed = true;
    int key = readKey(value);
    if (key >= 0) handleKey(key);
  }
  delay(100);
}
