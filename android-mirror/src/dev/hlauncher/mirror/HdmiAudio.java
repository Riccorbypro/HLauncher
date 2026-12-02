// SPDX-License-Identifier: GPL-3.0-only
package dev.hlauncher.mirror;

import android.content.Context;
import android.media.AudioAttributes;
import android.media.AudioDeviceInfo;
import android.media.AudioFormat;
import android.media.AudioManager;
import android.media.AudioTrack;
import java.util.concurrent.atomic.AtomicBoolean;

/** Diagnostics and a five-second test for OUR AudioTrack. Does not pretend to route another UID's audio. */
final class HdmiAudio {
    private static final AtomicBoolean testing = new AtomicBoolean();
    private static boolean hdmi(AudioDeviceInfo device) {
        return device.getType() == AudioDeviceInfo.TYPE_HDMI || device.getType() == AudioDeviceInfo.TYPE_HDMI_ARC
                || device.getType() == AudioDeviceInfo.TYPE_HDMI_EARC;
    }
    static String describe(Context context) {
        StringBuilder text = new StringBuilder("Android audio outputs:");
        for (AudioDeviceInfo device : context.getSystemService(AudioManager.class).getDevices(AudioManager.GET_DEVICES_OUTPUTS)) {
            text.append("\n").append(hdmi(device) ? "HDMI: " : "type " + device.getType() + ": ")
                    .append(device.getProductName()).append("; rates ").append(java.util.Arrays.toString(device.getSampleRates()));
        }
        return text.toString();
    }
    static void test(Context context) {
        if (!testing.compareAndSet(false, true)) return;
        Context app = context.getApplicationContext();
        new Thread(() -> {
            AudioTrack track = null;
            try {
                AudioDeviceInfo selected = null;
                for (AudioDeviceInfo device : app.getSystemService(AudioManager.class).getDevices(AudioManager.GET_DEVICES_OUTPUTS))
                    if (hdmi(device)) { selected = device; break; }
                if (selected == null) { RadioService.record("No HDMI audio endpoint advertised by Android. Check adapter/display audio negotiation."); return; }
                int rate = 48000;
                int[] rates = selected.getSampleRates();
                if (rates.length > 0 && !contains(rates, rate)) {
                    if (contains(rates, 44100)) rate = 44100;
                    else if (contains(rates, 32000)) rate = 32000;
                    else { RadioService.record("HDMI has no supported 32/44.1/48 kHz test rate."); return; }
                }
                AudioFormat format = new AudioFormat.Builder().setSampleRate(rate)
                        .setEncoding(AudioFormat.ENCODING_PCM_16BIT).setChannelMask(AudioFormat.CHANNEL_OUT_STEREO).build();
                track = new AudioTrack.Builder().setAudioAttributes(new AudioAttributes.Builder()
                        .setUsage(AudioAttributes.USAGE_MEDIA).setContentType(AudioAttributes.CONTENT_TYPE_MUSIC).build())
                        .setAudioFormat(format).setBufferSizeInBytes(Math.max(rate * 2,
                                AudioTrack.getMinBufferSize(rate, AudioFormat.CHANNEL_OUT_STEREO, AudioFormat.ENCODING_PCM_16BIT)))
                        .setTransferMode(AudioTrack.MODE_STREAM).build();
                if (!track.setPreferredDevice(selected)) { RadioService.record("Android refused HDMI for the test AudioTrack."); return; }
                AudioManager manager = app.getSystemService(AudioManager.class);
                RadioService.record("HDMI test volume: default media " + manager.getStreamVolume(AudioManager.STREAM_MUSIC)
                        + "/" + manager.getStreamMaxVolume(AudioManager.STREAM_MUSIC) + "; muted "
                        + manager.isStreamMute(AudioManager.STREAM_MUSIC) + "; audio mode " + manager.getMode()
                        + "; Bluetooth SCO on " + manager.isBluetoothScoOn() + ". Device-specific HDMI volume may differ.");
                RadioService.record("HDMI test starting: 1 second silence, then left / right / stereo tones over 5 seconds.");
                track.play();
                int total = rate * 5;
                int chunkFrames = rate / 10;
                short[] pcm = new short[chunkFrames * 2];
                int written = 0;
                for (int base = 0; base < total; base += chunkFrames) {
                    int frames = Math.min(chunkFrames, total - base);
                    for (int i = 0; i < frames; i++) {
                        double seconds = (base + i) / (double)rate;
                        double began = seconds >= 3.5 ? 3.5 : seconds >= 2.25 ? 2.25 : 1;
                        boolean tone = seconds >= began && seconds < began + 1;
                        double envelope = tone ? Math.max(0, Math.min(1,
                                Math.min(seconds - began, began + 1 - seconds) / .025)) : 0;
                        double frequency = began == 2.25 ? 660 : 440;
                        short sample = (short)(Math.sin(seconds * 2 * Math.PI * frequency) * 3276 * envelope);
                        pcm[2 * i] = began == 2.25 ? 0 : sample;
                        pcm[2 * i + 1] = began == 1 ? 0 : sample;
                    }
                    int samples = frames * 2, offset = 0;
                    while (offset < samples) {
                        int amount = track.write(pcm, offset, samples - offset, AudioTrack.WRITE_BLOCKING);
                        if (amount <= 0) throw new IllegalStateException("AudioTrack write error " + amount);
                        offset += amount; written += amount;
                    }
                }
                android.os.SystemClock.sleep(650);
                AudioDeviceInfo actual = track.getRoutedDevice();
                RadioService.record("HDMI test: " + rate + " Hz / PCM16 stereo; samples written " + written
                        + "; playback frames " + Integer.toUnsignedLong(track.getPlaybackHeadPosition())
                        + "; underruns " + track.getUnderrunCount() + "; Android route "
                        + (actual == null ? "unreported" : actual.getProductName() + " (type " + actual.getType() + ")")
                        + ". Routing/frames do not prove audible reception at the radio.");
            } catch (RuntimeException error) { RadioService.record("HDMI audio test failed: " + error.getMessage()); }
            finally { if (track != null) track.release(); testing.set(false); }
        }, "HDMI audio test").start();
    }
    private static boolean contains(int[] values, int needle) { for (int value : values) if (value == needle) return true; return false; }
}
