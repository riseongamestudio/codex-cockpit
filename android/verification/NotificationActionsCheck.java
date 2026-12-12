package com.riseon.cockdex;

import java.util.List;

/** Validate the untrusted push descriptors before creating Android actions. */
public final class NotificationActionsCheck {
    private static void expect(boolean condition, String message) {
        if (!condition) throw new AssertionError(message);
    }

    public static void main(String[] args) {
        List<NotificationActions> valid = NotificationActions.parse("[{\"id\":\"accept\",\"label\":\"Cho phép\"},{\"id\":\"answer\",\"label\":\"Trả lời\",\"reply\":true}]");
        expect(valid.size() == 2 && !valid.get(0).reply && valid.get(1).reply, "approval and reply descriptors");
        expect(NotificationActions.parse(null).isEmpty() && NotificationActions.parse("invalid").isEmpty(), "missing or malformed payload");
        expect(NotificationActions.parse(" ".repeat(8193)).isEmpty(), "input bound");
        expect(NotificationActions.parse("[{\"id\":\"accept\",\"label\":\"Yes\"},{\"id\":\"accept\",\"label\":\"Again\"}]").size() == 1, "duplicate gestures omitted");
        expect(NotificationActions.parse("[{\"id\":\"bad/path\",\"label\":\"No\"},{\"id\":2,\"label\":\"No\"},{\"id\":\"ok\",\"label\":\"No\",\"reply\":\"true\"}]").isEmpty(), "strict identifiers and types");
        expect(NotificationActions.parse("[{\"id\":\"ok\",\"label\":\" \\u202e\\u0000 \"}]").isEmpty(), "empty sanitized labels omitted");
        String label = NotificationActions.parse("[{\"id\":\"ok\",\"label\":\"" + "🐶".repeat(100) + "\"}]").get(0).label;
        expect(label.codePointCount(0, label.length()) == 60 && !Character.isHighSurrogate(label.charAt(label.length()-1)), "bounded whole Unicode labels");
        String operation = NotificationActions.operation("server", "thread", "key", "accept");
        expect(operation.equals(NotificationActions.operation("server", "thread", "key", "accept")), "repeated gesture has stable operation ID");
        expect(!operation.equals(NotificationActions.operation("server", "thread", "key2", "accept")), "distinct requests have distinct operation IDs");
        expect(!operation.equals(NotificationActions.operation("server", "thread", "key", "deny")), "distinct choices remain distinct");
        expect(NotificationActions.parse("[{\"id\":\"a\",\"label\":\"A\"},{\"id\":\"b\",\"label\":\"B\"},{\"id\":\"c\",\"label\":\"C\"},{\"id\":\"d\",\"label\":\"D\"}]").size() == 3, "at most three actions");
        System.out.println("PASS notification actions: strict descriptors, Unicode bounds, malformed input and stable request IDs");
    }
}
