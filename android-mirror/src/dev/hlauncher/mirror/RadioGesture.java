// SPDX-License-Identifier: GPL-3.0-only
package dev.hlauncher.mirror;

import java.util.ArrayList;
import java.util.List;

/** HLauncher touch.py layout: two stable five-byte slots, independent down/move/up actions. */
final class RadioGesture {
    static final class Point {
        final float x, y;
        Point(float x, float y) { this.x = x; this.y = y; }
    }
    static final class Contact {
        final int slot;
        final long start;
        long end;
        boolean active = true;
        final List<Point> points = new ArrayList<>();
        Contact(int slot, long start) { this.slot = slot; this.start = start; }
    }
    static final class Result {
        final List<Contact> contacts;
        final long duration;
        Result(List<Contact> contacts, long duration) { this.contacts = contacts; this.duration = duration; }
    }

    private final Contact[] slots = new Contact[2];
    private final List<Contact> contacts = new ArrayList<>();
    private long began;
    boolean idle() { return contacts.isEmpty(); }
    void clear() { contacts.clear(); slots[0] = slots[1] = null; }

    static boolean valid(byte[] payload) {
        if (payload.length == 4) return payload[3] == 0;
        if (payload.length != 14 || (payload[3] != 1 && payload[3] != 2)) return false;
        for (int at : new int[]{4, 9}) {
            int action = HondaSession.u(payload[at]);
            if (action == 0 || action == 255) continue;
            if ((action != 1 && action != 2) || (payload[at + 1] & 0x80) != 0 || (payload[at + 3] & 0x80) != 0) return false;
        }
        return true;
    }

    Result feed(byte[] payload, long now) {
        if (!valid(payload)) return null;
        if (idle()) {
            if (payload.length == 4 || (payload[4] != 1 && payload[9] != 1)) return null;
            began = now;
        }
        long elapsed = Math.max(0, Math.min(4000, now - began));
        if (payload.length == 4) {
            for (Contact contact : contacts) if (contact.active) { contact.active = false; contact.end = elapsed; }
        } else for (int slot = 0; slot < 2; slot++) {
            int at = 4 + slot * 5;
            int action = HondaSession.u(payload[at]);
            Contact contact = slots[slot];
            if (action == 1 && contact == null) {
                contact = new Contact(slot, elapsed); slots[slot] = contact; contacts.add(contact);
            }
            if (contact == null || !contact.active) continue; // No orphan move or post-pinch tap.
            if (action == 1 || action == 2) {
                Point point = new Point(HondaSession.word(payload, at + 1) / 32767f,
                        HondaSession.word(payload, at + 3) / 32767f);
                if (contact.points.size() == 256) contact.points.remove(1);
                if (contact.points.isEmpty() || contact.points.get(contact.points.size() - 1).x != point.x
                        || contact.points.get(contact.points.size() - 1).y != point.y) contact.points.add(point);
            } else if (action == 255) { contact.active = false; contact.end = elapsed; }
        }
        for (Contact contact : contacts) if (contact.active) return null;
        if (contacts.isEmpty()) return null;
        Result result = new Result(new ArrayList<>(contacts), elapsed);
        clear();
        return result;
    }
}
