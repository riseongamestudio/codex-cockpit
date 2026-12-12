package com.riseon.cockdex;

import java.util.Comparator;
import java.util.Map;

/** Bounded tombstones stop delayed FCM deliveries from reviving resolved requests. */
final class NotificationLifecycle {
    static final int MAX_RESOLVED = 256;
    static final long RETENTION_MS = 24L * 60 * 60 * 1000;

    private NotificationLifecycle() { }

    static void resolve(Map<String, Long> resolved, String identity, long now) {
        resolved.entrySet().removeIf(entry -> entry.getValue() <= now);
        resolved.put(identity, now + RETENTION_MS);
        while (resolved.size() > MAX_RESOLVED) {
            String oldest = resolved.entrySet().stream()
                    .min(Comparator.comparingLong(Map.Entry::getValue)).get().getKey();
            resolved.remove(oldest);
        }
    }

    static boolean isResolved(Map<String, Long> resolved, String identity, long now) {
        return resolved.getOrDefault(identity, 0L) > now;
    }
}
