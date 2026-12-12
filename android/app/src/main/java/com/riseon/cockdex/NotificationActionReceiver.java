package com.riseon.cockdex;

import android.app.RemoteInput;
import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.net.Uri;
import android.os.Bundle;
import java.util.List;

/** Explicit notification gestures use the same paired origin and request validation as the app. */
public final class NotificationActionReceiver extends BroadcastReceiver {
    private static final String STATE = "notification_actions";

    static String state(Context context, String server, String thread, String key) {
        return context.getSharedPreferences(STATE, Context.MODE_PRIVATE).getString(server + "/" + thread + "/" + key, "");
    }

    private static void state(Context context, String server, String thread, String key, String value) {
        SharedPreferences.Editor edit = context.getSharedPreferences(STATE, Context.MODE_PRIVATE).edit();
        String name = server + "/" + thread + "/" + key;
        if (value.isEmpty()) edit.remove(name); else edit.putString(name, value);
        // The marker must survive process death before the network submission starts.
        edit.commit();
    }

    static void clear(Context context, String server, String thread, String key) {
        state(context, server, thread, key, "");
    }

    @Override public void onReceive(Context context, Intent intent) {
        if (intent == null || !RequestAlerts.ACTION.equals(intent.getAction())) return;
        Uri uri = intent.getData();
        if (uri == null || !"cockdex".equals(uri.getScheme()) || !"notification-action".equals(uri.getHost())) return;
        List<String> parts = uri.getPathSegments();
        if (parts.size() != 4 || uri.getQuery() != null || uri.getFragment() != null) return;
        String server = parts.get(0), thread = parts.get(1), key = parts.get(2), choiceId = parts.get(3);
        SharedPreferences preferences = context.getSharedPreferences("cockpit", Context.MODE_PRIVATE);
        if (!server.equals(preferences.getString("paired_server_id", ""))
                || !preferences.getBoolean(RequestAlerts.ENABLED, false) || !RequestAlerts.allowed(context)
                || !RequestAlerts.validRequest(thread, key) || !NotificationActions.validChoice(choiceId)) return;
        if (RequestAlerts.wasResolved(context, server, thread, key)) {
            RequestAlerts.resolved(context, key);
            return;
        }
        String actions = intent.getStringExtra("actions");
        NotificationActions choice = null;
        for (NotificationActions candidate : NotificationActions.parse(actions)) if (candidate.id.equals(choiceId)) choice = candidate;
        if (choice == null) return;
        String operation = NotificationActions.operation(server, thread, key, choiceId);
        if (!operation.equals(intent.getStringExtra("operation_id"))) return;
        String answer = null;
        if (choice.reply) {
            Bundle replies = RemoteInput.getResultsFromIntent(intent);
            CharSequence reply = replies == null ? null : replies.getCharSequence(RequestAlerts.REPLY);
            if (reply == null || reply.toString().trim().isEmpty()) return;
            answer = reply.toString();
            if (answer.codePointCount(0, answer.length()) > 8000) return;
        }
        String title = NotificationPreview.title(intent.getStringExtra("title"), context.getString(R.string.app_name));
        String body = NotificationPreview.body(intent.getStringExtra("body"));
        String expires = intent.getStringExtra("expires_at_ms");
        synchronized (NotificationActionReceiver.class) {
            if (!state(context, server, thread, key).isEmpty()) {
                RequestAlerts.show(context, server, thread, key, title, body, null, expires,
                        "Đang chờ Codex xác nhận. Chạm để kiểm tra trong Cockdex.", false);
                return;
            }
            state(context, server, thread, key, "sending");
        }
        PendingResult pending = goAsync();
        Context application = context.getApplicationContext();
        Connections connections = new Connections(application, preferences, null);
        RequestAlerts.show(application, server, thread, key, title, body, null, expires, "Đang gửi…", true);
        try {
            connections.respondNotification(server, thread, key, choiceId, operation, answer,
                    progress -> RequestAlerts.show(application, server, thread, key, title, body, null, expires, progress, true),
                    result -> {
                        try {
                            if ("resolved".equals(result.state)) {
                                state(application, server, thread, key, "");
                                RequestAlerts.resolved(application, key);
                            } else {
                                boolean rejected = "rejected".equals(result.state);
                                state(application, server, thread, key, rejected ? "" : result.state);
                                RequestAlerts.show(application, server, thread, key, title, body,
                                        rejected ? actions : null, expires, result.message, false);
                            }
                        } finally { connections.destroy(); pending.finish(); }
                    });
        } catch (RuntimeException failure) {
            state(application, server, thread, key, "uncertain");
            RequestAlerts.show(application, server, thread, key, title, body, null, expires,
                    "Chưa xác định kết quả gửi. Chạm để kiểm tra trong Cockdex.", false);
            connections.destroy(); pending.finish();
        }
    }
}
