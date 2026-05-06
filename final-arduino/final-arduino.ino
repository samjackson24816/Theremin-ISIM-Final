const int inputPin = A0;  // Input Wave (Transmit)
const int outputPin = A1; // Output Wave (Echo/Receive)
const int BURST_SIZE = 400; // Increased to max safe RAM (approx 1600 bytes)
uint16_t in_samples[BURST_SIZE];
uint16_t out_samples[BURST_SIZE];

void setup() {
  Serial.begin(500000); 
  pinMode(9, OUTPUT);
  digitalWrite(9, LOW);
  ADCSRA = (ADCSRA & 0xf8) | 0x04; // Prescaler 16
}

void loop() {
  // Wait for 'G' command from Python
  if (Serial.available() && Serial.read() == 'G') {
    
    // 1. Fire Transmit Pulse
    digitalWrite(9, HIGH);
    
    // 2. High Speed Burst Sample (Centered at Start)
    for (int i = 0; i < BURST_SIZE; i++) {
        // Hold pulse HIGH for ~50us (approx first 4 dual-channel samples)
        if (i == 4) digitalWrite(9, LOW);
        
        in_samples[i] = analogRead(inputPin);
        out_samples[i] = analogRead(outputPin);
    }

    // 3. Send Binary
    uint8_t header[4] = {0xAA, 0x55, 0xAA, 0x55};
    Serial.write(header, 4);
    Serial.write((uint8_t*)in_samples, sizeof(in_samples));
    Serial.write((uint8_t*)out_samples, sizeof(out_samples));
    Serial.flush();
  }
}