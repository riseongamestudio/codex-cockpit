package com.riseon.cockdex;

public final class ExternalUrlCheck {
    static void check(boolean condition,String message) { if(!condition)throw new AssertionError(message); }
    public static void main(String[] args) {
        for(String url:new String[]{"https://example.com/connect?state=a%2Fb#done","http://192.168.1.112:8765/consent","http://localhost:1234/dev","https://[::1]:443/","HTTPS://Example.COM:443/a?x=%26","https://bücher.example/"})
            check(ExternalUrl.validate(url).equals(url),"Reviewed URL must remain exact");
        for(String url:new String[]{"javascript:alert(1)","data:text/html,no","file:///tmp/x","ftp://example.com/a","https://user:pass@example.com/","https://@example.com/","https://example.com:0/","https://example.com:65536/","https://example.com:bad/","https://example.com/a\nb"," https://example.com/","https://example.com/a b","https://example.com\\evil","https:///missing","https://%65xample.com/"}) {
            boolean rejected=false;
            try{ExternalUrl.validate(url);}catch(IllegalArgumentException expected){rejected=true;}
            check(rejected,"Unsafe URL accepted: "+url);
        }
        System.out.println("PASS external URL policy: exact HTTP(S), Unicode/IPv6/query values, userinfo/control/whitespace/unsafe scheme and port rejection; no network");
    }
}
