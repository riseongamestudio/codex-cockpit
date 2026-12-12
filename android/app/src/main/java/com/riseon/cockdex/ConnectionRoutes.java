package com.riseon.cockdex;

import java.net.URI;
import java.util.ArrayList;
import java.util.Collection;
import java.util.Comparator;
import java.util.LinkedHashSet;
import java.util.List;

/** Routing policy for previously authenticated addresses of one paired PC. */
final class ConnectionRoutes {
    private ConnectionRoutes() { }
    static String origin(String value) {
        URI uri = ServerAddress.parse(value);
        return uri.getScheme().toLowerCase(java.util.Locale.ROOT) + "://" + uri.getRawAuthority().toLowerCase(java.util.Locale.ROOT);
    }
    static boolean lan(String value) {
        String host = ServerAddress.parse(value).getHost();
        return host.startsWith("192.168.") || host.startsWith("10.")
                || host.matches("172\\.(1[6-9]|2[0-9]|3[01])\\..*");
    }
    static boolean tailnet(String value) {
        String host = ServerAddress.parse(value).getHost().toLowerCase(java.util.Locale.ROOT);
        return host.endsWith(".ts.net") || host.matches("100\\.(6[4-9]|[7-9][0-9]|1[01][0-9]|12[0-7])\\..*")
                || host.startsWith("[fd7a:115c:a1e0:");
    }
    private static void add(LinkedHashSet<String> values, String candidate) {
        try {
            URI uri = ServerAddress.parse(candidate);
            String host = uri.getHost();
            if (uri.getRawQuery() != null || uri.getRawFragment() != null
                    || !(uri.getPath().isEmpty() || uri.getPath().equals("/"))
                    || host.equalsIgnoreCase("localhost") || host.equals("127.0.0.1")
                    || host.equals("[::1]") || host.equals("0.0.0.0")) return;
            values.add(origin(candidate));
        } catch (IllegalArgumentException ignored) { }
    }
    static List<String> merge(String current, Collection<String> advertised, Collection<String> previous, boolean sameIdentity) {
        LinkedHashSet<String> all = new LinkedHashSet<>();
        // Reserve stable tailnet routes before a transient collection of LAN IPs.
        add(all, current);
        for (String value : advertised) if (safeTailnet(value)) add(all, value);
        if (sameIdentity) for (String value : previous) if (safeTailnet(value)) add(all, value);
        for (String value : advertised) add(all, value);
        if (sameIdentity) for (String value : previous) add(all, value);
        return new ArrayList<>(all).subList(0, Math.min(8, all.size()));
    }
    private static boolean safeTailnet(String value) {
        try { return tailnet(value); } catch (IllegalArgumentException ignored) { return false; }
    }
    static List<String> ordered(String current, Collection<String> saved, boolean wifi, boolean preferNetwork) {
        // Saved aliases are already bound to the paired server; retain them even
        // when the current LAN address has gone stale after a hotspot switch.
        List<String> values = merge(current, java.util.Collections.emptyList(), saved, true);
        values.sort(Comparator.<String>comparingInt(value -> {
            // A healthy address must not become another apparent PC/network
            // profile just because a different interface is now preferred.
            if (preferNetwork && origin(current).equals(value)) return -1;
            // After a failed page load try another authenticated origin first.
            if (origin(current).equals(value)) return 3;
            return wifi ? (lan(value) ? 0 : 1) : (tailnet(value) ? 0 : 1);
        }).thenComparingInt(value -> ServerAddress.parse(value).getHost().toLowerCase(java.util.Locale.ROOT).endsWith(".ts.net") ? 0 : 1));
        return values;
    }
    /** Untrusted announcements wait here while the bounded auth worker is busy. */
    static final class Candidates {
        private final LinkedHashSet<String> addresses = new LinkedHashSet<>();
        boolean add(String address, String advertisedId, String pairedId) {
            if (pairedId.isEmpty() || !pairedId.equals(advertisedId)) return false;
            List<String> valid = merge(address, java.util.Collections.emptyList(), java.util.Collections.emptyList(), false);
            if (valid.isEmpty() || addresses.size() >= 8) return false;
            return addresses.add(valid.get(0));
        }
        String poll() {
            if (addresses.isEmpty()) return null;
            String value = addresses.iterator().next();
            addresses.remove(value);
            return value;
        }
        void clear() { addresses.clear(); }
    }
    static int probeMillis(String address) { return lan(address) ? 3000 : 8000; }
    static int connectMillis(String address) { return lan(address) ? 1200 : 4000; }
    static int readMillis(String address) { return lan(address) ? 1500 : 4000; }
    static boolean keepCurrentPage(boolean preferNetwork, String previous, String result,
                                   String currentCookie, String pairedCookie) {
        // A cookie recovered from another alias still needs installing at this
        // origin, even when the address itself has not changed.
        return preferNetwork && ServerAddress.sameOrigin(ServerAddress.parse(previous), ServerAddress.parse(result))
                && !pairedCookie.isEmpty() && pairedCookie.equals(currentCookie);
    }
    static long retryMillis(int failures) { return Math.min(30000L, 2000L << Math.min(4, Math.max(0, failures))); }
}
