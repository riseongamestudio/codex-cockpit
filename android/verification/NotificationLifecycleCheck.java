package com.riseon.cockdex;

import java.util.HashMap;
import java.util.Map;

public final class NotificationLifecycleCheck {
    private static void require(boolean condition, String message) {
        if (!condition) throw new AssertionError(message);
    }

    public static void main(String[] args) {
        Map<String, Long> resolved = new HashMap<>();
        String key = "server/thread/request";
        NotificationLifecycle.resolve(resolved, key, 1000);
        require(NotificationLifecycle.isResolved(resolved, key, 1001), "Cancel before delayed show suppresses revival");
        require(!NotificationLifecycle.isResolved(resolved, "server/thread/other", 1001), "Another request stays visible");
        require(!NotificationLifecycle.isResolved(resolved, "other/thread/request", 1001), "Another PC is isolated");
        require(!NotificationLifecycle.isResolved(resolved, key, 1000 + NotificationLifecycle.RETENTION_MS), "Old state expires");
        for (int i = 0; i < 600; i++) NotificationLifecycle.resolve(resolved, "request-" + i, 2000 + i);
        require(resolved.size() == NotificationLifecycle.MAX_RESOLVED, "Persistent cancellation state is bounded");
        require(NotificationLifecycle.isResolved(resolved, "request-599", 3000), "Newest state survives pruning");
        NotificationLifecycle.resolve(resolved, "new-day", NotificationLifecycle.RETENTION_MS + 5000);
        require(resolved.size() == 1, "Expired history is pruned when the next request resolves");
        System.out.println("PASS notification lifecycle: out-of-order show suppression, request/server isolation, expiry and bounded state");
    }
}
