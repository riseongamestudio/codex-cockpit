package com.riseon.cockdex;

import android.content.Context;
import android.net.nsd.NsdManager;
import android.net.nsd.NsdServiceInfo;
import android.os.Handler;
import android.os.Looper;
import java.net.URI;
import java.util.ArrayDeque;
import java.util.HashSet;
import java.util.Set;

/** Foreground, bounded discovery. A service announcement never authorizes a server. */
final class LanDiscovery {
    interface Listener { void found(String name, String address, String advertisedId); void finished(); }
    private final NsdManager manager;
    private final Handler main = new Handler(Looper.getMainLooper());
    private final ArrayDeque<NsdServiceInfo> queue = new ArrayDeque<>();
    private final Set<String> seen = new HashSet<>();
    private NsdManager.DiscoveryListener discovery;
    private Listener listener;
    private boolean resolving;
    private int generation, resolveSequence, activeResolve;

    LanDiscovery(Context context) { manager = (NsdManager) context.getSystemService(Context.NSD_SERVICE); }

    void start(Listener callback) {
        stop(); listener = callback; int run = ++generation;
        discovery = new NsdManager.DiscoveryListener() {
            public void onDiscoveryStarted(String type) { }
            public void onDiscoveryStopped(String type) { }
            public void onStartDiscoveryFailed(String type, int code) { main.post(() -> { if (run == generation) stop(); }); }
            public void onStopDiscoveryFailed(String type, int code) { }
            public void onServiceLost(NsdServiceInfo service) { main.post(() -> {
                if (run == generation) seen.remove(service.getServiceName());
            }); }
            public void onServiceFound(NsdServiceInfo service) { main.post(() -> {
                if (run != generation || !service.getServiceType().startsWith("_codexcockpit._tcp")) return;
                if (seen.size() < 12 && seen.add(service.getServiceName())) { queue.add(service); resolveNext(run); }
            }); }
        };
        try { manager.discoverServices("_codexcockpit._tcp.", NsdManager.PROTOCOL_DNS_SD, discovery); }
        catch (RuntimeException error) { stop(); return; }
        main.postDelayed(() -> { if (run == generation) stop(); }, 8000);
    }

    private void resolveNext(int run) {
        if (run != generation || resolving || queue.isEmpty()) return;
        resolving = true;
        NsdServiceInfo candidate=queue.removeFirst(); int request=++resolveSequence; activeResolve=request;
        try { manager.resolveService(candidate, new NsdManager.ResolveListener() {
            public void onResolveFailed(NsdServiceInfo info, int code) { main.post(() -> {
                if (run != generation || request != activeResolve) return;
                resolving=false;
                if (code == NsdManager.FAILURE_ALREADY_ACTIVE) {
                    queue.addFirst(candidate);
                    main.postDelayed(() -> resolveNext(run),250);
                } else resolveNext(run);
            }); }
            public void onServiceResolved(NsdServiceInfo info) { main.post(() -> {
                if (run != generation || request != activeResolve) return;
                resolving = false;
                try {
                    if (info.getHost() != null && info.getPort() > 0 && info.getPort() <= 65535) {
                        String address = new URI("http", null, info.getHost().getHostAddress(), info.getPort(), "/", null, null).toASCIIString();
                        byte[] idBytes = info.getAttributes().get("id"), nameBytes = info.getAttributes().get("name");
                        String id = idBytes == null ? "" : new String(idBytes, java.nio.charset.StandardCharsets.UTF_8);
                        String name = nameBytes == null ? info.getServiceName() : new String(nameBytes, java.nio.charset.StandardCharsets.UTF_8);
                        if (listener != null) listener.found(name, address, id);
                    }
                } catch (Exception ignored) { }
                resolveNext(run);
            }); }
        }); } catch(RuntimeException ignored) { if(run==generation && request==activeResolve){resolving=false;resolveNext(run);} }
    }

    void stop() {
        ++generation;
        resolving=false; activeResolve=0;
        if (discovery != null) {
            try { manager.stopServiceDiscovery(discovery); } catch (RuntimeException ignored) { }
            discovery = null;
        }
        queue.clear(); seen.clear();
        Listener previous = listener; listener = null;
        if (previous != null) previous.finished();
    }
}
