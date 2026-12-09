package io.codexcockpit.app;

import android.content.Context;
import android.content.SharedPreferences;
import android.net.ConnectivityManager;
import android.net.Network;
import android.net.NetworkCapabilities;
import android.os.Handler;
import android.os.Looper;
import android.webkit.CookieManager;
import org.json.JSONArray;
import org.json.JSONObject;
import java.io.ByteArrayOutputStream;
import java.io.InputStream;
import java.net.HttpURLConnection;
import java.net.URI;
import java.security.SecureRandom;
import java.util.ArrayList;
import java.util.Comparator;
import java.util.List;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.ScheduledExecutorService;
import java.util.concurrent.ScheduledFuture;
import java.util.concurrent.TimeUnit;

/** One paired PC, with aliases learned only after authenticating to that PC. */
final class Connections {
    interface Listener { void switchTo(String address); void discover(); }
    private static final String COOKIE = "monitor_control";
    private final SharedPreferences preferences;
    private final ConnectivityManager connectivity;
    private final Listener listener;
    private final Handler main = new Handler(Looper.getMainLooper());
    private final ExecutorService worker = Executors.newSingleThreadExecutor();
    private final ScheduledExecutorService deadlines = Executors.newSingleThreadScheduledExecutor();
    private final ConnectivityManager.NetworkCallback networkCallback = new ConnectivityManager.NetworkCallback() {
        @Override public void onCapabilitiesChanged(Network network, NetworkCapabilities capabilities) {
            String signature=network.getNetworkHandle()+":"+capabilities.hasTransport(NetworkCapabilities.TRANSPORT_WIFI)+":"+capabilities.hasTransport(NetworkCapabilities.TRANSPORT_VPN);
            main.post(() -> { if(!signature.equals(networkSignature)) { networkSignature=signature; main.removeCallbacks(networkChanged); main.postDelayed(networkChanged,600); } });
        }
        @Override public void onLost(Network network) { main.removeCallbacks(networkChanged); main.postDelayed(networkChanged, 600); }
    };
    private final Runnable networkChanged = () -> recover(true);
    private volatile boolean foreground;
    private boolean busy, allowNewServer;
    private Boolean queuedRecovery;
    private volatile int generation;
    private String current = "", observedCookie = "";
    private String networkSignature = "";
    private final Runnable watchCookie = new Runnable() {
        @Override public void run() {
            if (!foreground) return;
            String cookie = authCookie(current);
            if (!cookie.isEmpty() && !cookie.equals(observedCookie)) refresh();
            main.postDelayed(this, 1500);
        }
    };

    Connections(Context context, SharedPreferences preferences, Listener listener) {
        this.preferences = preferences; this.listener = listener;
        connectivity = (ConnectivityManager) context.getSystemService(Context.CONNECTIVITY_SERVICE);
    }

    void selected(String address, boolean userSelected) {
        current = ServerAddress.remembered(ServerAddress.parse(address));
        observedCookie = ""; allowNewServer = userSelected; ++generation;
    }

    void start() {
        if (foreground) return;
        foreground = true;
        observedCookie="";
        try { connectivity.registerDefaultNetworkCallback(networkCallback); } catch (RuntimeException ignored) { }
        // Reconsider saved aliases on return to the app even if the network handle
        // stayed the same while the PC's LAN listener came back online.
        recover(true);
        main.post(watchCookie);
    }

    void stop() {
        foreground = false; ++generation;
        queuedRecovery=null;
        main.removeCallbacks(watchCookie); main.removeCallbacks(networkChanged);
        try { connectivity.unregisterNetworkCallback(networkCallback); } catch (RuntimeException ignored) { }
    }

    void destroy() { stop(); worker.shutdownNow(); deadlines.shutdownNow(); }

    void refresh() {
        if (!foreground || busy || current.isEmpty()) return;
        String cookie = authCookie(current);
        if (cookie.isEmpty()) return;
        observedCookie = cookie;
        int run = generation; String address = current; boolean permitNew = allowNewServer;
        busy = true;
        worker.execute(() -> {
            JSONObject info = get(address, "/api/control/connection-info", cookie);
            main.post(() -> {
                operationFinished();
                if (!foreground || run != generation || info == null) return;
                remember(address, info, permitNew);
            });
        });
    }

    private boolean remember(String address, JSONObject info, boolean permitNew) {
        String id = info.optString("server_id"), secret = info.optString("proof_secret");
        String expected = preferences.getString("paired_server_id", "");
        if (!id.matches("[0-9a-fA-F-]{36}") || !secret.matches("[0-9a-fA-F]{64}")
                || (!expected.isEmpty() && !expected.equals(id) && !permitNew)) return false;
        JSONArray source = info.optJSONArray("origins");
        List<String> aliases = new ArrayList<>();
        aliases.add(origin(address));
        if (source != null) for(int index=0; index<source.length() && aliases.size()<8; index++) {
            try {
                URI parsed = ServerAddress.parse(source.getString(index));
                if (parsed.getRawQuery() != null || parsed.getRawFragment() != null
                        || !(parsed.getPath().isEmpty() || parsed.getPath().equals("/"))) continue;
                String host = parsed.getHost();
                if (host.equals("localhost") || host.equals("127.0.0.1") || host.equals("[::1]") || host.equals("0.0.0.0")) continue;
                String alias = origin(parsed.toASCIIString());
                if (!aliases.contains(alias)) aliases.add(alias);
            } catch (Exception ignored) { }
        }
        preferences.edit().putString("paired_server_id", id).putString("proof_secret", secret)
                .putString("server_aliases", new JSONArray(aliases).toString()).apply();
        allowNewServer = false;
        return true;
    }

    /** No discovery address reaches this function: candidates are previously authenticated aliases. */
    void recover(boolean preferNetwork) {
        if (!foreground || current.isEmpty()) return;
        if (busy) { queuedRecovery=queuedRecovery==null?preferNetwork:queuedRecovery&&preferNetwork; return; }
        String id = preferences.getString("paired_server_id", "");
        String secret = preferences.getString("proof_secret", "");
        String cookie = authCookie(current);
        if (id.isEmpty() || secret.isEmpty() || cookie.isEmpty()) return;
        List<String> aliases = new ArrayList<>();
        try {
            JSONArray saved = new JSONArray(preferences.getString("server_aliases", "[]"));
            for (int i=0; i<saved.length() && i<8; i++) aliases.add(saved.getString(i));
        } catch (Exception ignored) { return; }
        boolean wifi = wifi();
        aliases.sort(Comparator.comparingInt(address -> preferNetwork ? (lan(address) == wifi ? 0 : 1) : (sameOrigin(address,current) ? 1 : 0)));
        int run = generation; String previous = current;
        busy = true;
        worker.execute(() -> {
            String found = null;
            JSONObject foundInfo = null;
            for (String address : aliases) {
                if (Thread.currentThread().isInterrupted() || !foreground || run != generation) break;
                long deadline=System.nanoTime()+TimeUnit.SECONDS.toNanos(2);
                if (!prove(address, id, secret,deadline)) continue;
                JSONObject info = get(address, "/api/control/connection-info", cookie,deadline);
                if (info != null && id.equals(info.optString("server_id")) && secret.equals(info.optString("proof_secret"))) {
                    found = address; foundInfo = info; break;
                }
            }
            String result = found; JSONObject info = foundInfo;
            main.post(() -> {
                if (!foreground || run != generation) { operationFinished(); return; }
                if (result == null) { operationFinished(); if(wifi) listener.discover(); return; }
                remember(result, info, false);
                if (preferNetwork && sameOrigin(previous, result)) { operationFinished(); return; }
                String attributes = COOKIE + "=" + cookie + "; Path=/; Max-Age=604800; HttpOnly; SameSite=Strict"
                        + (result.startsWith("https:") ? "; Secure" : "");
                CookieManager.getInstance().setCookie(result + "/api/control/status", attributes, accepted -> {
                    if (!Boolean.TRUE.equals(accepted) || !foreground || run != generation) { operationFinished(); return; }
                    CookieManager.getInstance().flush();
                    current = result + "/";
                    observedCookie = cookie;
                    preferences.edit().putString("server_url", current).apply();
                    listener.switchTo(current);
                    operationFinished();
                });
            });
        });
    }

    void discovered(String address, String advertisedId) {
        String id = preferences.getString("paired_server_id", ""), secret = preferences.getString("proof_secret", "");
        String cookie = authCookie(current);
        if (!foreground || busy || id.isEmpty() || !id.equals(advertisedId) || secret.isEmpty() || cookie.isEmpty()) return;
        int run = generation; busy = true;
        worker.execute(() -> {
            long deadline=System.nanoTime()+TimeUnit.SECONDS.toNanos(2);
            JSONObject info = prove(address,id,secret,deadline) ? get(address,"/api/control/connection-info",cookie,deadline) : null;
            main.post(() -> {
                if (!foreground || run != generation || info == null || !id.equals(info.optString("server_id"))
                        || !secret.equals(info.optString("proof_secret")) || !remember(address,info,false)) { operationFinished(); return; }
                String attributes = COOKIE + "=" + cookie + "; Path=/; Max-Age=604800; HttpOnly; SameSite=Strict"
                        + (address.startsWith("https:") ? "; Secure" : "");
                CookieManager.getInstance().setCookie(origin(address)+"/api/control/status",attributes,accepted -> {
                    if (!Boolean.TRUE.equals(accepted) || !foreground || run != generation) { operationFinished(); return; }
                    CookieManager.getInstance().flush(); current=origin(address)+"/"; observedCookie=cookie;
                    preferences.edit().putString("server_url",current).apply(); listener.switchTo(current);
                    operationFinished();
                });
            });
        });
    }

    private boolean prove(String address, String id, String secret,long deadline) {
        try {
            byte[] nonceBytes = new byte[32]; new SecureRandom().nextBytes(nonceBytes);
            String nonce = hex(nonceBytes);
            JSONObject proof = get(address, "/api/connection-proof?nonce=" + nonce, "",deadline);
            String candidateOrigin = origin(address);
            if (proof == null || !id.equals(proof.optString("server_id")) || !candidateOrigin.equals(proof.optString("origin"))) return false;
            return ConnectionProof.verify(secret,nonce,id,candidateOrigin,proof.optString("server_id"),proof.optString("origin"),proof.optString("proof"));
        } catch (Exception ignored) { return false; }
    }

    private JSONObject get(String address, String path, String cookie) {
        return get(address,path,cookie,System.nanoTime()+TimeUnit.SECONDS.toNanos(2));
    }
    private JSONObject get(String address, String path, String cookie,long deadline) {
        HttpURLConnection connection = null;
        ScheduledFuture<?> watchdog=null;
        try {
            int remaining=(int)TimeUnit.NANOSECONDS.toMillis(deadline-System.nanoTime());
            if(remaining<=0) return null;
            connection = (HttpURLConnection) new java.net.URL(origin(address) + path).openConnection();
            HttpURLConnection active=connection;
            watchdog=deadlines.schedule(active::disconnect,remaining,TimeUnit.MILLISECONDS);
            connection.setConnectTimeout(Math.min(900,remaining)); connection.setReadTimeout(Math.min(900,remaining)); connection.setInstanceFollowRedirects(false);
            connection.setRequestProperty("Accept", "application/json");
            if (!cookie.isEmpty()) connection.setRequestProperty("Cookie", COOKIE + "=" + cookie);
            if (connection.getResponseCode() != 200) return null;
            try (InputStream stream = connection.getInputStream(); ByteArrayOutputStream bytes = new ByteArrayOutputStream()) {
                byte[] buffer = new byte[2048]; int size;
                while((size = stream.read(buffer)) != -1) {
                    if (bytes.size() + size > 32768 || System.nanoTime()>deadline) return null;
                    bytes.write(buffer,0,size);
                }
                return new JSONObject(bytes.toString("UTF-8"));
            }
        } catch (Exception ignored) { return null; }
        finally { if(watchdog != null) watchdog.cancel(false); if(connection != null) connection.disconnect(); }
    }

    private String authCookie(String address) {
        if (address.isEmpty()) return "";
        String cookies = CookieManager.getInstance().getCookie(origin(address) + "/");
        if (cookies == null || !cookies.contains(COOKIE+"=")) cookies = CookieManager.getInstance().getCookie(origin(address) + "/api/control/status");
        if (cookies != null) for(String pair : cookies.split(";")) {
            String value = pair.trim();
            if (value.startsWith(COOKIE + "=")) return value.substring(COOKIE.length()+1);
        }
        return "";
    }
    private boolean wifi() {
        NetworkCapabilities capabilities = connectivity.getNetworkCapabilities(connectivity.getActiveNetwork());
        if(capabilities != null && capabilities.hasTransport(NetworkCapabilities.TRANSPORT_WIFI)) return true;
        // A VPN may be the default network without advertising its Wi-Fi transport.
        // A connected Wi-Fi network still makes the LAN worth a bounded probe.
        for(Network network:connectivity.getAllNetworks()) {
            capabilities=connectivity.getNetworkCapabilities(network);
            if(capabilities!=null&&capabilities.hasTransport(NetworkCapabilities.TRANSPORT_WIFI)) return true;
        }
        return false;
    }
    private void operationFinished() {
        busy=false;
        Boolean pending=queuedRecovery;queuedRecovery=null;
        if(foreground&&pending!=null)main.post(()->recover(pending));
    }
    private static String origin(String address) {
        URI uri = ServerAddress.parse(address);
        return uri.getScheme() + "://" + uri.getRawAuthority();
    }
    private static boolean sameOrigin(String left, String right) { return ServerAddress.sameOrigin(ServerAddress.parse(left), ServerAddress.parse(right)); }
    private static boolean lan(String address) {
        String host = ServerAddress.parse(address).getHost();
        return host.startsWith("192.168.") || host.startsWith("10.") || host.matches("172\\.(1[6-9]|2[0-9]|3[01])\\..*");
    }
    private static String hex(byte[] bytes) { StringBuilder result=new StringBuilder(); for(byte value:bytes) result.append(String.format(java.util.Locale.ROOT,"%02x",value&255)); return result.toString(); }
}
