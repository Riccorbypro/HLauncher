#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
scratch=$(mktemp -d)
trap 'rm -rf "$scratch"' EXIT
openssl req -new -x509 -newkey rsa:2048 -nodes -subj '/CN=HondaLink test accessory' \
    -keyout "$scratch/key.pem" -out "$scratch/cert.pem" -days 1 >/dev/null 2>&1
openssl crl2pkcs7 -nocrl -certfile "$scratch/cert.pem" -outform DER -out "$scratch/cert.p7"
javac -d "$scratch" src/dev/hlauncher/mirror/HondaSession.java tests/ProtocolReplay.java
java -cp "$scratch" dev.hlauncher.mirror.ProtocolReplay "$scratch"
javac -d "$scratch" src/dev/hlauncher/mirror/ProjectionPolicy.java tests/ProjectionPolicyReplay.java
java -cp "$scratch" dev.hlauncher.mirror.ProjectionPolicyReplay
javac -cp "$scratch" -d "$scratch" src/dev/hlauncher/mirror/RadioGesture.java tests/RadioGestureReplay.java
java -cp "$scratch" dev.hlauncher.mirror.RadioGestureReplay
