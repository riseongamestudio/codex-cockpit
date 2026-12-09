package io.codexcockpit.app;

import java.net.URI;
import java.net.URISyntaxException;
import java.util.Locale;

/** Small platform-independent URL policy, also exercised by the local Java check. */
public final class ServerAddress {
    private ServerAddress() { }

    public static URI parse(String input) {
        try {
            URI uri = new URI(input == null ? "" : input.trim());
            String scheme = uri.getScheme();
            if (scheme == null || !(scheme.equalsIgnoreCase("https") || scheme.equalsIgnoreCase("http"))
                    || uri.getHost() == null || uri.getHost().isEmpty() || uri.getUserInfo() != null
                    || uri.getPort() == 0 || uri.getPort() < -1 || uri.getPort() > 65535
                    || uri.isOpaque()) throw new IllegalArgumentException("Địa chỉ phải là URL http:// hoặc https:// đầy đủ, không chứa tài khoản/mật khẩu.");
            return uri;
        } catch (URISyntaxException error) {
            throw new IllegalArgumentException("Địa chỉ máy chủ chưa hợp lệ.");
        }
    }

    public static boolean sameOrigin(URI left, URI right) {
        return left.getScheme().equalsIgnoreCase(right.getScheme())
                && left.getHost().equalsIgnoreCase(right.getHost()) && port(left) == port(right);
    }

    public static String remembered(URI uri) {
        // Pairing query/fragment values are used once and never saved as the server address.
        try {
            return new URI(uri.getScheme().toLowerCase(Locale.ROOT), null, uri.getHost(), uri.getPort(),
                    uri.getPath().isEmpty() ? "/" : uri.getPath(), null, null).toASCIIString();
        } catch (URISyntaxException error) { throw new IllegalArgumentException("Địa chỉ máy chủ chưa hợp lệ."); }
    }

    private static int port(URI uri) {
        return uri.getPort() == -1 ? (uri.getScheme().equalsIgnoreCase("https") ? 443 : 80) : uri.getPort();
    }
}
