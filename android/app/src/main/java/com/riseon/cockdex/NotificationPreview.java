package com.riseon.cockdex;

/** Bounded plain text from push data; older servers retain their generic fallback. */
final class NotificationPreview {
    private NotificationPreview() {}

    static String title(String value, String fallback) {
        String cleaned = clean(value, 160, false);
        return cleaned.isEmpty() ? clean(fallback, 160, false) : cleaned;
    }

    static String body(String value) {
        String cleaned = clean(value, 600, true);
        return cleaned.isEmpty() ? "Có câu hỏi hoặc yêu cầu duyệt mới" : cleaned;
    }

    static String clean(String value, int limit, boolean multiline) {
        if (value == null || limit <= 0) return "";
        StringBuilder result = new StringBuilder();
        boolean spacing = false;
        int count = 0;
        for (int offset = 0; offset < value.length() && count < limit;) {
            int point = value.codePointAt(offset);
            offset += Character.charCount(point);
            // Avoid invisible control text or split surrogate pairs in the system UI.
            int type = Character.getType(point);
            if (type == Character.FORMAT || type == Character.SURROGATE) continue;
            if (Character.isWhitespace(point) || Character.isSpaceChar(point)) {
                if (result.length() == 0) continue;
                if (multiline && (point == '\n' || point == '\r')) {
                    if (result.charAt(result.length() - 1) != '\n') {
                        result.append('\n');
                        count++;
                    }
                    spacing = true;
                } else if (!spacing) {
                    result.append(' ');
                    count++;
                    spacing = true;
                }
            } else if (!Character.isISOControl(point)) {
                result.appendCodePoint(point);
                count++;
                spacing = false;
            }
        }
        return result.toString().trim();
    }
}
