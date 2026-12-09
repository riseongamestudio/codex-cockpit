package io.codexcockpit.app;

import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import javax.crypto.Mac;
import javax.crypto.spec.SecretKeySpec;

public final class ConnectionProof {
    private ConnectionProof() { }
    public static boolean verify(String secret,String nonce,String expectedId,String expectedOrigin,
                                 String receivedId,String receivedOrigin,String receivedProof) {
        try {
            if(!expectedId.equals(receivedId) || !expectedOrigin.equals(receivedOrigin)
                    || !nonce.matches("[0-9a-f]{64}")) return false;
            Mac mac=Mac.getInstance("HmacSHA256");
            mac.init(new SecretKeySpec(unhex(secret),"HmacSHA256"));
            byte[] expected=mac.doFinal(("codex-cockpit-v1\n"+nonce+"\n"+expectedId+"\n"+expectedOrigin).getBytes(StandardCharsets.UTF_8));
            return MessageDigest.isEqual(expected,unhex(receivedProof));
        } catch(Exception ignored) { return false; }
    }
    private static byte[] unhex(String value) {
        if(value == null || !value.matches("[0-9a-fA-F]{64}")) throw new IllegalArgumentException();
        byte[] result=new byte[32];
        for(int i=0;i<32;i++) result[i]=(byte)Integer.parseInt(value.substring(i*2,i*2+2),16);
        return result;
    }
}
