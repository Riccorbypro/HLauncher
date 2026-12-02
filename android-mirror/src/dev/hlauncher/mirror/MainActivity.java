// SPDX-License-Identifier: GPL-3.0-only
package dev.hlauncher.mirror;

import android.Manifest;
import android.app.Activity;
import android.bluetooth.BluetoothAdapter;
import android.bluetooth.BluetoothDevice;
import android.bluetooth.BluetoothManager;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.hardware.display.DisplayManager;
import android.view.Display;
import android.os.Build;
import android.os.Bundle;
import android.os.Handler;
import android.provider.Settings;
import android.view.ViewGroup;
import android.widget.ArrayAdapter;
import android.widget.Button;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.Spinner;
import android.widget.TextView;

import java.util.ArrayList;
import java.util.Comparator;

public final class MainActivity extends Activity {
    private final ArrayList<BluetoothDevice> devices = new ArrayList<>();
    private final Handler handler = new Handler();
    private Spinner peers;
    private Button start;
    private TextView status;
    private TextView log;
    private String peerStatus = "";
    private boolean askedBluetooth;
    private final Runnable refresh = new Runnable() {
        @Override public void run() {
            updateStatus();
            handler.postDelayed(this, 400);
        }
    };

    @Override public void onCreate(Bundle savedInstance) {
        super.onCreate(savedInstance);
        ScrollView scroll = new ScrollView(this);
        LinearLayout layout = new LinearLayout(this);
        layout.setOrientation(LinearLayout.VERTICAL);
        int padding = (int) (getResources().getDisplayMetrics().density * 18);
        layout.setPadding(padding, padding, padding, padding);
        scroll.setOnApplyWindowInsetsListener((view, insets) -> {
            view.setPadding(insets.getSystemWindowInsetLeft(), insets.getSystemWindowInsetTop(),
                    insets.getSystemWindowInsetRight(), insets.getSystemWindowInsetBottom());
            return insets;
        });
        scroll.addView(layout);
        setContentView(scroll);

        label(layout, "HondaLink Headunit", 27);
        label(layout, "Android Auto on the radio. Connection controls here. Connect HDMI using Samsung DeX so you can keep using other phone apps.", 16);
        button(layout, "Bluetooth settings", () -> startActivity(new Intent(Settings.ACTION_BLUETOOTH_SETTINGS)));
        button(layout, "Enable radio touch in Accessibility", () -> startActivity(new Intent(Settings.ACTION_ACCESSIBILITY_SETTINGS)));
        peers = new Spinner(this);
        layout.addView(peers, new LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT, padding * 3));
        start = button(layout, "Start HondaLink listener", this::toggle);
        button(layout, "Connect selected radio", () -> startSession(true));
        button(layout, "Show Android Auto on HDMI", HeadunitDisplay::retry);
        button(layout, "Choose HDMI display", this::chooseDisplay);
        button(layout, "Calibrate radio touch on HDMI", () -> {
            if (!RadioService.running || !HeadunitDisplay.calibrate())
                RadioService.record("Start the listener, enable Accessibility and connect a separate HDMI display before calibrating.");
        });
        LinearLayout setup = new LinearLayout(this);
        setup.setOrientation(LinearLayout.VERTICAL); setup.setVisibility(android.view.View.GONE);
        button(layout, "Display, audio and touch setup", () -> setup.setVisibility(
                setup.getVisibility() == android.view.View.VISIBLE ? android.view.View.GONE : android.view.View.VISIBLE));
        layout.addView(setup);
        button(setup, "Apply OHU fullscreen / Fill / media audio profile", () -> HeadunitProfile.apply(this));
        label(setup, "Enable Allow external configuration in Open Headunit first. Applying this profile reconnects Android Auto. Fill removes OHU video margins; Samsung's caption and HDMI negotiation remain controlled by the system.", 14);
        button(setup, "Test HDMI sound (long left / right / stereo)", () -> HdmiAudio.test(this));
        button(setup, "Show / close native HDMI colour grid", () -> NativeHdmiTest.toggle(this));
        label(setup, "The grid is a diagnostic, not Android Auto. Photograph all four coloured edges. If testing screen-mirroring mode instead of DeX, the native grid still runs independently on HDMI. Close the grid before returning to AA.", 14);
        button(setup, "HDMI audio routing help", () -> new android.app.AlertDialog.Builder(this)
                .setMessage("Choose HDMI / Display device in Samsung Media output or DeX audio output. Keep HandsFreeLink calls enabled for native call/voice buttons. The companion cannot force Open Headunit's AudioTrack route. The OHU profile puts AA media/guidance on the media stream.")
                .setPositiveButton("Sound settings", (dialog, which) -> startActivity(new Intent(Settings.ACTION_SOUND_SETTINGS)))
                .setNegativeButton("Close", null).show());
        button(setup, "Show display and audio diagnostics", () -> {
            RadioService.record("Android " + Build.VERSION.RELEASE + "; SDK " + Build.VERSION.SDK_INT);
            for (String line : (HeadunitDisplay.displayInfo() + "\n" + HdmiAudio.describe(this)).split("\n")) RadioService.record(line);
        });
        button(setup, "Touch fit for bars on Honda 720×480 panel", () -> setPanelFit(true));
        button(setup, "Reset touch to full HDMI signal", () -> setPanelFit(false));
        label(setup, "Use the Honda touch fit only if the radio fits the whole HDMI picture inside its 720×480 panel with bars. It cannot fix HDMI timing or remove bars. Calibration is the measured alternative.", 14);
        android.widget.CheckBox iap = new android.widget.CheckBox(this);
        iap.setText("Forward HondaLink iAP media buttons (turn off if native Bluetooth double-skips)");
        iap.setChecked(getSharedPreferences("mirror", MODE_PRIVATE).getBoolean("iapMedia", true));
        iap.setOnCheckedChangeListener((button, checked) -> getSharedPreferences("mirror", MODE_PRIVATE).edit()
                .putBoolean("iapMedia", checked).apply());
        setup.addView(iap);
        label(layout, "The HDMI session starts when you open this app. First-time setup: complete Open Headunit's permissions and enable Self Mode. If Android Auto requires it, start its developer headunit server. Use Samsung DeX for a separate HDMI screen. Android Auto requests fullscreen and keeps the negotiated HDMI resolution. Radio touch controls the entire external display, including other apps and desktop controls.", 15);
        status = label(layout, "", 16);
        label(layout, "Connection log", 18);
        log = label(layout, "", 14);
        log.setTextIsSelectable(true);
    }

    private TextView label(LinearLayout group, String content, int size) {
        TextView text = new TextView(this);
        text.setText(content);
        text.setTextSize(size);
        text.setPadding(0, 6, 0, 6);
        group.addView(text);
        return text;
    }

    private void setPanelFit(boolean fitted) {
        android.graphics.Point size = TouchService.screenSize(this);
        if (size.x < 2 || size.y < 2) { RadioService.record("Connect HDMI before choosing touch fit."); return; }
        float[] frame = ProjectionPolicy.panelFit(size.x, size.y, fitted);
        String key = TouchService.calibrationKey(size);
        getSharedPreferences("mirror", MODE_PRIVATE).edit().putFloat(key + ".x", frame[0])
                .putFloat(key + ".y", frame[1]).putFloat(key + ".w", frame[2]).putFloat(key + ".h", frame[3]).apply();
        TouchService.cancelRadioTouch();
        RadioService.record(fitted ? "Honda 720×480 aspect-fit touch preset applied. Verify against radio targets; calibrate if off."
                : "Touch mapping reset to the full HDMI signal");
    }

    private Button button(LinearLayout group, String label, Runnable action) {
        Button button = new Button(this);
        button.setText(label);
        button.setAllCaps(false);
        button.setOnClickListener(view -> action.run());
        group.addView(button);
        return button;
    }

    @Override public void onResume() {
        super.onResume();
        loadPeers();
        if (RadioService.running) HeadunitDisplay.resume();
        else startSession(false);
        handler.post(refresh);
    }

    @Override public void onPause() {
        handler.removeCallbacks(refresh);
        super.onPause();
    }

    private void toggle() {
        Intent service = new Intent(this, RadioService.class);
        if (RadioService.running) {
            stopService(service);
            return;
        }
        startSession(true);
    }

    private void startSession(boolean selectedRadio) {
        if (!permitted()) {
            if (!askedBluetooth) {
                askedBluetooth = true;
                requestPermissions(new String[]{Manifest.permission.BLUETOOTH_CONNECT}, 1);
            }
            return;
        }
        loadPeersIfEmpty();
        int selected = peers.getSelectedItemPosition();
        String address = getSharedPreferences("mirror", MODE_PRIVATE).getString("peer", "");
        if (selected >= 0 && selected < devices.size()) {
            BluetoothDevice device = devices.get(selected);
            String name = name(device).toLowerCase(java.util.Locale.ROOT);
            if (selectedRadio || (!android.bluetooth.BluetoothAdapter.checkBluetoothAddress(address)
                    && (name.contains("handsfree") || name.contains("honda")))) address = device.getAddress();
        }
        if (android.bluetooth.BluetoothAdapter.checkBluetoothAddress(address))
            getSharedPreferences("mirror", MODE_PRIVATE).edit().putString("peer", address).apply();
        startForegroundService(new Intent(this, RadioService.class).putExtra(RadioService.EXTRA_PEER, address));
        if (Build.VERSION.SDK_INT >= 33 && checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS)
                != PackageManager.PERMISSION_GRANTED) requestPermissions(new String[]{Manifest.permission.POST_NOTIFICATIONS}, 2);
    }

    private void chooseDisplay() {
        ArrayList<Display> outputs = new ArrayList<>();
        for (Display display : getSystemService(DisplayManager.class).getDisplays(DisplayManager.DISPLAY_CATEGORY_PRESENTATION)) {
            if (display.getDisplayId() != Display.DEFAULT_DISPLAY && (display.getFlags() & Display.FLAG_PRIVATE) == 0)
                outputs.add(display);
        }
        if (outputs.isEmpty()) {
            new android.app.AlertDialog.Builder(this).setMessage("No separate display found. Connect HDMI and enable Samsung DeX. Ordinary screen mirroring cannot keep phone apps off the radio.")
                    .setPositiveButton("OK", null).show();
            return;
        }
        String[] names = new String[outputs.size()];
        for (int i = 0; i < names.length; i++) names[i] = outputs.get(i).getName() + " (" + outputs.get(i).getDisplayId() + ")";
        new android.app.AlertDialog.Builder(this).setTitle("HDMI display").setItems(names, (dialog, index) -> {
            getSharedPreferences("mirror", MODE_PRIVATE).edit().putString("display", HeadunitDisplay.key(outputs.get(index))).apply();
            HeadunitDisplay.retry();
        }).show();
    }

    private void loadPeersIfEmpty() {
        if (devices.isEmpty()) loadPeers();
    }

    private boolean permitted() {
        return Build.VERSION.SDK_INT < 31 ||
                checkSelfPermission(Manifest.permission.BLUETOOTH_CONNECT) == PackageManager.PERMISSION_GRANTED;
    }

    @Override public void onRequestPermissionsResult(int requestCode, String[] permissions, int[] result) {
        super.onRequestPermissionsResult(requestCode, permissions, result);
        loadPeers();
        if (requestCode == 1 && permitted()) startSession(false);
    }

    private void loadPeers() {
        devices.clear();
        ArrayList<String> names = new ArrayList<>();
        BluetoothManager bluetooth = getSystemService(BluetoothManager.class);
        BluetoothAdapter adapter = bluetooth == null ? null : bluetooth.getAdapter();
        if (!permitted()) {
            peerStatus = "Allow Nearby devices, then select the paired Honda radio.";
        } else if (adapter == null || !adapter.isEnabled()) {
            peerStatus = "Turn on Bluetooth and pair HandsFreeLink.";
        } else {
            devices.addAll(adapter.getBondedDevices());
            devices.sort(Comparator.comparing(MainActivity::name, String.CASE_INSENSITIVE_ORDER));
            peerStatus = devices.isEmpty() ? "No paired devices. Pair HandsFreeLink first." : "";
        }
        int preferred = 0;
        String saved = getSharedPreferences("mirror", MODE_PRIVATE).getString("peer", "");
        for (int index = 0; index < devices.size(); index++) {
            BluetoothDevice device = devices.get(index);
            names.add(name(device) + "  ·  " + device.getAddress());
            if (saved.equals(device.getAddress())) preferred = index;
        }
        if (names.isEmpty()) names.add("Select a paired radio");
        ArrayAdapter<String> items = new ArrayAdapter<>(this, android.R.layout.simple_spinner_item, names);
        items.setDropDownViewResource(android.R.layout.simple_spinner_dropdown_item);
        peers.setAdapter(items);
        peers.setSelection(preferred);
    }

    private static String name(BluetoothDevice device) {
        String name = device.getName();
        return name == null || name.isEmpty() ? "Bluetooth device" : name;
    }

    private void updateStatus() {
        start.setText(RadioService.running ? "Stop HDMI and HondaLink session"
                : permitted() ? "Start HondaLink listener" : "Allow Nearby devices");
        peers.setEnabled(!RadioService.listening && !devices.isEmpty());
        status.setText((RadioService.running ? "Open HondaLink on the radio." : peerStatus)
                + "\nRadio gestures received: " + TouchService.completedGestures
                + "  •  Android gestures delivered: " + TouchService.deliveredGestures
                + "\nTwo-contact gestures delivered: " + TouchService.deliveredPinches
                + "  •  iAP media controls: " + RadioControls.received
                + "\nAccessibility " + (TouchService.enabled() ? "enabled" : "off"));
        status.append("\n\n" + HeadunitDisplay.status() + "\n" + TouchService.outputStatus()
                + "\n\nOpening another phone app does not stop the session. Use Stop HDMI and HondaLink session to end it.");
        String current = RadioService.diagnostics();
        if (!current.contentEquals(log.getText())) log.setText(current);
    }
}
