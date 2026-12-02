// SPDX-License-Identifier: GPL-3.0-only
package dev.hlauncher.mirror;

import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.app.Service;
import android.bluetooth.BluetoothAdapter;
import android.bluetooth.BluetoothManager;
import android.bluetooth.BluetoothServerSocket;
import android.bluetooth.BluetoothSocket;
import android.content.Intent;
import android.os.Build;
import android.os.IBinder;
import android.util.Log;

import java.io.Closeable;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.security.SecureRandom;
import java.util.ArrayDeque;
import java.util.UUID;

public final class RadioService extends Service {
    static final String EXTRA_PEER = "pairedRadio";
    static final String STOP = "dev.hlauncher.mirror.STOP";
    private static final UUID HONDA = UUID.fromString("00000000-deca-fade-deca-deafdecacafe");
    private static final UUID SERIAL = UUID.fromString("00001101-0000-1000-8000-00805f9b34fb");
    private static final String NOTIFICATION = "hondalink";
    private static final ArrayDeque<String> LOG = new ArrayDeque<>();
    static volatile boolean running;
    static volatile boolean listening;
    private volatile Listener control;
    private volatile Listener serial;
    private HeadunitDisplay output;

    static synchronized void record(String message) {
        Log.i("HLauncherMirror", message);
        if (LOG.size() == 40) LOG.removeFirst();
        LOG.addLast(message);
    }

    static synchronized String diagnostics() {
        return String.join("\n", LOG);
    }

    @Override public int onStartCommand(Intent intent, int flags, int startId) {
        if (intent == null || STOP.equals(intent.getAction())) {
            stopSelf();
            return START_NOT_STICKY;
        }
        if (control != null) { HeadunitDisplay.resume(); return START_NOT_STICKY; }
        getSystemService(NotificationManager.class).createNotificationChannel(
                new NotificationChannel(NOTIFICATION, "HondaLink connection", NotificationManager.IMPORTANCE_LOW));
        int immutable = PendingIntent.FLAG_IMMUTABLE | PendingIntent.FLAG_UPDATE_CURRENT;
        Notification note = new Notification.Builder(this, NOTIFICATION)
                .setSmallIcon(android.R.drawable.stat_sys_data_bluetooth)
                .setContentTitle("HondaLink Headunit")
                .setContentText("HDMI Android Auto and HondaLink touch remain active while you use your phone")
                .setContentIntent(PendingIntent.getActivity(this, 0, new Intent(this, MainActivity.class), immutable))
                .addAction(new Notification.Action.Builder(null, "Stop",
                        PendingIntent.getService(this, 1, new Intent(this, RadioService.class).setAction(STOP), immutable)).build())
                .setOngoing(true).build();
        try {
            startForeground(1, note);
        } catch (SecurityException e) {
            record("Could not start Bluetooth service. Check Nearby devices permission.");
            stopSelf();
            return START_NOT_STICKY;
        }

        String peer = intent.getStringExtra(EXTRA_PEER);
        running = true;
        if (output == null) output = new HeadunitDisplay(this);
        else HeadunitDisplay.resume();
        BluetoothManager bluetooth = getSystemService(BluetoothManager.class);
        BluetoothAdapter adapter = bluetooth == null ? null : bluetooth.getAdapter();
        try {
            if (adapter == null || !adapter.isEnabled() || peer == null || adapter.getBondedDevices().stream()
                    .noneMatch(device -> peer.equals(device.getAddress()))) {
                record("HDMI session active. Turn on Bluetooth and select a paired radio for HondaLink touch.");
                return START_NOT_STICKY;
            }
        } catch (SecurityException e) {
            record("Bluetooth permission is missing.");
            stopSelf();
            return START_NOT_STICKY;
        }

        control = new Listener(adapter, peer, true);
        serial = new Listener(adapter, peer, false);
        listening = true;
        control.start();
        serial.start();
        return START_NOT_STICKY;
    }

    @Override public IBinder onBind(Intent intent) { return null; }

    @Override public void onDestroy() {
        if (control != null) control.shutdown();
        if (serial != null) serial.shutdown();
        TouchService.cancelRadioTouch();
        running = false;
        listening = false;
        if (output != null) output.close();
        record("Listener stopped");
        stopForeground(STOP_FOREGROUND_REMOVE);
        super.onDestroy();
    }

    private byte[] deviceId() {
        android.content.SharedPreferences settings = getSharedPreferences("mirror", MODE_PRIVATE);
        String saved = settings.getString("device_id", null);
        if (saved != null && saved.length() == 12) {
            byte[] id = new byte[6];
            for (int i = 0; i < id.length; i++) id[i] = (byte) Integer.parseInt(saved.substring(i * 2, i * 2 + 2), 16);
            return id;
        }
        byte[] id = new byte[6];
        new SecureRandom().nextBytes(id);
        id[0] = (byte) ((id[0] & 0xfc) | 2);
        StringBuilder encoded = new StringBuilder();
        for (byte value : id) encoded.append(String.format(java.util.Locale.ROOT, "%02x", HondaSession.u(value)));
        settings.edit().putString("device_id", encoded.toString()).apply();
        return id;
    }

    private final class Listener extends Thread {
        private final BluetoothAdapter adapter;
        private final String peer;
        private final boolean honda;
        private volatile boolean closed;
        private BluetoothServerSocket server;
        private BluetoothSocket client;

        Listener(BluetoothAdapter adapter, String peer, boolean honda) {
            super(honda ? "HondaLink RFCOMM" : "Serial RFCOMM");
            this.adapter = adapter;
            this.peer = peer;
            this.honda = honda;
        }

        @Override public void run() {
            String name = honda ? "HondaLink" : "Serial Port";
            while (!closed) {
                try (BluetoothServerSocket listener = adapter.listenUsingRfcommWithServiceRecord(
                        "HLauncher Mirror", honda ? HONDA : SERIAL)) {
                    synchronized (this) {
                        if (closed) return;
                        server = listener;
                    }
                    record(name + " service advertised. Channel assigned by Android.");
                    while (!closed) {
                        try (BluetoothSocket socket = listener.accept()) {
                            synchronized (this) {
                                if (closed) return;
                                client = socket;
                            }
                            if (!peer.equals(socket.getRemoteDevice().getAddress())) {
                                record(name + " rejected a different Bluetooth device");
                                continue;
                            }
                            record(name + " connected");
                            try {
                                read(socket);
                            } catch (IOException e) {
                                if (!closed) record(name + " stream ended: " + e.getMessage());
                            } finally {
                                if (honda && !closed) TouchService.cancelRadioTouch();
                            }
                            if (!closed) record(name + " disconnected. Waiting for radio.");
                        } finally {
                            synchronized (this) { client = null; }
                        }
                    }
                } catch (IOException | SecurityException e) {
                    if (!closed) record(name + " listener error: " + e.getMessage());
                } finally {
                    synchronized (this) { server = null; }
                }
                if (!closed) {
                    try {
                        Thread.sleep(4000);
                    } catch (InterruptedException e) {
                        return;
                    }
                }
            }
        }

        private void read(BluetoothSocket socket) throws IOException {
            InputStream input = socket.getInputStream();
            OutputStream output = socket.getOutputStream();
            HondaSession session = honda ? new HondaSession(new HondaSession.Host() {
                @Override public void send(byte[] packet) throws IOException { output.write(packet); }
                @Override public void status(String message) { record(message); }
                @Override public void touch(byte[] payload) {
                    if (!closed) TouchService.receive(payload);
                }
                @Override public void resetTouch() { TouchService.cancelRadioTouch(); }
                @Override public void button(String name, boolean down) {
                    if (!closed && down && getSharedPreferences("mirror", MODE_PRIVATE).getBoolean("iapMedia", true)) new android.os.Handler(android.os.Looper.getMainLooper()).post(
                            () -> RadioControls.send(RadioService.this, RadioControls.key(name), "Honda iAP"));
                }
            }, deviceId(), Build.MANUFACTURER, Build.MODEL) : null;
            byte[] buffer = new byte[4096];
            int size;
            while (!closed && (size = input.read(buffer)) != -1) {
                if (session != null) session.feed(buffer, size);
            }
        }

        synchronized void shutdown() {
            closed = true;
            close(client);
            close(server);
            interrupt();
        }

        private void close(Closeable socket) {
            if (socket == null) return;
            try {
                socket.close();
            } catch (IOException ignored) {
                // The connection is already being torn down.
            }
        }
    }
}
