package com.riseon.cockdex;

import java.net.URI;
import java.net.URL;
import java.net.IDN;

/** A reviewed link opens externally as supplied; this policy never fetches it. */
final class ExternalUrl {
    private ExternalUrl() { }
    static String validate(String value) {
        if (value == null || value.isEmpty() || value.indexOf('\\') >= 0) throw invalid();
        for (int n=0;n<value.length();n++) {
            char c=value.charAt(n);
            if (Character.isISOControl(c) || Character.isWhitespace(c) || Character.isSpaceChar(c)) throw invalid();
        }
        try {
            URI parsed=new URI(value);
            String scheme=parsed.getScheme();
            if (!("https".equalsIgnoreCase(scheme)||"http".equalsIgnoreCase(scheme)) || parsed.isOpaque()) throw invalid();
            URL url=parsed.toURL();
            String host=url.getHost();
            if (host==null || host.isEmpty() || url.getUserInfo()!=null || parsed.getRawUserInfo()!=null
                    || host.indexOf('%')>=0 || url.getPort()==0 || url.getPort() < -1 || url.getPort()>65535) throw invalid();
            if (!host.startsWith("[")) IDN.toASCII(host);
            return value;
        } catch (Exception error) { throw invalid(); }
    }
    private static IllegalArgumentException invalid() { return new IllegalArgumentException("Liên kết phải là HTTP hoặc HTTPS hợp lệ, không chứa tài khoản/mật khẩu."); }
}
