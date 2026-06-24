#!/usr/bin/env bash
# Restart Avyukta Vision.
cd "$(dirname "$0")"
./stop.sh
sleep 2
./start.sh
