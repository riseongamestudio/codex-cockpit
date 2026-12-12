package com.riseon.cockdex;

import android.content.SharedPreferences;
import android.webkit.CookieManager;
import android.util.Log;
import com.google.firebase.messaging.FirebaseMessagingService;
import com.google.firebase.messaging.RemoteMessage;
import java.util.Map;

public final class PushAlerts extends FirebaseMessagingService {
    static final String ACTIVE_SERVER = "push_active_server";

    @Override public void onMessageReceived(RemoteMessage message) {
        SharedPreferences preferences = getSharedPreferences("cockpit", MODE_PRIVATE);
        Map<String, String> data = message.getData();
        String server = data.get("server_id"), thread = data.get("thread_id"), key = data.get("request_id");
        if (server == null || !server.equals(preferences.getString("paired_server_id", ""))
                || !RequestAlerts.validRequest(thread, key)) return;
        if ("request_resolved".equals(data.get("type"))) {
            RequestAlerts.markResolved(this, server, thread, key);
            Log.i("CockdexPush", "Resolved request notification removed");
            return;
        }
        if (!preferences.getBoolean(RequestAlerts.ENABLED, false) || !RequestAlerts.allowed(this)
                || RequestAlerts.wasResolved(this, server, thread, key)) return;
        long receivedAt = System.currentTimeMillis();
        try {
            String sent = data.get("sent_at_ms"), expires = data.get("expires_at_ms");
            if (sent != null) Log.i("CockdexPush", "FCM received; transit_ms=" + (receivedAt - Long.parseLong(sent)));
            if (expires != null && receivedAt > Long.parseLong(expires)) {
                Log.i("CockdexPush", "Ignored expired request notification");
                return;
            }
        } catch (NumberFormatException invalid) {
            return;
        }
        String cookie = CookieManager.getInstance().getCookie(preferences.getString("server_url", ""));
        if (cookie == null || !cookie.contains("monitor_control=")) return;
        if ("task_completed".equals(data.get("type"))) {
            RequestAlerts.completed(this, server, thread, key,
                    NotificationPreview.title(data.get("title"), getString(R.string.app_name)),
                    NotificationPreview.body(data.get("body")));
            return;
        }
        RequestAlerts.deliver(this, server, thread, key,
                NotificationPreview.title(data.get("title"), getString(R.string.app_name)),
                NotificationPreview.body(data.get("body")), data.get("actions"),
                data.get("expires_at_ms"));
    }

    @Override public void onNewToken(String token) {
        SharedPreferences preferences = getSharedPreferences("cockpit", MODE_PRIVATE);
        String server = preferences.getString("paired_server_id", "");
        if (!preferences.getBoolean(RequestAlerts.ENABLED, false)
                || server.isEmpty() || !RequestAlerts.allowed(this)) return;
        preferences.edit().remove(ACTIVE_SERVER).apply();
        Connections connections = new Connections(this, preferences, null);
        connections.registerPush(token, enabled -> {
            recordRegistration(preferences, server, enabled);
            connections.destroy();
        });
    }

    static void recordRegistration(SharedPreferences preferences, String server, Boolean enabled) {
        if (enabled == null || !preferences.getBoolean(RequestAlerts.ENABLED, false)
                || !server.equals(preferences.getString("paired_server_id", ""))) return;
        SharedPreferences.Editor edit = preferences.edit();
        if (enabled) edit.putString(ACTIVE_SERVER, server);
        else edit.remove(ACTIVE_SERVER);
        edit.apply();
    }
}
