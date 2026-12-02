// SPDX-License-Identifier: GPL-3.0-only
// Port of HLauncher's phone-side iAP and CommonLink session by Evan Horsley.
package dev.hlauncher.mirror;

import java.io.ByteArrayInputStream;
import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.math.BigInteger;
import java.nio.charset.StandardCharsets;
import java.security.GeneralSecurityException;
import java.security.MessageDigest;
import java.security.SecureRandom;
import java.security.cert.Certificate;
import java.security.cert.CertificateFactory;
import java.security.interfaces.RSAPublicKey;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.Collection;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;

final class HondaSession {
    static final String LAUNCHER = "com.honda.hondalink.launcher";
    static final String CONNECT = "com.honda.hondalink.connect";
    private static final String GENERAL = "jp.co.honda.rd.dispaudio.app.generals";
    private static final String HONDA = "jp.co.honda.rd.dispaudio.app.hondalink";
    private static final byte[] SHA1_PREFIX = bytes(0x30,0x21,0x30,0x09,0x06,0x05,0x2b,
            0x0e,0x03,0x02,0x1a,0x05,0x00,0x04,0x14);

    interface Host {
        void send(byte[] packet) throws IOException;
        void status(String message);
        void touch(byte[] payload);
        void resetTouch();
        default void button(String name, boolean down) {}
    }

    private final Host host;
    private final byte[] deviceId;
    private final byte[] manufacturer;
    private final byte[] model;
    private final SecureRandom random = new SecureRandom();
    private final byte[] stream = new byte[65540];
    private int used;
    private final Map<String, Integer> protocols = new LinkedHashMap<>();
    private final Map<Integer, Channel> channels = new LinkedHashMap<>();
    private final Map<Integer, byte[]> certificateParts = new LinkedHashMap<>();
    private Collection<? extends Certificate> certificates;
    private byte[] challenge;
    private int certificateLast = -1;
    private boolean identified;
    private boolean verified;
    private boolean playbackReady;
    private boolean restartNeeded;
    private int pendingIndex = -1;
    private String pendingName;
    private String activeApp;
    private int transaction = 0x8200;
    private int uiMode;
    private int remoteButtons;

    HondaSession(Host host, byte[] deviceId, String manufacturer, String model) {
        this.host = host;
        this.deviceId = deviceId.clone();
        this.manufacturer = limitedAscii(manufacturer);
        this.model = limitedAscii(model);
    }

    private static byte[] limitedAscii(String value) {
        byte[] ascii = ascii(value.replace('\0', '?'));
        return Arrays.copyOf(ascii, Math.min(48, ascii.length));
    }

    void feed(byte[] input, int count) throws IOException {
        for (int i = 0; i < count; i++) {
            if (used == 0 && u(input[i]) != 0x55) continue;
            stream[used++] = input[i];
            parseStream();
        }
    }

    private void parseStream() throws IOException {
        while (used >= 2) {
            int header = stream[1] == 0 ? 4 : 2;
            if (used < header) return;
            int size = header == 4 ? word(stream, 2) : u(stream[1]);
            if (size < 2) {
                discardToNextMarker(1);
                continue;
            }
            int end = header + size + 1;
            if (used < end) return;
            int sum = 0;
            for (int i = 1; i < end; i++) sum += u(stream[i]);
            if ((sum & 255) != 0) {
                host.status("iAP checksum mismatch");
                discardToNextMarker(1);
                continue;
            }
            byte[] packet = Arrays.copyOfRange(stream, header, end - 1);
            discardToNextMarker(end);
            handle(packet);
        }
    }

    private void discardToNextMarker(int index) {
        while (index < used && u(stream[index]) != 0x55) index++;
        used -= index;
        System.arraycopy(stream, index, stream, 0, used);
    }

    private void handle(byte[] p) throws IOException {
        int lingo = u(p[0]);
        int command = u(p[1]);
        if (p.length < 4) return;
        int txn = word(p, 2);
        if (lingo == 2 && command == 0) {
            // Port of HLauncher protocol/session.py ContextButtonStatus. Lowest byte bank first.
            if (verified && p.length >= 5 && p.length <= 8) {
                int mask = 0;
                for (int i = 4; i < p.length; i++) mask |= u(p[i]) << (8 * (i - 4));
                int[] bits = {1, 8, 16, 256, 512};
                String[] names = {"play_pause", "next", "previous", "play", "pause"};
                for (int i = 0; i < bits.length; i++) if (((mask ^ remoteButtons) & bits[i]) != 0)
                    host.button(names[i], (mask & bits[i]) != 0);
                if ((mask & ~0x319) != 0) host.status("Unmapped iAP button mask 0x" + Integer.toHexString(mask & ~0x319));
                remoteButtons = mask;
            }
            return; // This command has no ACK in HLauncher. Never invent one.
        }
        if (lingo == 0) {
            switch (command) {
                case 0x38:
                    if (p.length == 4) {
                        reset();
                        ack(txn, 0, command);
                        host.status("iAP identification started");
                    }
                    return;
                case 0x11:
                    if (p.length == 4) reply(0, 0x12, txn, word(4096));
                    return;
                case 0x4b:
                    if (p.length == 5) reply(0, 0x4c, txn,
                            bytes(p[4],0,0,0,0, p[4] == 0 ? 1 : 0,0,p[4] == 0 ? 0x20 : 0,0));
                    return;
                case 0x39:
                    acknowledgeTokens(p, txn);
                    return;
                case 0x3b:
                    if (p.length == 5 && u(p[4]) <= 2) {
                        reply(0, 0x3c, txn, bytes(new int[]{0,4,6}[p[4]]));
                        if (p[4] == 0) {
                            identified = true;
                            reply(0, 0x14, 0x8000, bytes());
                        }
                    }
                    return;
                case 0x15:
                    if (identified && txn == 0x8000 && p.length >= 8) receiveCertificate(p);
                    return;
                case 0x18:
                    if (txn == 0x8001 && challenge != null && p.length > 4) verifyProof(slice(p, 4));
                    return;
                default:
                    if (verified) generalCommand(command, txn, p);
                    return;
            }
        }
        if (!verified) return;
        if (lingo == 4 && p.length >= 5) playbackCommand(word(p, 1), word(p, 3), p.length);
        if (lingo == 3 && command == 8 && p.length == 8) reply(3, 0, txn, bytes(0, 8));

    }

    private void reset() {
        protocols.clear();
        channels.clear();
        certificateParts.clear();
        certificates = null;
        challenge = null;
        certificateLast = -1;
        identified = verified = playbackReady = restartNeeded = false;
        pendingIndex = -1;
        pendingName = activeApp = null;
        transaction = 0x8200;
        uiMode = 0;
        remoteButtons = 0;
        host.resetTouch();
    }

    private void acknowledgeTokens(byte[] p, int txn) throws IOException {
        if (p.length < 5) return;
        int count = u(p[4]);
        int cursor = 5;
        Map<String, Integer> announced = new LinkedHashMap<>();
        ByteArrayOutputStream response = new ByteArrayOutputStream();
        response.write(count);
        for (int i = 0; i < count; i++) {
            if (cursor >= p.length) return;
            int size = u(p[cursor++]);
            if (size < 2 || cursor + size > p.length) return;
            int token = word(p, cursor);
            boolean discriminator = token == 2 || token == 3 || token == 4;
            if (discriminator && size < 3) return;
            boolean supported = token <= 5 || token == 7 || token == 8 || token == 0x100;
            response.write(discriminator ? 4 : 3);
            response.write(u(p[cursor]));
            response.write(u(p[cursor + 1]));
            response.write(supported ? 0 : 1);
            if (discriminator) response.write(u(p[cursor + 2]));
            if (token == 4 && size > 3) {
                String name = cString(p, cursor + 3, cursor + size);
                if (GENERAL.equals(name) || HONDA.equals(name)) {
                    announced.putIfAbsent(name, u(p[cursor + 2]));
                }
            }
            cursor += size;
        }
        if (cursor != p.length) return;
        announced.forEach(protocols::putIfAbsent);
        reply(0, 0x3a, txn, response.toByteArray());
    }

    private void receiveCertificate(byte[] p) throws IOException {
        int section = u(p[6]);
        int last = u(p[7]);
        if (u(p[4]) != 2 || section > last) {
            host.status("Unsupported iAP certificate version or section");
            return;
        }
        if (section == 0) {
            certificateParts.clear();
            certificates = null;
            challenge = null;
            certificateLast = last;
        }
        byte[] part = slice(p, 8);
        byte[] previous = certificateParts.get(section);
        if (certificateLast != last || (previous != null && !Arrays.equals(previous, part))) {
            host.status("Inconsistent iAP certificate sections");
            return;
        }
        int total = previous == null ? part.length : 0;
        for (byte[] saved : certificateParts.values()) total += saved.length;
        if (total > 65536) {
            host.status("iAP accessory certificate is too large");
            return;
        }
        certificateParts.put(section, part);
        if (certificateParts.size() < last + 1) {
            ack(0x8000, 0, 0x15);
            return;
        }
        ByteArrayOutputStream der = new ByteArrayOutputStream(total);
        for (int i = 0; i <= last; i++) {
            byte[] saved = certificateParts.get(i);
            der.write(saved, 0, saved.length);
        }
        try {
            certificates = CertificateFactory.getInstance("X.509")
                    .generateCertificates(new ByteArrayInputStream(der.toByteArray()));
            if (certificates.isEmpty()) throw new GeneralSecurityException("empty certificate set");
        } catch (GeneralSecurityException e) {
            host.status("Could not decode the radio's iAP certificate");
            return;
        }
        challenge = new byte[20];
        random.nextBytes(challenge);
        reply(0, 0x16, 0x8000, bytes(0));
        reply(0, 0x17, 0x8001, join(challenge, bytes(0)));
        host.status("iAP accessory challenge sent");
    }

    private void verifyProof(byte[] signature) throws IOException {
        verified = false;
        for (Certificate certificate : certificates) {
            if (certificate.getPublicKey() instanceof RSAPublicKey
                    && matchesProof((RSAPublicKey) certificate.getPublicKey(), challenge, signature)) {
                verified = true;
                break;
            }
        }
        challenge = null;
        certificates = null;
        certificateParts.clear();
        reply(0, 0x19, 0x8001, bytes(verified ? 0 : 1));
        host.status(verified ? "Radio iAP proof verified" : "Radio iAP proof failed");
    }

    // iAP signs the supplied 20-byte digest. A Signature API would hash it again.
    private static boolean matchesProof(RSAPublicKey key, byte[] digest, byte[] signature) {
        int size = (key.getModulus().bitLength() + 7) / 8;
        if (signature.length != size) return false;
        BigInteger signed = new BigInteger(1, signature);
        if (signed.compareTo(key.getModulus()) >= 0) return false;
        byte[] actual = signed.modPow(key.getPublicExponent(), key.getModulus()).toByteArray();
        byte[] info = join(SHA1_PREFIX, digest);
        int separator = size - info.length - 1;
        if (separator < 10 || actual.length > size) return false;
        byte[] expected = new byte[size];
        expected[1] = 1;
        Arrays.fill(expected, 2, separator, (byte) 0xff);
        System.arraycopy(info, 0, expected, separator + 1, info.length);
        byte[] padded = new byte[size];
        System.arraycopy(actual, 0, padded, size - actual.length, actual.length);
        return MessageDigest.isEqual(expected, padded);
    }

    private void generalCommand(int command, int txn, byte[] p) throws IOException {
        switch (command) {
            case 0x64:
                launch(txn, p);
                break;
            case 0x65:
                if (p.length == 4) reply(0, 0x66, txn, ascii((activeApp == null ? "" : activeApp) + "\0"));
                break;
            case 0x4f:
            case 0x4d:
            case 0x24:
                if (p.length == 4) {
                    int response = command == 0x4f ? 0x51 : command + 1;
                    reply(0, response, txn, new byte[8]);
                }
                break;
            case 0x49:
                if (p.length == 12) ack(txn, Arrays.equals(slice(p, 4), new byte[8]) ? 0 : 4, command);
                break;
            case 0x03:
            case 0x35:
                if (p.length == 4) reply(0, command + 1, txn, bytes(uiMode));
                break;
            case 0x05:
            case 0x06:
            case 0x37:
                if (command == 0x37 ? p.length == 5 && u(p[4]) <= 1 : p.length == 4) {
                    uiMode = command == 0x37 ? p[4] : command == 5 ? 1 : 0;
                    ack(txn, 0, command);
                }
                break;
            case 0x41:
                if (p.length == 6) sessionAck(txn, u(p[4]), u(p[5]));
                break;
            case 0x42:
                if (p.length >= 6) {
                    ack(txn, 0, command);
                    Channel channel = channels.get(word(p, 4));
                    if (channel != null) channel.read(p, 6);
                }
                break;
            case 0x40:
                if (p.length == 6) {
                    int id = word(p, 4);
                    channels.remove(id);
                    if (pendingIndex >= 0 && id == 0x100 + pendingIndex) {
                        pendingIndex = -1;
                        pendingName = null;
                    }
                    host.resetTouch();
                    ack(txn, 0, command);
                    host.status("iAP data session closed");
                }
                break;
            case 0x07:
                if (p.length == 4) {
                    reply(0, 0x08, txn, ascii("HLauncher Mirror\0"));
                    for (Channel channel : channels.values()) {
                        if (HONDA.equals(channel.name) && channel.stage == 1 && !channel.nameRetried) {
                            channel.nameRetried = true;
                            channel.send(0, bytes(0));
                        }
                    }
                }
                break;
            case 0x0b:
                if (p.length == 4) {
                    StringBuilder serial = new StringBuilder("HLM");
                    for (byte part : deviceId) serial.append(String.format(java.util.Locale.ROOT, "%02X", u(part)));
                    reply(0, 0x0c, txn, ascii(serial + "\0"));
                }
                break;
            case 0x0d:
                if (p.length == 4) reply(0, 0x0e, txn, join(new byte[4], model, bytes(0)));
                break;
            case 0x09:
                if (p.length == 4) reply(0, 0x0a, txn, bytes(1, 0, 0));
                break;
            default:
                break;
        }
    }

    private void launch(int txn, byte[] p) throws IOException {
        int status = 4;
        if (p.length >= 9 && p[p.length - 1] == 0) {
            String id = cString(p, 7, p.length);
            if (id.length() == p.length - 8) {
                status = 2;
                if (LAUNCHER.equals(id) || CONNECT.equals(id)) {
                    activeApp = id;
                    status = 0;
                }
            }
        }
        ack(txn, status, 0x64);
        if (status != 0) return;
        host.status("HondaLink app launch accepted");
        if (playbackReady) startChannels();
    }

    private void playbackCommand(int command, int txn, int length) throws IOException {
        switch (command) {
            case 0x26:
                if (length == 6 || length == 9) {
                    playbackAck(txn, command);
                    playbackReady = true;
                    if (activeApp != null) startChannels();
                }
                break;
            case 0x2c:
            case 0x2f:
            case 0x09:
                if (length == 5) playbackReply(command + 1, txn, bytes(0));
                break;
            case 0x1c:
                if (length == 5) playbackReply(0x1d, txn, new byte[9]);
                break;
            case 0x3b:
                if (length == 6) playbackAck(txn, command);
                break;
            case 0x18:
            case 0x35:
                if (length == (command == 0x18 ? 6 : 5)) playbackReply(command + 1, txn, new byte[4]);
                break;
            default:
                break;
        }
    }

    private void playbackAck(int txn, int command) throws IOException {
        playbackReply(1, txn, join(bytes(0), word(command)));
    }

    private void playbackReply(int command, int txn, byte[] data) throws IOException {
        host.send(packet(join(bytes(4), word(command), word(txn), data)));
    }

    private void startChannels() throws IOException {
        if (restartNeeded) {
            restartNeeded = false;
            for (Channel channel : channels.values()) channel.reset();
            for (Channel channel : channels.values()) {
                if (HONDA.equals(channel.name)) {
                    channel.requestAuth();
                    break;
                }
            }
        }
        openNext();
    }

    private void openNext() throws IOException {
        if (pendingIndex >= 0) return;
        for (Map.Entry<String, Integer> protocol : protocols.entrySet()) {
            int index = protocol.getValue();
            if (channels.containsKey(0x100 + index)) continue;
            pendingName = protocol.getKey();
            pendingIndex = index;
            reply(0, 0x3f, 0x8100 + index, join(word(0x100 + index), bytes(index)));
            return;
        }
    }

    private void sessionAck(int txn, int status, int command) throws IOException {
        if (command == 0x3f && pendingIndex >= 0 && txn == 0x8100 + pendingIndex) {
            Channel channel = new Channel(0x100 + pendingIndex, pendingName);
            pendingIndex = -1;
            pendingName = null;
            if (status == 0) {
                channels.put(channel.id, channel);
                if (HONDA.equals(channel.name)) channel.requestAuth();
                else {
                    for (Channel other : channels.values()) {
                        if (HONDA.equals(other.name) && other.stage == 2) channel.requestAuth();
                    }
                }
            } else {
                protocols.remove(channel.name);
                host.status("Radio declined an iAP data session (" + status + ")");
            }
            openNext();
        } else if (command == 0x43) {
            for (Channel channel : channels.values()) {
                if (channel.startTxn == txn) {
                    channel.startTxn = -1;
                    if (status == 0) {
                        channel.started = true;
                        channel.send(8, join(bytes(1), ascii(activeApp + "\0")));
                    }
                }
            }
        }
    }

    private final class Channel {
        final int id;
        final String name;
        final ByteArrayOutputStream body = new ByteArrayOutputStream();
        int stage;
        int startTxn = -1;
        int metadata;
        boolean started;
        boolean ready;
        boolean nameRetried;
        boolean escaped;
        boolean framed;

        Channel(int id, String name) {
            this.id = id;
            this.name = name;
        }

        void reset() {
            stage = metadata = 0;
            startTxn = -1;
            started = ready = nameRetried = escaped = framed = false;
            body.reset();
        }

        void requestAuth() throws IOException {
            stage = 1;
            send(0, bytes(0));
        }

        void send(int message, byte[] data) throws IOException {
            transaction = (transaction + 1) & 0xffff;
            reply(0, 0x43, transaction, join(word(id), commonLink(message, data)));
        }

        void read(byte[] payload, int offset) throws IOException {
            for (int i = offset; i < payload.length; i++) {
                int value = u(payload[i]);
                if (escaped) {
                    escaped = false;
                    if (value == 2) {
                        body.reset();
                        framed = true;
                    } else if (framed && value == 3) {
                        byte[] decoded = body.toByteArray();
                        body.reset();
                        framed = false;
                        handleFrame(decoded);
                    } else if (framed && value == 0x9f) {
                        body.write(value);
                    } else {
                        body.reset();
                        framed = false;
                    }
                } else if (value == 0x9f) {
                    escaped = true;
                } else if (framed) {
                    body.write(value);
                }
                if (body.size() > 65536) resetFrame();
            }
        }

        void resetFrame() {
            escaped = framed = false;
            body.reset();
        }

        void handleFrame(byte[] decoded) throws IOException {
            if (decoded.length < 2 || xor(decoded) != 0 || activeApp == null) return;
            int message = u(decoded[0]);
            byte[] payload = Arrays.copyOfRange(decoded, 1, decoded.length - 1);
            if (restartNeeded) return;
            if (message == 1 && stage == 1 && (Arrays.equals(payload, bytes(0,0x10,0,0,0,0))
                    || Arrays.equals(payload, bytes(0,0x10,0,1,0,0)))) {
                stage = 2;
                send(0, bytes(1, 1));
                if (GENERAL.equals(name)) {
                    startTxn = transaction;
                } else {
                    for (Channel channel : channels.values()) {
                        if (GENERAL.equals(channel.name) && channel.stage == 0) channel.requestAuth();
                    }
                }
            } else if (message == 9 && payload.length == 1 && started) {
                switch (payload[0]) {
                    case 1:
                        send(8, join(bytes(1), ascii(activeApp + "\0")));
                        break;
                    case 2:
                        send(8, join(bytes(2), ascii("HLauncher Mirror\0")));
                        metadata |= 1;
                        break;
                    case 3:
                        send(8, bytes(3, 1));
                        metadata |= 2;
                        break;
                    default:
                        break;
                }
            } else if (message == 0x62 && started && Arrays.equals(payload, bytes(0x10, 0xff))) {
                send(0x63, bytes(0x10, 0x60));
                if (!ready) {
                    send(0x10, bytes());
                    ready = true;
                    host.status("HondaLink ready. Touch the radio screen.");
                }
            } else if (message == 1 && started && metadata == 3 && Arrays.equals(payload, bytes(0x13))) {
                send(0, bytes(0x13, 1));
            } else if (message == 0xb1 && Arrays.equals(payload, bytes(0))) {
                send(0xb2, join(bytes(0, manufacturer.length), manufacturer, bytes(model.length),
                        model, bytes(0x06,0x0c, deviceId.length), deviceId, bytes(0,0,0,0,0,0xff)));
            } else if (message == 0xb1 && payload.length == 13 && payload[0] == 1) {
                host.status("HondaLink application authentication result " + u(payload[1]));
            } else if (message == 0xb3 && Arrays.equals(payload, bytes(0))) {
                restartNeeded = true;
                host.resetTouch();
                host.status("HondaLink app closed. Reopen it on the radio.");
            } else if (message == 0x43 && stage == 2) {
                host.touch(payload);
            }
        }
    }

    private void ack(int txn, int status, int command) throws IOException {
        reply(0, 2, txn, bytes(status, command));
    }

    private void reply(int lingo, int command, int txn, byte[] data) throws IOException {
        host.send(packet(join(bytes(lingo, command), word(txn), data)));
    }

    static byte[] packet(byte[] payload) {
        byte[] size = payload.length < 256 ? bytes(payload.length) : join(bytes(0), word(payload.length));
        int sum = 0;
        for (byte value : size) sum += u(value);
        for (byte value : payload) sum += u(value);
        return join(bytes(0x55), size, payload, bytes(-sum));
    }

    static byte[] commonLink(int message, byte[] payload) {
        byte[] data = join(bytes(message), payload);
        ByteArrayOutputStream framed = new ByteArrayOutputStream();
        framed.write(0x9f);
        framed.write(2);
        for (byte value : join(data, bytes(xor(data)))) {
            framed.write(u(value));
            if (u(value) == 0x9f) framed.write(0x9f);
        }
        framed.write(0x9f);
        framed.write(3);
        return framed.toByteArray();
    }

    private static int xor(byte[] data) {
        int checksum = 0;
        for (byte value : data) checksum ^= u(value);
        return checksum;
    }

    static int u(byte value) { return value & 255; }
    static int word(byte[] data, int offset) { return u(data[offset]) * 256 + u(data[offset + 1]); }
    static byte[] word(int number) { return bytes(number >>> 8, number); }
    static byte[] ascii(String value) { return value.getBytes(StandardCharsets.US_ASCII); }
    static byte[] slice(byte[] data, int offset) { return Arrays.copyOfRange(data, offset, data.length); }

    private static String cString(byte[] data, int start, int end) {
        int stop = start;
        while (stop < end && data[stop] != 0) stop++;
        return new String(data, start, stop - start, StandardCharsets.US_ASCII);
    }

    static byte[] bytes(int... values) {
        byte[] result = new byte[values.length];
        for (int i = 0; i < values.length; i++) result[i] = (byte) values[i];
        return result;
    }

    static byte[] join(byte[]... parts) {
        int size = 0;
        for (byte[] part : parts) size += part.length;
        byte[] result = new byte[size];
        int start = 0;
        for (byte[] part : parts) {
            System.arraycopy(part, 0, result, start, part.length);
            start += part.length;
        }
        return result;
    }
}
