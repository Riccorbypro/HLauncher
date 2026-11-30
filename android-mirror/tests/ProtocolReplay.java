// SPDX-License-Identifier: GPL-3.0-only
package dev.hlauncher.mirror;

import static dev.hlauncher.mirror.HondaSession.*;

import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.List;

final class ProtocolReplay implements HondaSession.Host {
    private final List<byte[]> sent = new ArrayList<>();
    private final List<byte[]> touch = new ArrayList<>();
    private final HondaSession session = new HondaSession(this, bytes(2, 1, 2, 3, 4, 5), "Example", "Phone");
    private final Path scratch;
    private int resets;
    private final List<String> buttons = new ArrayList<>();

    ProtocolReplay(Path scratch) { this.scratch = scratch; }

    @Override public void send(byte[] packet) { sent.add(packet); }
    @Override public void status(String message) {}
    @Override public void touch(byte[] payload) { touch.add(payload); }
    @Override public void resetTouch() { resets++; }
    @Override public void button(String name, boolean down) { buttons.add(name + ":" + down); }

    private static byte[] hex(String value) {
        String digits = value.replace(" ", "");
        byte[] data = new byte[digits.length() / 2];
        for (int i = 0; i < data.length; i++) data[i] = (byte) Integer.parseInt(digits.substring(i * 2, i * 2 + 2), 16);
        return data;
    }

    private void input(byte[] payload) throws IOException {
        byte[] encoded = packet(payload);
        // Feed one byte at a time to cover fragmented RFCOMM reads.
        for (byte b : encoded) session.feed(bytes(b), 1);
    }

    private void input(String payload) throws IOException { input(hex(payload)); }

    private byte[] next() {
        if (sent.isEmpty()) throw new AssertionError("Missing reply");
        byte[] data = sent.remove(0);
        return Arrays.copyOfRange(data, data[1] == 0 ? 4 : 2, data.length - 1);
    }

    private void expect(byte[] expected) {
        byte[] reply = next();
        if (!Arrays.equals(expected, reply)) {
            throw new AssertionError("Expected " + Arrays.toString(expected) + ", got " + Arrays.toString(reply));
        }
    }

    private void expect(String expected) { expect(hex(expected)); }

    private void done() {
        if (!sent.isEmpty()) throw new AssertionError("Unexpected replies: " + sent.size());
    }

    private void honda(int sid, int message, byte[] payload) throws IOException {
        input(join(hex("00420123"), word(sid), commonLink(message, payload)));
        expect("000201230042");
    }

    private void response(int txn, int sid, int message, byte[] payload) {
        expect(join(hex("0043"), word(txn), word(sid), commonLink(message, payload)));
    }

    private void authenticate(boolean corruptProof) throws Exception {
        input("00380001");
        expect("000200010038");
        input("00110002");
        expect("001200021000");
        input("004b000300");
        expect("004c0003000000000001002000");
        byte[] general = join(hex("000401"), ascii("jp.co.honda.rd.dispaudio.app.generals\0"));
        byte[] honda = join(hex("000402"), ascii("jp.co.honda.rd.dispaudio.app.hondalink\0"));
        input(join(hex("0039000402"), bytes(general.length), general, bytes(honda.length), honda));
        expect("003a00040204000400010400040002");
        input("003b000500");
        expect("003c000500");
        expect("00148000");
        byte[] der = Files.readAllBytes(scratch.resolve("cert.p7"));
        int split = der.length / 2;
        input(join(hex("0015800002000001"), Arrays.copyOf(der, split)));
        expect("000280000015");
        input(join(hex("0015800002000101"), slice(der, split)));
        expect("0016800000");
        byte[] challenge = next();
        if (challenge.length != 25 || word(challenge, 0) != 0x17 || word(challenge, 2) != 0x8001) {
            throw new AssertionError("Malformed challenge");
        }
        Path digest = scratch.resolve("digest.bin");
        Path signature = scratch.resolve("sig.bin");
        Files.write(digest, Arrays.copyOfRange(challenge, 4, 24));
        Process openssl = new ProcessBuilder("openssl", "pkeyutl", "-sign", "-inkey", scratch.resolve("key.pem").toString(),
                "-in", digest.toString(), "-out", signature.toString(), "-pkeyopt", "digest:sha1").inheritIO().start();
        if (openssl.waitFor() != 0) throw new AssertionError("Test signature failed");
        byte[] proof = Files.readAllBytes(signature);
        if (corruptProof) proof[proof.length - 1] ^= 1;
        input(join(hex("00188001"), proof));
        expect(corruptProof ? "0019800101" : "0019800100");
        done();
    }

    private void open() throws IOException {
        input("040026001101");
        expect("0400010011000026");
        done();
        input(join(hex("00640010000000"), ascii(LAUNCHER + "\0")));
        expect("000200100064");
        expect("003f8101010101");
        input("00418101003f");
        expect("003f8102010202");
        input("00418102003f");
        response(0x8201, 0x102, 0, bytes(0));
        done();
    }

    private int ready(int txn) throws IOException {
        honda(0x102, 1, hex("001000010000"));
        response(++txn, 0x102, 0, bytes(1, 1));
        response(++txn, 0x101, 0, bytes(0));
        honda(0x101, 1, hex("001000000000"));
        response(++txn, 0x101, 0, bytes(1, 1));
        input(join(hex("0041"), word(txn), hex("0043")));
        response(++txn, 0x101, 8, join(bytes(1), ascii(LAUNCHER + "\0")));
        honda(0x101, 9, bytes(2));
        response(++txn, 0x101, 8, join(bytes(2), ascii("HLauncher Mirror\0")));
        honda(0x101, 9, bytes(3));
        response(++txn, 0x101, 8, bytes(3, 1));
        honda(0x101, 1, bytes(0x13));
        response(++txn, 0x101, 0, bytes(0x13, 1));
        honda(0x101, 0x62, bytes(0x10, 0xff));
        response(++txn, 0x101, 0x63, bytes(0x10, 0x60));
        response(++txn, 0x101, 0x10, bytes());
        done();
        return txn;
    }

    private void verifyTouch(int expected) throws IOException {
        byte[] rawTouch = hex("00009f0101159f013200ffffffff");
        // Two messages across EA packets, with a doubled escape byte across the boundary.
        byte[] frame = commonLink(0x43, rawTouch);
        int split = 6;
        input(join(hex("004201230101"), Arrays.copyOf(frame, split)));
        expect("000201230042");
        input(join(hex("004201230101"), slice(frame, split)));
        expect("000201230042");
        done();
        if (touch.size() != expected || !Arrays.equals(touch.get(expected - 1), rawTouch)) {
            throw new AssertionError("Touch payload was not delivered intact");
        }
    }

    public static void main(String[] args) throws Exception {
        ProtocolReplay replay = new ProtocolReplay(Path.of(args[0]));
        replay.authenticate(true);
        replay.input("0200000108"); replay.done();
        if (!replay.buttons.isEmpty()) throw new AssertionError("Unauthenticated remote accepted");
        replay.input(join(hex("00640010000000"), ascii(LAUNCHER + "\0")));
        replay.done();
        replay.authenticate(false);
        replay.input("0200000108"); replay.input("0200000208");
        replay.input("0200000300"); replay.input("020000040001");
        replay.input("020000050000"); replay.input("0200000620"); replay.input("0200000700");
        replay.done();
        if (!replay.buttons.equals(Arrays.asList("next:true", "next:false", "play:true", "play:false")))
            throw new AssertionError("iAP button edge/bank mapping: " + replay.buttons);
        replay.open();
        int txn = replay.ready(0x8201);
        replay.verifyTouch(1);
        replay.honda(0x101, 0xb3, bytes(0));
        replay.honda(0x101, 0x43, bytes(0, 0, 0, 0));
        if (replay.touch.size() != 1 || replay.resets != 3) throw new AssertionError("Touch survived app close");
        replay.input(join(hex("00640010000000"), ascii(LAUNCHER + "\0")));
        replay.expect("000200100064");
        replay.response(++txn, 0x102, 0, bytes(0));
        replay.ready(txn);
        replay.verifyTouch(2);
        System.out.println("PASS: iAP proof success and rejection, HondaLink launch and readiness, fragmented touch, and same-link relaunch");
    }
}
