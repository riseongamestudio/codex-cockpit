package com.riseon.cockdex;

/** Pure Java checks; no Android framework, push token, network or device required. */
public final class NotificationPreviewCheck {
    private static void expect(boolean condition, String message) {
        if (!condition) throw new AssertionError(message);
    }

    public static void main(String[] args) {
        expect(NotificationPreview.title("Publisher · Cần trả lời", "Cockdex").equals("Publisher · Cần trả lời"), "chat context remains in title");
        expect(NotificationPreview.body("Cho phép tải từ docs.google.com?\nChọn một phạm vi.").equals("Cho phép tải từ docs.google.com?\nChọn một phạm vi."), "expanded preview preserves lines");
        expect(NotificationPreview.title(null, "Cockdex").equals("Cockdex"), "old payload title fallback");
        expect(NotificationPreview.body(" \t\n").equals("Có câu hỏi hoặc yêu cầu duyệt mới"), "old or empty payload body fallback");
        expect(NotificationPreview.title("A\r\nB\tC", "Cockdex").equals("A B C"), "title is a single line");
        expect(NotificationPreview.title("\u202ePublisher\u0000", "Cockdex").equals("Publisher"), "format and control characters omitted");
        String emoji = new String(Character.toChars(0x1f436));
        String bounded = NotificationPreview.body(emoji.repeat(700));
        expect(bounded.codePointCount(0, bounded.length()) == 600, "body bound counts complete code points");
        expect(!Character.isHighSurrogate(bounded.charAt(bounded.length() - 1)), "no broken surrogate at limit");
        expect(NotificationPreview.title("x".repeat(200), "Cockdex").length() == 160, "title bound");
        System.out.println("PASS notification previews: contextual text, multiline expansion, old-server fallbacks, controls and Unicode bounds");
    }
}
