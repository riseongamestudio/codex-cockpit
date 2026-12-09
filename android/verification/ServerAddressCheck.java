import io.codexcockpit.app.ServerAddress;
import io.codexcockpit.app.ConnectionProof;

public final class ServerAddressCheck {
    private static int checks;
    private static void require(boolean condition) { checks++; if (!condition) throw new AssertionError("Check " + checks); }
    private static void rejected(String input) {
        try { ServerAddress.parse(input); throw new AssertionError("Accepted invalid address: " + input); }
        catch (IllegalArgumentException expected) { checks++; }
    }
    public static void main(String[] args) {
        require(ServerAddress.parse("https://pc.tailnet.ts.net").getHost().equals("pc.tailnet.ts.net"));
        require(ServerAddress.parse(" http://100.100.20.10:8765/ ").getPort() == 8765);
        require(ServerAddress.parse("http://[::1]:8765/").getPort() == 8765);
        require(ServerAddress.sameOrigin(ServerAddress.parse("https://EXAMPLE.com/path"), ServerAddress.parse("https://example.com:443/other")));
        require(!ServerAddress.sameOrigin(ServerAddress.parse("https://example.com"), ServerAddress.parse("http://example.com")));
        require(!ServerAddress.sameOrigin(ServerAddress.parse("https://example.com"), ServerAddress.parse("https://example.com.evil.test")));
        require(!ServerAddress.sameOrigin(ServerAddress.parse("http://example.com:8765"), ServerAddress.parse("http://example.com:8766")));
        require(ServerAddress.remembered(ServerAddress.parse("https://example.com/path?pair=one-time#token")).equals("https://example.com/path"));
        require(ServerAddress.remembered(ServerAddress.parse("http://[::1]:8765")).equals("http://[::1]:8765/"));
        for (String invalid : new String[]{"", "example.com", "//example.com", "file:///sdcard/a", "content://test/a", "javascript:alert(1)",
                "data:text/html,test", "https://user:pass@example.com", "https://user%40example.com@evil.test", "http://host:0", "http://host:65536", "https://", "https://host/a b", "https://host\\evil.test"}) rejected(invalid);
        String key="11".repeat(32), nonce="22".repeat(32), id="00000000-0000-0000-0000-000000000001", origin="http://192.168.1.5:8765";
        String proof="6b0daf0d46690eadda2b65ed9fff18c02f43bb96ae787dcd11748591fe8144f8";
        require(ConnectionProof.verify(key,nonce,id,origin,id,origin,proof));
        require(!ConnectionProof.verify(key,"33".repeat(32),id,origin,id,origin,proof));
        require(!ConnectionProof.verify(key,nonce,id,origin,id,origin.replace(".5:",".6:"),proof));
        require(!ConnectionProof.verify(key,nonce,id,origin,id.replace("001","002"),origin,proof));
        require(!ConnectionProof.verify("44".repeat(32),nonce,id,origin,id,origin,proof));
        require(!ConnectionProof.verify(key,nonce,id,origin,id,origin,"invalid"));
        require(!ConnectionProof.verify(key,nonce,id,origin,id,"https://192.168.1.5:8765",proof));
        System.out.println("PASS: " + checks + " URL and identity proof checks");
    }
}
