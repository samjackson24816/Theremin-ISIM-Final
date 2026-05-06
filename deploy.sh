#!/bin/bash

# Configuration
BOARD="arduino:avr:nano:cpu=atmega328old"
PORT="/dev/cu.usbserial-130"
SKETCH_DIR="./final-arduino"

echo "Using Board: $BOARD"
echo "Using Port:  $PORT"

# Compile
echo "Compiling..."
arduino-cli compile --fqbn $BOARD $SKETCH_DIR

if [ $? -ne 0 ]; then
    echo "Compilation failed!"
    exit 1
fi

# Upload
echo "Uploading..."
arduino-cli upload -p $PORT --fqbn $BOARD $SKETCH_DIR

if [ $? -ne 0 ]; then
    echo "Upload failed! If you are using a Nano, try changing BOARD to 'arduino:avr:nano' in this script."
    exit 1
fi

echo "Done! Deployment successful."
