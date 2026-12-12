package com.riseon.cockdex;

import org.json.JSONArray;
import org.json.JSONObject;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.HashSet;
import java.util.List;
import java.util.Set;
import java.util.UUID;

/** Transport descriptors are hints for the UI; the paired PC validates each choice again. */
final class NotificationActions {
    final String id, label;
    final boolean reply;

    private NotificationActions(String id, String label, boolean reply) {
        this.id = id; this.label = label; this.reply = reply;
    }

    static List<NotificationActions> parse(String source) {
        List<NotificationActions> result = new ArrayList<>();
        if (source == null || source.length() > 8192) return result;
        try {
            JSONArray values = new JSONArray(source);
            Set<String> seen = new HashSet<>();
            for (int index = 0; index < values.length() && index < 3; index++) {
                JSONObject value = values.optJSONObject(index);
                if (value == null || !(value.opt("id") instanceof String) || !(value.opt("label") instanceof String)
                        || value.has("reply") && !(value.opt("reply") instanceof Boolean)) continue;
                String id = value.getString("id"), label = NotificationPreview.clean(value.getString("label"), 60, false);
                if (!validChoice(id) || label.isEmpty() || !seen.add(id)) continue;
                result.add(new NotificationActions(id, label, value.optBoolean("reply", false)));
            }
        } catch (Exception invalid) { result.clear(); }
        return result;
    }

    static boolean validChoice(String id) { return id != null && id.matches("[a-z0-9_-]{1,40}"); }

    static String operation(String server, String thread, String key, String choice) {
        return UUID.nameUUIDFromBytes((server + "\n" + thread + "\n" + key + "\n" + choice)
                .getBytes(StandardCharsets.UTF_8)).toString();
    }
}
